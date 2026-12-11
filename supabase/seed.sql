-- =============================================================================
-- LOCAL DEVELOPMENT SEED ONLY. Never run against staging/production.
-- All dev users have the password:  Password123!
-- =============================================================================

-- Demo white-label brand
insert into public.tenants (id, code, name, kind, status, default_currency)
values ('00000000-0000-0000-0000-0000000000b1', 'demo-brand', 'Demo Travel Brand', 'white_label', 'active', 'EUR');

insert into public.tenant_domains (tenant_id, domain, is_primary, verified_at) values
  ('00000000-0000-0000-0000-000000000001', 'localhost',      true, now()),
  ('00000000-0000-0000-0000-0000000000b1', 'demo.localhost', true, now());

-- Helper to create a confirmed email/password user.
create or replace function pg_temp.seed_user(p_id uuid, p_email text, p_name text, p_tenant_code text default null)
returns void language plpgsql as $$
begin
  insert into auth.users (
    instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
    raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
    confirmation_token, recovery_token, email_change_token_new, email_change
  ) values (
    '00000000-0000-0000-0000-000000000000', p_id, 'authenticated', 'authenticated', p_email,
    extensions.crypt('Password123!', extensions.gen_salt('bf')), now(),
    '{"provider":"email","providers":["email"]}',
    jsonb_build_object('full_name', p_name) || coalesce(jsonb_build_object('tenant_code', p_tenant_code), '{}'::jsonb),
    now(), now(), '', '', '', ''
  );
  insert into auth.identities (id, user_id, provider_id, identity_data, provider, last_sign_in_at, created_at, updated_at)
  values (gen_random_uuid(), p_id, p_id::text,
          jsonb_build_object('sub', p_id::text, 'email', p_email, 'email_verified', true),
          'email', now(), now(), now());
end $$;

select pg_temp.seed_user('10000000-0000-0000-0000-000000000001', 'admin@flyzenia.local',     'Platform Admin');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000002', 'ops@flyzenia.local',       'Ops Admin');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000003', 'customer@flyzenia.local',  'Direct Customer');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000004', 'brandadmin@demo.local',    'Brand Admin', 'demo-brand');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000005', 'shopper@demo.local',       'Brand Shopper', 'demo-brand');

update public.user_profiles set actor_type = 'platform_staff'
 where id in ('10000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000002');
update public.user_profiles set actor_type = 'tenant_admin'
 where id = '10000000-0000-0000-0000-000000000004';

insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select '10000000-0000-0000-0000-000000000001'::uuid, id, 'platform'::public.scope_type, null::uuid from public.roles where code = 'super_admin' and tenant_id is null
union all
select '10000000-0000-0000-0000-000000000002'::uuid, id, 'platform'::public.scope_type, null::uuid from public.roles where code = 'operations_admin' and tenant_id is null
union all
select '10000000-0000-0000-0000-000000000004'::uuid, id, 'tenant'::public.scope_type, '00000000-0000-0000-0000-0000000000b1'::uuid from public.roles where code = 'tenant_admin' and tenant_id is null;

-- -----------------------------------------------------------------------------
-- Phase 1: mock flight provider, routing, pricing rules, FX (dev values)
-- -----------------------------------------------------------------------------
insert into public.flight_api_providers (id, code, name, adapter, is_enabled, timeout_ms)
values ('20000000-0000-0000-0000-000000000001', 'mock', 'Mock Flights (dev)', 'mock', true, 5000);

insert into public.provider_channel_settings (provider_id, scope_type, scope_value, is_enabled, priority) values
  ('20000000-0000-0000-0000-000000000001', 'channel', 'b2c',         true, 10),
  ('20000000-0000-0000-0000-000000000001', 'channel', 'white_label', true, 10),
  ('20000000-0000-0000-0000-000000000001', 'channel', 'b2b',         true, 10);

insert into public.pricing_rules (name, kind, sales_channel, tenant_id, percent, fixed_amount, currency, per_passenger, priority) values
  ('Platform default markup',     'markup',      null,          null,                                   5.0, 0,  'USD', false, 100),
  ('B2C booking fee',             'service_fee', 'b2c',         null,                                   0,   12, 'USD', false, 100),
  ('Demo brand markup',           'markup',      'white_label', '00000000-0000-0000-0000-0000000000b1', 8.0, 0,  'EUR', false, 50),
  ('Demo brand per-passenger fee','service_fee', 'white_label', '00000000-0000-0000-0000-0000000000b1', 0,   7,  'EUR', true,  50);

