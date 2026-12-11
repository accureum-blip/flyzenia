-- =============================================================================
-- 011b Corporate travel (blueprint §4.3, §8.3, §9.3).
--
-- A corporate customer is a b2b_partners row of type 'corporate'. Its people are
-- corporate_employees (optionally linked to a login), grouped in departments,
-- charged to cost centres, and covered by a travel policy:
--   employee.policy_id > department.policy_id > the partner's default policy.
--
-- Booking flow:
--   offer -> policy check -> approval rule? --no--> pay on account (credit/wallet) -> fulfil
--                                          \-yes-> pending_approval -> approved  -> pay on account
--                                                                   -> rejected  -> approval_rejected
--                                                                   -> offer expired -> expired
-- Each booking stores its policy result, approval and cost allocation.
-- =============================================================================

-- ------------------------------------------------------------- state machine --
create or replace function app.booking_transition_allowed(p_from public.booking_status, p_to public.booking_status)
returns boolean language sql immutable set search_path = '' as $$
  select (p_from::text, p_to::text) in (
    ('pending_approval',   'pending_payment'),
    ('pending_approval',   'payment_authorised'),   -- approved and paid on account in one step
    ('pending_approval',   'approval_rejected'),
    ('pending_approval',   'expired'),
    ('pending_approval',   'cancelled'),
    ('pending_payment',    'payment_authorised'),
    ('pending_payment',    'payment_failed'),
    ('pending_payment',    'expired'),
    ('pending_payment',    'cancelled'),
    ('payment_failed',     'payment_authorised'),
    ('payment_failed',     'payment_failed'),
    ('payment_failed',     'expired'),
    ('payment_failed',     'cancelled'),
    ('payment_authorised', 'supplier_booking'),
    ('supplier_booking',   'confirmed'),
    ('supplier_booking',   'supplier_failed'),
    ('confirmed',          'ticketed'),
    ('confirmed',          'cancel_requested'),
    ('ticketed',           'cancel_requested'),
    ('cancel_requested',   'cancelled'),
    ('cancel_requested',   'confirmed'),
    ('cancel_requested',   'ticketed')
  )
$$;

-- -------------------------------------------------------------- structure --
create table public.corporate_cost_centres (
  id          uuid primary key default gen_random_uuid(),
  partner_id  uuid not null references public.b2b_partners(id) on delete cascade,
  code        text not null check (code ~ '^[A-Za-z0-9._-]{1,30}$'),
  name        text not null check (length(name) between 2 and 120),
  status      text not null default 'active' check (status in ('active', 'closed')),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (partner_id, code)
);
create trigger corporate_cost_centres_updated_at before update on public.corporate_cost_centres
  for each row execute function app.set_updated_at();

create table public.corporate_travel_policies (
  id                    uuid primary key default gen_random_uuid(),
  partner_id            uuid not null references public.b2b_partners(id) on delete cascade,
  name                  text not null check (length(name) between 2 and 120),
  is_default            boolean not null default false,
  status                text not null default 'active' check (status in ('active', 'archived')),
  -- Highest cabin allowed; long_haul_* raises it for journeys of at least long_haul_minutes.
  max_cabin             text not null default 'economy'
                          check (max_cabin in ('economy', 'premium_economy', 'business', 'first')),
  long_haul_minutes     int check (long_haul_minutes between 60 and 1440),
  long_haul_max_cabin   text check (long_haul_max_cabin in ('economy', 'premium_economy', 'business', 'first')),
  max_fare_amount       numeric(18,4) check (max_fare_amount > 0),   -- per traveller, partner currency
  min_advance_days      int check (min_advance_days between 0 and 365),
  refundable_only       boolean not null default false,
  blocked_carriers      text[] not null default '{}',
  notes                 text,
  created_by            uuid references public.user_profiles(id),
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  unique (partner_id, name),
  check ((long_haul_minutes is null) = (long_haul_max_cabin is null))
);
create unique index corporate_travel_policies_one_default on public.corporate_travel_policies (partner_id)
  where is_default and status = 'active';
create trigger corporate_travel_policies_updated_at before update on public.corporate_travel_policies
  for each row execute function app.set_updated_at();

create table public.corporate_departments (
  id                uuid primary key default gen_random_uuid(),
  partner_id        uuid not null references public.b2b_partners(id) on delete cascade,
  name              text not null check (length(name) between 2 and 120),
  cost_centre_id    uuid references public.corporate_cost_centres(id),
  policy_id         uuid references public.corporate_travel_policies(id),
  approver_user_id  uuid references public.user_profiles(id),
  status            text not null default 'active' check (status in ('active', 'closed')),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (partner_id, name)
);
create trigger corporate_departments_updated_at before update on public.corporate_departments
  for each row execute function app.set_updated_at();

