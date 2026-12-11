-- =============================================================================
-- Support cases (blueprint §7 "Support", plan migration 016)
--
-- A ticket is raised by a requester (customer, partner user or staff on someone's behalf), optionally about a
-- booking, and handled by platform support. Visibility:
--   * platform staff with support.read: every ticket; support.manage: reply, internal notes, assign, status
--   * partner users with support.read at the partner: their partner's tickets
--   * the requester: their own tickets
-- Internal notes are visible to platform support only. Writes go through the API.
-- First-response SLA by priority: urgent 4h, high 8h, normal 24h, low 72h (sla_due_at, set by the API).
-- =============================================================================

create type public.support_status as enum ('open', 'in_progress', 'waiting_on_requester', 'resolved', 'closed');
create type public.support_priority as enum ('low', 'normal', 'high', 'urgent');

create or replace function app.generate_support_reference()
returns text language plpgsql volatile set search_path = '' as $$
declare
  alphabet constant text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  candidate text;
begin
  loop
    candidate := 'SP';
    for i in 1..6 loop
      candidate := candidate || substr(alphabet, 1 + floor(random() * length(alphabet))::int, 1);
    end loop;
    exit when not exists (select 1 from public.support_tickets where reference = candidate);
  end loop;
  return candidate;
end $$;

create table public.support_tickets (
  id                   uuid primary key default gen_random_uuid(),
  reference            text not null unique,
  tenant_id            uuid not null references public.tenants(id),
  partner_id           uuid references public.b2b_partners(id),
  requester_user_id    uuid references public.user_profiles(id),
  requester_name       text not null,
  requester_email      extensions.citext,
  booking_id           uuid references public.bookings(id),
  subject              text not null check (length(subject) between 3 and 200),
  category             text not null default 'other' check (category in
                         ('booking_change', 'cancellation_refund', 'payment', 'schedule_change', 'ticketing',
                          'account', 'technical', 'other')),
  priority             public.support_priority not null default 'normal',
  status               public.support_status not null default 'open',
  assigned_to_user_id  uuid references public.user_profiles(id),
  created_by_user_id   uuid references public.user_profiles(id),
  sla_due_at           timestamptz not null,
  first_response_at    timestamptz,
  resolved_at          timestamptz,
  last_message_at      timestamptz not null default now(),
  last_message_by      text not null default 'requester' check (last_message_by in ('requester', 'staff', 'system')),
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);
alter table public.support_tickets alter column reference set default app.generate_support_reference();
create index support_tickets_queue on public.support_tickets (status, priority, last_message_at desc);
create index support_tickets_partner on public.support_tickets (partner_id, created_at desc) where partner_id is not null;
create index support_tickets_requester on public.support_tickets (requester_user_id, created_at desc);
create index support_tickets_booking on public.support_tickets (booking_id) where booking_id is not null;
create index support_tickets_assignee on public.support_tickets (assigned_to_user_id) where assigned_to_user_id is not null;
create trigger support_tickets_updated_at before update on public.support_tickets
  for each row execute function app.set_updated_at();

create table public.support_messages (
  id              uuid primary key default gen_random_uuid(),
  ticket_id       uuid not null references public.support_tickets(id) on delete cascade,
  author_user_id  uuid references public.user_profiles(id),
  author_kind     text not null check (author_kind in ('requester', 'staff', 'system')),
  body            text not null check (length(body) between 1 and 20000),
  is_internal     boolean not null default false,
  created_at      timestamptz not null default now(),
  check (not is_internal or author_kind in ('staff', 'system'))
);
create index support_messages_ticket on public.support_messages (ticket_id, created_at);

-- --------------------------------------------------------------------- RLS --
alter table public.support_tickets  enable row level security;
alter table public.support_messages enable row level security;
grant select on public.support_tickets, public.support_messages to authenticated;

create or replace function app.can_read_support_ticket(p public.support_tickets)
returns boolean language sql stable security definer set search_path = '' as $$
  select p.requester_user_id = auth.uid()
      or app.has_permission('support.read')
      or (p.partner_id is not null and app.has_permission('support.read', 'partner', p.partner_id))
$$;
grant execute on function app.can_read_support_ticket(public.support_tickets) to authenticated;

create policy support_tickets_read on public.support_tickets for select to authenticated
  using (app.can_read_support_ticket(support_tickets));
-- Messages inherit the ticket's visibility; internal notes are for platform support only.
create policy support_messages_read on public.support_messages for select to authenticated
  using (exists (select 1 from public.support_tickets t where t.id = ticket_id)
         and (not is_internal or (select app.has_permission('support.read'))));

-- Platform-wide permission of another user (backend only: choosing ticket assignees).
create or replace function app.has_permission_for(p_user uuid, p_permission text)
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (
    select 1
    from public.user_role_assignments a
    join public.role_permissions rp on rp.role_id = a.role_id
    join public.user_profiles u on u.id = a.user_id
    where a.user_id = p_user and u.status = 'active' and a.revoked_at is null
      and (a.expires_at is null or a.expires_at > now())
      and rp.permission_code = p_permission and a.scope_type = 'platform')
$$;
revoke execute on function app.has_permission_for(uuid, text) from public, anon, authenticated;
grant execute on function app.has_permission_for(uuid, text) to service_role;