insert into public.fx_rates (base, quote, rate, source) values
  ('USD', 'EUR', 0.9200000000, 'dev-static'),
  ('EUR', 'USD', 1.0870000000, 'dev-static'),
  ('USD', 'GBP', 0.7900000000, 'dev-static'),
  ('GBP', 'USD', 1.2660000000, 'dev-static'),
  ('USD', 'INR', 84.0000000000, 'dev-static'),
  ('INR', 'USD', 0.0119000000, 'dev-static');

-- -----------------------------------------------------------------------------
-- Phase 2: B2B partners (dev values)
-- -----------------------------------------------------------------------------
select pg_temp.seed_user('10000000-0000-0000-0000-000000000006', 'b2b@flyzenia.local',      'B2B Manager');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000007', 'owner@skyline.local',     'Sky Owner');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000008', 'agent@skyline.local',     'Sky Agent');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000009', 'branchmgr@skyline.local', 'Sky Branch Manager');

update public.user_profiles set actor_type = 'platform_staff' where id = '10000000-0000-0000-0000-000000000006';

-- Active agency with branches and teams enabled
insert into public.b2b_partners (id, partner_code, partner_type, legal_name, trading_name, status, currency, country,
                                 created_via, approved_at, approved_by)
values ('30000000-0000-0000-0000-000000000001', 'AG10000', 'agency', 'Skyline Travel Ltd', 'Skyline Travel', 'active',
        'GBP', 'GB', 'invitation', now(), '10000000-0000-0000-0000-000000000006');
insert into public.b2b_partner_profiles (partner_id, contact_name, contact_email, address, registration_number,
                                         agreement_reference, agreement_signed_at, risk_rating)
values ('30000000-0000-0000-0000-000000000001', 'Sky Owner', 'owner@skyline.local',
        '{"line1":"1 Station Road","city":"London","postal_code":"N1 1AA","country":"GB"}', '09876543',
        'AGR-2026-001', current_date, 'low');
insert into public.b2b_partner_settings (partner_id, branches_enabled, teams_enabled, payment_methods)
values ('30000000-0000-0000-0000-000000000001', true, true, array['customer_payment']);
insert into public.b2b_organisations (id, partner_id, name)
values ('30000000-0000-0000-0000-0000000000a1', '30000000-0000-0000-0000-000000000001', 'Skyline Travel');
insert into public.b2b_branches (id, organisation_id, partner_id, name, code)
values ('30000000-0000-0000-0000-0000000000b1', '30000000-0000-0000-0000-0000000000a1',
        '30000000-0000-0000-0000-000000000001', 'London HQ', 'LON');
insert into public.b2b_teams (id, branch_id, partner_id, name)
values ('30000000-0000-0000-0000-0000000000c1', '30000000-0000-0000-0000-0000000000b1',
        '30000000-0000-0000-0000-000000000001', 'Leisure');
insert into public.partner_documents (partner_id, doc_type, storage_path, file_name, content_type, size_bytes, status,
                                      reviewed_by, reviewed_at)
values ('30000000-0000-0000-0000-000000000001', 'business_registration', 'seed/skyline/registration.pdf',
        'registration.pdf', 'application/pdf', 1024, 'approved', '10000000-0000-0000-0000-000000000006', now());

update public.user_profiles set actor_type = 'partner_user', partner_id = '30000000-0000-0000-0000-000000000001'
 where id in ('10000000-0000-0000-0000-000000000007', '10000000-0000-0000-0000-000000000008',
              '10000000-0000-0000-0000-000000000009');
insert into public.b2b_partner_users (partner_id, user_id, job_title, status, activated_at) values
  ('30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000007', 'Managing Director', 'active', now()),
  ('30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000008', 'Travel Consultant', 'active', now()),
  ('30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000009', 'Branch Manager', 'active', now());
insert into public.b2b_user_assignments (user_id, branch_id, team_id) values
  ('10000000-0000-0000-0000-000000000008', '30000000-0000-0000-0000-0000000000b1', '30000000-0000-0000-0000-0000000000c1'),
  ('10000000-0000-0000-0000-000000000009', '30000000-0000-0000-0000-0000000000b1', null);

insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select x.user_id, r.id, x.scope::public.scope_type, x.scope_id
from (values
  ('10000000-0000-0000-0000-000000000006'::uuid, 'b2b_manager',    'platform', null::uuid),
  ('10000000-0000-0000-0000-000000000007'::uuid, 'partner_owner',  'partner',  '30000000-0000-0000-0000-000000000001'::uuid),
  ('10000000-0000-0000-0000-000000000008'::uuid, 'travel_agent',   'partner',  '30000000-0000-0000-0000-000000000001'::uuid),
  ('10000000-0000-0000-0000-000000000009'::uuid, 'branch_manager', 'branch',   '30000000-0000-0000-0000-0000000000b1'::uuid)
) as x(user_id, role_code, scope, scope_id)
join public.roles r on r.code = x.role_code and r.tenant_id is null;

-- An open application waiting for review
insert into public.b2b_partners (id, partner_type, legal_name, country, currency, created_via)
values ('30000000-0000-0000-0000-000000000002', 'corporate', 'Bluebird Engineering plc', 'GB', 'GBP', 'application');
insert into public.b2b_partner_profiles (partner_id, contact_name, contact_email, notes)
values ('30000000-0000-0000-0000-000000000002', 'Travel Desk', 'travel@bluebird.example',
        'Applicant message: about 40 trips a month, mostly UK domestic and Europe.');
insert into public.b2b_partner_settings (partner_id) values ('30000000-0000-0000-0000-000000000002');
insert into public.b2b_organisations (partner_id, name) values ('30000000-0000-0000-0000-000000000002', 'Bluebird Engineering');

-- -----------------------------------------------------------------------------
-- Phase 4: B2B commercials (dev values)
-- -----------------------------------------------------------------------------
select pg_temp.seed_user('10000000-0000-0000-0000-000000000010', 'finance@flyzenia.local',  'Finance Admin');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000011', 'finance@skyline.local',   'Sky Finance');
update public.user_profiles set actor_type = 'platform_staff' where id = '10000000-0000-0000-0000-000000000010';
update public.user_profiles set actor_type = 'partner_user', partner_id = '30000000-0000-0000-0000-000000000001'
 where id = '10000000-0000-0000-0000-000000000011';
insert into public.b2b_partner_users (partner_id, user_id, job_title, status, activated_at) values
  ('30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000011', 'Accounts', 'active', now());
insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select x.user_id, r.id, x.scope::public.scope_type, x.scope_id
from (values
  ('10000000-0000-0000-0000-000000000010'::uuid, 'finance_admin',        'platform', null::uuid),
  ('10000000-0000-0000-0000-000000000011'::uuid, 'partner_finance_user', 'partner',  '30000000-0000-0000-0000-000000000001'::uuid)
) as x(user_id, role_code, scope, scope_id)
join public.roles r on r.code = x.role_code and r.tenant_id is null;

-- Pricing profile for standard agencies: lower platform markup, a net-fare discount and 1.5% commission
insert into public.b2b_pricing_profiles (id, tenant_id, name, description, created_by)
values ('50000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000001', 'Agency Standard',
        'Default terms for IATA agencies', '10000000-0000-0000-0000-000000000006');
insert into public.pricing_rules (name, kind, sales_channel, pricing_profile_id, percent, fixed_amount, currency, priority) values
  ('Agency Standard markup',     'markup',              'b2b', '50000000-0000-0000-0000-000000000001', 3.0, 0, 'GBP', 100),
  ('Agency Standard net fares',  'negotiated_discount', 'b2b', '50000000-0000-0000-0000-000000000001', 1.0, 0, 'GBP', 100),
  ('Agency Standard commission', 'commission',          'b2b', '50000000-0000-0000-0000-000000000001', 1.5, 0, 'GBP', 100);
-- Skyline's own markup on what its customers pay
insert into public.pricing_rules (name, kind, sales_channel, partner_id, percent, fixed_amount, currency, per_passenger, priority, created_by) values
  ('Skyline service charge', 'agency_markup', 'b2b', '30000000-0000-0000-0000-000000000001', 0, 15, 'GBP', true, 100,
   '10000000-0000-0000-0000-000000000007');

update public.b2b_partner_settings
   set pricing_profile_id = '50000000-0000-0000-0000-000000000001',
       payment_methods = array['customer_payment', 'wallet', 'credit']
 where partner_id = '30000000-0000-0000-0000-000000000001';
insert into public.b2b_credit_accounts (partner_id, tenant_id, currency, credit_limit, payment_terms_days, updated_by)
values ('30000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000001', 'GBP', 5000, 30,
        '10000000-0000-0000-0000-000000000010');
