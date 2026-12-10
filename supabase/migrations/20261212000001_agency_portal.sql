-- =============================================================================
-- 009 Agency portal & B2B bookings (blueprint §4.2, §8.2, §9.2)
--
-- * Bookings record who sold them: partner, parent partner, organisation, branch, team, agent.
-- * Visibility inside a partner follows the organisation:
--     agent (travel_agent / reseller_agent)  -> bookings and quotes they made
--     team manager                           -> their team's
--     branch manager                         -> their branch's (incl. its teams)
--     partner owner / admin                  -> the whole partner's
-- * Partner-owned customer profiles with saved travellers.
-- * Quotes: a priced itinerary for a customer that can later be turned into a booking.
-- =============================================================================

-- ------------------------------------------------------------- bookings --
alter table public.bookings
  add column team_id uuid references public.b2b_teams(id),
  add column quote_id uuid;
create index bookings_branch on public.bookings (branch_id, created_at desc) where branch_id is not null;
create index bookings_team on public.bookings (team_id, created_at desc) where team_id is not null;

create or replace function app.can_read_booking(p_booking public.bookings)
returns boolean language sql stable security definer set search_path = '' as $$
  select p_booking.booked_by_user_id = auth.uid()
      or exists (select 1 from public.customers c where c.id = p_booking.customer_id and c.user_id = auth.uid())
      or app.has_permission('bookings.read')
      or app.has_permission('bookings.read', 'tenant', p_booking.tenant_id)
      or (p_booking.partner_id is not null and app.has_permission('bookings.read', 'partner', p_booking.partner_id))
      or (p_booking.branch_id is not null and app.has_permission('bookings.read', 'branch', p_booking.branch_id))
      or (p_booking.team_id is not null and app.has_permission('bookings.read', 'team', p_booking.team_id))
$$;

-- Agents see what they sold, not the whole partner's book of business.
delete from public.role_permissions rp using public.roles r
where rp.role_id = r.id and r.tenant_id is null
  and r.code in ('travel_agent', 'reseller_agent') and rp.permission_code = 'bookings.read';

-- ------------------------------------------------------------ customers --
alter table public.customers
  add column customer_type text not null default 'individual' check (customer_type in ('individual', 'company')),
  add column notes text,
  add column created_by_user_id uuid references public.user_profiles(id);
create index customers_partner_name on public.customers (owner_partner_id, lower(full_name))
  where owner_partner_id is not null;

-- --------------------------------------------------------------- quotes --
create type public.quote_status as enum ('open', 'sent', 'booked', 'cancelled');

create or replace function app.generate_quote_reference()
returns text language plpgsql volatile set search_path = '' as $$
declare
  alphabet constant text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  candidate text;
begin
  loop
    candidate := 'QT';
    for i in 1..6 loop
      candidate := candidate || substr(alphabet, 1 + floor(random() * length(alphabet))::int, 1);
    end loop;
    exit when not exists (select 1 from public.quotes where reference = candidate);
  end loop;
  return candidate;
end $$;

create table public.quotes (
  id                 uuid primary key default gen_random_uuid(),
  reference          text not null unique,
  tenant_id          uuid not null references public.tenants(id),
  partner_id         uuid not null references public.b2b_partners(id),
  branch_id          uuid references public.b2b_branches(id),
  team_id            uuid references public.b2b_teams(id),
  customer_id        uuid not null references public.customers(id),
  created_by_user_id uuid not null references public.user_profiles(id),
  status             public.quote_status not null default 'open',
  search_criteria    jsonb not null,           -- to search again when the offer has gone
  offer              jsonb not null,           -- customer-facing itinerary and price at quote time
  match_key          text not null,            -- identifies the same flights and fare on a new search
  provider_code      text not null,
  currency           char(3) not null,
  total_amount       numeric(18,4) not null check (total_amount >= 0),
  valid_until        timestamptz not null,
  notes              text,
  booking_id         uuid references public.bookings(id),
  sent_at            timestamptz,
  sent_to            extensions.citext,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);
alter table public.quotes alter column reference set default app.generate_quote_reference();
create index quotes_partner on public.quotes (partner_id, created_at desc);
create index quotes_customer on public.quotes (customer_id, created_at desc);
create index quotes_creator on public.quotes (created_by_user_id, created_at desc);
create trigger quotes_updated_at before update on public.quotes
  for each row execute function app.set_updated_at();

alter table public.bookings add constraint bookings_quote_fk foreign key (quote_id) references public.quotes(id);

-- Same visibility rules as bookings.
create or replace function app.can_read_quote(p_quote public.quotes)
returns boolean language sql stable security definer set search_path = '' as $$
  select p_quote.created_by_user_id = auth.uid()
      or app.has_permission('bookings.read')
      or app.has_permission('bookings.read', 'partner', p_quote.partner_id)
      or (p_quote.branch_id is not null and app.has_permission('bookings.read', 'branch', p_quote.branch_id))
      or (p_quote.team_id is not null and app.has_permission('bookings.read', 'team', p_quote.team_id))
$$;
grant execute on function app.can_read_quote(public.quotes) to authenticated;

alter table public.quotes enable row level security;
grant select on public.quotes to authenticated;
create policy quotes_read on public.quotes for select to authenticated using (app.can_read_quote(quotes));