create table public.corporate_employees (
  id                   uuid primary key default gen_random_uuid(),
  partner_id           uuid not null references public.b2b_partners(id) on delete cascade,
  user_id              uuid unique references public.user_profiles(id),   -- null: travels, never signs in
  traveller_id         uuid not null references public.travellers(id),      -- name, birth date, passport (encrypted)
  email                text not null check (email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  employee_number      text,
  job_title            text,
  department_id        uuid references public.corporate_departments(id),
  cost_centre_id       uuid references public.corporate_cost_centres(id),    -- overrides the department's
  policy_id            uuid references public.corporate_travel_policies(id), -- overrides the department's
  manager_employee_id  uuid references public.corporate_employees(id),
  status               text not null default 'active' check (status in ('active', 'inactive')),
  created_by           uuid references public.user_profiles(id),
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  unique (partner_id, email),
  check (manager_employee_id is distinct from id)
);
create unique index corporate_employees_number on public.corporate_employees (partner_id, employee_number)
  where employee_number is not null;
create trigger corporate_employees_updated_at before update on public.corporate_employees
  for each row execute function app.set_updated_at();

alter table public.bookings
  add constraint bookings_corporate_employee_fk foreign key (corporate_employee_id)
  references public.corporate_employees(id);
create index bookings_corporate_employee on public.bookings (corporate_employee_id)
  where corporate_employee_id is not null;

-- ------------------------------------------------------------------ approvals --
-- The first active rule (lowest priority number) that matches a booking decides who approves it.
-- No matching rule: the booking needs no approval.
create table public.corporate_approval_rules (
  id                uuid primary key default gen_random_uuid(),
  partner_id        uuid not null references public.b2b_partners(id) on delete cascade,
  name              text not null check (length(name) between 2 and 120),
  department_id     uuid references public.corporate_departments(id),  -- null: every department
  trigger           text not null check (trigger in ('always', 'out_of_policy', 'amount_over')),
  amount_threshold  numeric(18,4) check (amount_threshold > 0),
  approver          text not null check (approver in ('line_manager', 'department_approver', 'user', 'any_approver')),
  approver_user_id  uuid references public.user_profiles(id),
  priority          int not null default 100 check (priority between 1 and 1000),
  status            text not null default 'active' check (status in ('active', 'archived')),
  created_by        uuid references public.user_profiles(id),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  check ((trigger = 'amount_over') = (amount_threshold is not null)),
  check ((approver = 'user') = (approver_user_id is not null))
);
create index corporate_approval_rules_partner on public.corporate_approval_rules (partner_id, priority)
  where status = 'active';
create trigger corporate_approval_rules_updated_at before update on public.corporate_approval_rules
  for each row execute function app.set_updated_at();

create table public.corporate_booking_approvals (
  id                uuid primary key default gen_random_uuid(),
  booking_id        uuid not null unique references public.bookings(id),
  partner_id        uuid not null references public.b2b_partners(id),
  employee_id       uuid not null references public.corporate_employees(id),
  policy_id         uuid references public.corporate_travel_policies(id),
  rule_id           uuid references public.corporate_approval_rules(id),
  in_policy         boolean not null,
  violations        jsonb not null default '[]'::jsonb,   -- [{code, message}]
  traveller_reason  text,                                 -- why an out-of-policy trip is needed
  status            text not null default 'pending'
                      check (status in ('not_required', 'pending', 'approved', 'rejected', 'expired', 'cancelled')),
  approver_user_id  uuid references public.user_profiles(id),   -- null: anyone with corporate.approve
  requested_by      uuid not null references public.user_profiles(id),
  decided_by        uuid references public.user_profiles(id),
  decided_at        timestamptz,
  decision_note     text,
  expires_at        timestamptz not null,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  check ((status in ('approved', 'rejected')) = (decided_by is not null))
);
create index corporate_booking_approvals_inbox on public.corporate_booking_approvals (partner_id, status, created_at desc);
create index corporate_booking_approvals_approver on public.corporate_booking_approvals (approver_user_id)
  where status = 'pending';
create trigger corporate_booking_approvals_updated_at before update on public.corporate_booking_approvals
  for each row execute function app.set_updated_at();

-- ---------------------------------------------------------- cost allocation --
create table public.corporate_cost_allocations (
  id              uuid primary key default gen_random_uuid(),
  booking_id      uuid not null references public.bookings(id),
  partner_id      uuid not null references public.b2b_partners(id),
  cost_centre_id  uuid not null references public.corporate_cost_centres(id),
  project_code    text check (project_code ~ '^[A-Za-z0-9._-]{1,40}$'),
  percent         numeric(5,2) not null check (percent > 0 and percent <= 100),
  amount          numeric(18,4) not null,
  currency        char(3) not null,
  created_at      timestamptz not null default now(),
  unique (booking_id, cost_centre_id, project_code)
);
create index corporate_cost_allocations_centre on public.corporate_cost_allocations (cost_centre_id);
create trigger corporate_cost_allocations_immutable before update or delete on public.corporate_cost_allocations
  for each row execute function app.prevent_mutation();

-- Split must total exactly 100 %, checked once per transaction.
create or replace function app.check_cost_allocation_total()
returns trigger language plpgsql security definer set search_path = '' as $$
declare v_total numeric;
begin
  select sum(percent) into v_total from public.corporate_cost_allocations where booking_id = new.booking_id;
  if v_total <> 100 then
    raise exception 'cost allocation for booking % totals % %%, not 100 %%', new.booking_id, v_total
      using errcode = 'check_violation';
  end if;
  return null;
end $$;
create constraint trigger corporate_cost_allocations_total after insert on public.corporate_cost_allocations
  deferrable initially deferred for each row execute function app.check_cost_allocation_total();

-- ------------------------------------------------------------------ visibility --
-- Corporate set-up data is readable by the corporate's bookers, approvers and managers (and partner staff).
create or replace function app.can_read_corporate(p_partner uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select app.has_permission('partners.read')
      or exists (select 1 from app.my_permissions() m
                 where m.permission_code in ('corporate.policies_manage', 'corporate.approve', 'bookings.create',
                                             'corporate.book_self')
                   and m.scope_type in ('partner', 'branch', 'team')
                   and app.scope_partner(m.scope_type, m.scope_id) = p_partner)
$$;

-- Employee records: managers, approvers and bookers of the company; each employee sees their own.
create or replace function app.can_read_corporate_people(p_partner uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select app.has_permission('partners.read')
      or exists (select 1 from app.my_permissions() m
                 where m.permission_code in ('corporate.policies_manage', 'corporate.approve', 'bookings.create')
                   and m.scope_type in ('partner', 'branch', 'team')
                   and app.scope_partner(m.scope_type, m.scope_id) = p_partner)
$$;

-- Bookings: also visible to the employee who travels and to the booking's approver.
create or replace function app.can_read_booking(p_booking public.bookings)
returns boolean language sql stable security definer set search_path = '' as $$
  select p_booking.booked_by_user_id = auth.uid()
      or exists (select 1 from public.customers c where c.id = p_booking.customer_id and c.user_id = auth.uid())
      or app.has_permission('bookings.read')
      or app.has_permission('bookings.read', 'tenant', p_booking.tenant_id)
      or (p_booking.partner_id is not null and app.has_permission('bookings.read', 'partner', p_booking.partner_id))
      or (p_booking.branch_id is not null and app.has_permission('bookings.read', 'branch', p_booking.branch_id))
      or (p_booking.team_id is not null and app.has_permission('bookings.read', 'team', p_booking.team_id))
      or (p_booking.corporate_employee_id is not null and exists (
            select 1 from public.corporate_employees e
            where e.id = p_booking.corporate_employee_id and e.user_id = auth.uid()))
      or exists (select 1 from public.corporate_booking_approvals a
                 where a.booking_id = p_booking.id
                   and (a.approver_user_id = auth.uid()
                        or app.has_permission('corporate.approve', 'partner', a.partner_id)))
$$;

grant execute on function app.can_read_corporate(uuid) to authenticated, service_role;
grant execute on function app.can_read_corporate_people(uuid) to authenticated, service_role;

alter table public.corporate_cost_centres       enable row level security;
alter table public.corporate_travel_policies    enable row level security;
alter table public.corporate_departments        enable row level security;
alter table public.corporate_employees          enable row level security;
alter table public.corporate_approval_rules     enable row level security;
alter table public.corporate_booking_approvals  enable row level security;
alter table public.corporate_cost_allocations   enable row level security;

grant select on public.corporate_cost_centres, public.corporate_travel_policies, public.corporate_departments,
                public.corporate_employees, public.corporate_approval_rules, public.corporate_booking_approvals,
                public.corporate_cost_allocations
  to authenticated;

create policy corporate_cost_centres_read on public.corporate_cost_centres for select to authenticated
  using (app.can_read_corporate(partner_id));
create policy corporate_travel_policies_read on public.corporate_travel_policies for select to authenticated
  using (app.can_read_corporate(partner_id));
create policy corporate_departments_read on public.corporate_departments for select to authenticated
  using (app.can_read_corporate(partner_id));
create policy corporate_approval_rules_read on public.corporate_approval_rules for select to authenticated
  using (app.can_read_corporate(partner_id));
create policy corporate_employees_read on public.corporate_employees for select to authenticated
  using (user_id = auth.uid() or app.can_read_corporate_people(partner_id));
create policy corporate_booking_approvals_read on public.corporate_booking_approvals for select to authenticated
  using (approver_user_id = auth.uid()
         or app.has_permission('corporate.approve', 'partner', partner_id)
         or exists (select 1 from public.bookings b where b.id = booking_id));
create policy corporate_cost_allocations_read on public.corporate_cost_allocations for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));
