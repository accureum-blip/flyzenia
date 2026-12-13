-- =============================================================================
-- LOCAL DEVELOPMENT SEED ONLY. Never run against staging/production.
-- All dev users have the password:  Password123!
-- =============================================================================

-- Demo white-label brand
insert into public.tenants (id, code, name, kind, status, default_currency)
values ('00000000-0000-0000-0000-0000000000b1', 'demo-brand', 'Demo Travel Brand', 'white_label', 'active', 'EUR');

insert into public.tenant_domains (tenant_id, domain, is_primary, verified_at, status, kind) values
  ('00000000-0000-0000-0000-000000000001', 'localhost',      true, now(), 'verified', 'platform'),
  ('00000000-0000-0000-0000-0000000000b1', 'demo.localhost', true, now(), 'verified', 'platform');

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
  ('20000000-0000-0000-0000-000000000001', 'channel', 'b2b',         true, 10),
  ('20000000-0000-0000-0000-000000000001', 'channel', 'api',         true, 10);

-- Test suppliers for hotels, cars and cruises (docs/AGENCY_CRM.md, part D).
insert into public.flight_api_providers (id, code, name, adapter, product, is_enabled, timeout_ms) values
  ('20000000-0000-0000-0000-000000000011', 'mock_hotels',  'Test Hotels (dev)',      'mock_hotel',  'hotel',  true, 5000),
  ('20000000-0000-0000-0000-000000000012', 'mock_cars',    'Test Car Rental (dev)',  'mock_car',    'car',    true, 5000),
  ('20000000-0000-0000-0000-000000000013', 'mock_cruises', 'Test Cruises (dev)',     'mock_cruise', 'cruise', true, 5000);

insert into public.provider_channel_settings (provider_id, scope_type, scope_value, is_enabled, priority)
select p.id, 'channel', c, true, 10
from (values ('20000000-0000-0000-0000-000000000011'::uuid), ('20000000-0000-0000-0000-000000000012'::uuid),
             ('20000000-0000-0000-0000-000000000013'::uuid)) p(id)
cross join unnest(array['b2c', 'white_label']) c;

insert into public.pricing_rules (name, kind, sales_channel, tenant_id, percent, fixed_amount, currency, per_passenger, priority, product) values
  ('Platform hotel markup',        'markup', null,          null,                                   10.0, 0, 'USD', false, 100, 'hotel'),
  ('Platform car markup',          'markup', null,          null,                                   8.0,  0, 'USD', false, 100, 'car'),
  ('Platform cruise markup',       'markup', null,          null,                                   6.0,  0, 'USD', false, 100, 'cruise'),
  ('Demo brand hotel markup',      'markup', 'white_label', '00000000-0000-0000-0000-0000000000b1', 12.0, 0, 'EUR', false, 50,  'hotel');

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
  ('INR', 'USD', 0.0119000000, 'dev-static'),
  ('EUR', 'GBP', 0.8590000000, 'dev-static'),
  ('GBP', 'EUR', 1.1640000000, 'dev-static');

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

-- -----------------------------------------------------------------------------
-- Phase 5: corporate travel (dev values)
-- Northwind Industries: active corporate, pays on account (credit), one travel policy,
-- approval for out-of-policy trips by the line manager and for anything over 2,000 GBP by any approver.
-- -----------------------------------------------------------------------------
select pg_temp.seed_user('10000000-0000-0000-0000-000000000012', 'travelmgr@northwind.local', 'Tara Manager');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000013', 'approver@northwind.local',  'Alex Approver');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000014', 'traveller@northwind.local', 'Tom Traveller');

insert into public.b2b_partners (id, partner_code, partner_type, legal_name, trading_name, status, currency, country,
                                 created_via, approved_at, approved_by)
values ('30000000-0000-0000-0000-000000000003', 'CO10000', 'corporate', 'Northwind Industries Ltd', 'Northwind',
        'active', 'GBP', 'GB', 'invitation', now(), '10000000-0000-0000-0000-000000000006');
insert into public.b2b_partner_profiles (partner_id, contact_name, contact_email, registration_number,
                                         agreement_reference, agreement_signed_at, risk_rating)
values ('30000000-0000-0000-0000-000000000003', 'Tara Manager', 'travelmgr@northwind.local', '11223344',
        'AGR-2026-CO1', current_date, 'low');
insert into public.b2b_partner_settings (partner_id, payment_methods)
values ('30000000-0000-0000-0000-000000000003', array['credit']);
insert into public.b2b_organisations (partner_id, name) values ('30000000-0000-0000-0000-000000000003', 'Northwind');
insert into public.b2b_credit_accounts (partner_id, tenant_id, currency, credit_limit, payment_terms_days, updated_by)
values ('30000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000001', 'GBP', 20000, 30,
        '10000000-0000-0000-0000-000000000010');

update public.user_profiles set actor_type = 'partner_user', partner_id = '30000000-0000-0000-0000-000000000003'
 where id in ('10000000-0000-0000-0000-000000000012', '10000000-0000-0000-0000-000000000013',
              '10000000-0000-0000-0000-000000000014');
insert into public.b2b_partner_users (partner_id, user_id, job_title, status, activated_at) values
  ('30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000012', 'Travel Manager', 'active', now()),
  ('30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000013', 'Head of Engineering', 'active', now()),
  ('30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000014', 'Field Engineer', 'active', now());
insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select x.user_id, r.id, 'partner', '30000000-0000-0000-0000-000000000003'
from (values
  ('10000000-0000-0000-0000-000000000012'::uuid, 'corporate_travel_manager'),
  ('10000000-0000-0000-0000-000000000013'::uuid, 'corporate_approver'),
  ('10000000-0000-0000-0000-000000000013'::uuid, 'corporate_traveller'),
  ('10000000-0000-0000-0000-000000000014'::uuid, 'corporate_traveller')
) as x(user_id, role_code)
join public.roles r on r.code = x.role_code and r.tenant_id is null;

insert into public.corporate_cost_centres (id, partner_id, code, name) values
  ('60000000-0000-0000-0000-0000000000c1', '30000000-0000-0000-0000-000000000003', 'ENG-100', 'Engineering'),
  ('60000000-0000-0000-0000-0000000000c2', '30000000-0000-0000-0000-000000000003', 'SAL-200', 'Sales'),
  ('60000000-0000-0000-0000-0000000000c3', '30000000-0000-0000-0000-000000000003', 'ADM-900', 'Administration');
insert into public.corporate_travel_policies (id, partner_id, name, is_default, max_cabin, long_haul_minutes,
                                              long_haul_max_cabin, max_fare_amount, min_advance_days, created_by)
values ('60000000-0000-0000-0000-0000000000a1', '30000000-0000-0000-0000-000000000003', 'Standard', true,
        'economy', 480, 'premium_economy', 1500, 7, '10000000-0000-0000-0000-000000000012');
insert into public.corporate_departments (id, partner_id, name, cost_centre_id, approver_user_id) values
  ('60000000-0000-0000-0000-0000000000d1', '30000000-0000-0000-0000-000000000003', 'Engineering',
   '60000000-0000-0000-0000-0000000000c1', '10000000-0000-0000-0000-000000000013'),
  ('60000000-0000-0000-0000-0000000000d2', '30000000-0000-0000-0000-000000000003', 'Sales',
   '60000000-0000-0000-0000-0000000000c2', '10000000-0000-0000-0000-000000000013'),
  ('60000000-0000-0000-0000-0000000000d3', '30000000-0000-0000-0000-000000000003', 'Administration',
   '60000000-0000-0000-0000-0000000000c3', null);
insert into public.corporate_approval_rules (partner_id, name, trigger, amount_threshold, approver, priority, created_by) values
  ('30000000-0000-0000-0000-000000000003', 'Big-ticket trips', 'amount_over', 2000, 'any_approver', 10,
   '10000000-0000-0000-0000-000000000012'),
  ('30000000-0000-0000-0000-000000000003', 'Out of policy', 'out_of_policy', null, 'line_manager', 50,
   '10000000-0000-0000-0000-000000000012');

-- The company's customer profile holds the employees' traveller records (passport data is added in the app,
-- where it is encrypted).
insert into public.customers (id, tenant_id, owner_partner_id, full_name, email, customer_type)
values ('60000000-0000-0000-0000-0000000000e0', '00000000-0000-0000-0000-000000000001',
        '30000000-0000-0000-0000-000000000003', 'Northwind Industries Ltd', 'travelmgr@northwind.local', 'company');
insert into public.travellers (id, customer_id, title, given_name, family_name, date_of_birth, gender, nationality) values
  ('60000000-0000-0000-0000-0000000000f2', '60000000-0000-0000-0000-0000000000e0', 'ms', 'Tara', 'Manager', '1979-03-12', 'female', 'GB'),
  ('60000000-0000-0000-0000-0000000000f3', '60000000-0000-0000-0000-0000000000e0', 'mx', 'Alex', 'Approver', '1975-07-30', 'unspecified', 'GB'),
  ('60000000-0000-0000-0000-0000000000f4', '60000000-0000-0000-0000-0000000000e0', 'mr', 'Tom', 'Traveller', '1990-11-05', 'male', 'GB');
insert into public.corporate_employees (id, partner_id, user_id, traveller_id, email, employee_number, job_title,
                                        department_id, manager_employee_id, created_by) values
  ('60000000-0000-0000-0000-000000000002', '30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000012',
   '60000000-0000-0000-0000-0000000000f2', 'travelmgr@northwind.local', 'E-1001', 'Travel Manager',
   '60000000-0000-0000-0000-0000000000d3', null, '10000000-0000-0000-0000-000000000012'),
  ('60000000-0000-0000-0000-000000000003', '30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000013',
   '60000000-0000-0000-0000-0000000000f3', 'approver@northwind.local', 'E-1002', 'Head of Engineering',
   '60000000-0000-0000-0000-0000000000d1', null, '10000000-0000-0000-0000-000000000012'),
  ('60000000-0000-0000-0000-000000000004', '30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000014',
   '60000000-0000-0000-0000-0000000000f4', 'traveller@northwind.local', 'E-2001', 'Field Engineer',
   '60000000-0000-0000-0000-0000000000d1', '60000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000012');

-- -----------------------------------------------------------------------------
-- Phase 6: wholesaler / reseller network (dev values)
-- Atlas Wholesale (root) -> Harbour Travel Network (sub-reseller, +2 %) -> Meridian Travel (sub-agent,
-- +1 % and 5 GBP per passenger). Meridian's net includes both markups; Atlas and Harbour earn theirs
-- when Meridian's bookings are ticketed.
-- -----------------------------------------------------------------------------
select pg_temp.seed_user('10000000-0000-0000-0000-000000000015', 'owner@atlas.local',    'Ava Atlas');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000016', 'owner@harbour.local',  'Hal Harbour');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000017', 'agent@meridian.local', 'Mia Meridian');

insert into public.b2b_partners (id, partner_code, partner_type, legal_name, trading_name, status, currency, country,
                                 created_via, approved_at, approved_by) values
  ('30000000-0000-0000-0000-000000000004', 'WS20001', 'wholesaler', 'Atlas Wholesale Ltd', 'Atlas Wholesale',
   'active', 'GBP', 'GB', 'invitation', now(), '10000000-0000-0000-0000-000000000006'),
  ('30000000-0000-0000-0000-000000000005', 'WS20002', 'wholesaler', 'Harbour Travel Network Ltd', 'Harbour Travel',
   'active', 'GBP', 'GB', 'reseller', now(), '10000000-0000-0000-0000-000000000006'),
  ('30000000-0000-0000-0000-000000000006', 'AG20003', 'agency', 'Meridian Travel Ltd', 'Meridian Travel',
   'active', 'GBP', 'GB', 'reseller', now(), '10000000-0000-0000-0000-000000000006');
insert into public.b2b_partner_profiles (partner_id, contact_name, contact_email, registration_number,
                                         agreement_reference, agreement_signed_at, risk_rating) values
  ('30000000-0000-0000-0000-000000000004', 'Ava Atlas',    'owner@atlas.local',    '55660001', 'AGR-2026-WS1', current_date, 'low'),
  ('30000000-0000-0000-0000-000000000005', 'Hal Harbour',  'owner@harbour.local',  '55660002', 'AGR-2026-WS2', current_date, 'low'),
  ('30000000-0000-0000-0000-000000000006', 'Mia Meridian', 'agent@meridian.local', '55660003', 'AGR-2026-AG3', current_date, 'medium');
insert into public.b2b_partner_settings (partner_id, hierarchy_enabled, payment_methods) values
  ('30000000-0000-0000-0000-000000000004', true,  array['customer_payment', 'wallet', 'credit']),
  ('30000000-0000-0000-0000-000000000005', true,  array['customer_payment', 'credit']),
  ('30000000-0000-0000-0000-000000000006', false, array['customer_payment', 'credit']);
insert into public.b2b_organisations (partner_id, name) values
  ('30000000-0000-0000-0000-000000000004', 'Atlas Wholesale'),
  ('30000000-0000-0000-0000-000000000005', 'Harbour Travel'),
  ('30000000-0000-0000-0000-000000000006', 'Meridian Travel');
insert into public.b2b_credit_accounts (partner_id, tenant_id, currency, credit_limit, payment_terms_days, updated_by) values
  ('30000000-0000-0000-0000-000000000004', '00000000-0000-0000-0000-000000000001', 'GBP', 10000, 30, '10000000-0000-0000-0000-000000000010'),
  ('30000000-0000-0000-0000-000000000005', '00000000-0000-0000-0000-000000000001', 'GBP', 5000, 30, '10000000-0000-0000-0000-000000000010'),
  ('30000000-0000-0000-0000-000000000006', '00000000-0000-0000-0000-000000000001', 'GBP', 5000, 14, '10000000-0000-0000-0000-000000000010');

update public.user_profiles set actor_type = 'partner_user', partner_id = '30000000-0000-0000-0000-000000000004'
 where id = '10000000-0000-0000-0000-000000000015';
update public.user_profiles set actor_type = 'partner_user', partner_id = '30000000-0000-0000-0000-000000000005'
 where id = '10000000-0000-0000-0000-000000000016';
update public.user_profiles set actor_type = 'partner_user', partner_id = '30000000-0000-0000-0000-000000000006'
 where id = '10000000-0000-0000-0000-000000000017';
insert into public.b2b_partner_users (partner_id, user_id, job_title, status, activated_at) values
  ('30000000-0000-0000-0000-000000000004', '10000000-0000-0000-0000-000000000015', 'Managing Director', 'active', now()),
  ('30000000-0000-0000-0000-000000000005', '10000000-0000-0000-0000-000000000016', 'Owner', 'active', now()),
  ('30000000-0000-0000-0000-000000000006', '10000000-0000-0000-0000-000000000017', 'Travel Consultant', 'active', now());
insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select x.user_id, r.id, 'partner', x.partner_id
from (values
  ('10000000-0000-0000-0000-000000000015'::uuid, 'partner_owner', '30000000-0000-0000-0000-000000000004'::uuid),
  ('10000000-0000-0000-0000-000000000016'::uuid, 'partner_owner', '30000000-0000-0000-0000-000000000005'::uuid),
  ('10000000-0000-0000-0000-000000000017'::uuid, 'travel_agent',  '30000000-0000-0000-0000-000000000006'::uuid)
) as x(user_id, role_code, partner_id)
join public.roles r on r.code = x.role_code and r.tenant_id is null;

insert into public.b2b_partner_relationships (id, parent_partner_id, child_partner_id, relationship_type,
                                              account_reference, created_by) values
  ('70000000-0000-0000-0000-000000000001', '30000000-0000-0000-0000-000000000004',
   '30000000-0000-0000-0000-000000000005', 'sub_reseller', 'ATL-HTN-01', '10000000-0000-0000-0000-000000000015'),
  ('70000000-0000-0000-0000-000000000002', '30000000-0000-0000-0000-000000000005',
   '30000000-0000-0000-0000-000000000006', 'sub_agent', 'HTN-0042', '10000000-0000-0000-0000-000000000016');
insert into public.b2b_reseller_terms (relationship_id, parent_partner_id, child_partner_id, markup_percent,
                                       markup_fixed, per_passenger, currency, note, created_by) values
  ('70000000-0000-0000-0000-000000000001', '30000000-0000-0000-0000-000000000004',
   '30000000-0000-0000-0000-000000000005', 2, 0, true, 'GBP', 'Network rate 2026',
   '10000000-0000-0000-0000-000000000015'),
  ('70000000-0000-0000-0000-000000000002', '30000000-0000-0000-0000-000000000005',
   '30000000-0000-0000-0000-000000000006', 1, 5, true, 'GBP', 'Standard sub-agent terms',
   '10000000-0000-0000-0000-000000000016');


-- -----------------------------------------------------------------------------
-- Phase 8: white-label brand set-up, subscription plans
-- -----------------------------------------------------------------------------
update public.tenants set legal_name = 'Demo Travel Brand GmbH', contact_email = 'brandadmin@demo.local',
                          activated_at = now()
 where id = '00000000-0000-0000-0000-0000000000b1';
insert into public.tenant_branding (tenant_id, display_name, tagline, primary_color, accent_color, font, hero_heading,
                                    hero_text, footer_text, support_email, support_phone)
values ('00000000-0000-0000-0000-0000000000b1', 'Demo Travel Brand', 'Fly further for less', '#0f766e', '#f97316',
        'rounded', 'Where to next?', 'Compare fares from leading airlines and book in minutes.',
        'Demo Travel Brand GmbH · Musterstraße 1 · Berlin', 'help@demo.local', '+49 30 1234567');
insert into public.tenant_settings (tenant_id, currencies) values
  ('00000000-0000-0000-0000-0000000000b1', array['EUR', 'GBP', 'USD']);
update public.tenant_settings set currencies = array['USD', 'EUR', 'GBP'],
       allowed_products = array['flights', 'hotels', 'cars', 'cruises'],
       products = array['flights', 'hotels', 'cars', 'cruises']
 where tenant_id = '00000000-0000-0000-0000-000000000001';

insert into public.subscription_plans (id, code, name, description, currency, monthly_fee, included_bookings, booking_fee,
                                       sales_percent, max_custom_domains) values
  ('90000000-0000-0000-0000-000000000001', 'starter', 'Starter', 'For new brands: low monthly fee, pay per booking.',
   'EUR', 199, 50, 1.50, 0, 2),
  ('90000000-0000-0000-0000-000000000002', 'growth', 'Growth', 'For established brands: more bookings included.',
   'EUR', 499, 500, 1.00, 0.50, 10);
insert into public.tenant_subscriptions (tenant_id, plan_id, currency, monthly_fee, included_bookings, booking_fee,
                                         sales_percent, max_custom_domains, starts_on)
select '00000000-0000-0000-0000-0000000000b1', id, currency, monthly_fee, included_bookings, booking_fee, sales_percent,
       max_custom_domains, (date_trunc('month', now()) - interval '2 months')::date
from public.subscription_plans where code = 'starter';


-- -----------------------------------------------------------------------------
-- Phase 9: API distribution — plans, and an API client for Skyline with a known development key
-- -----------------------------------------------------------------------------
insert into public.api_plans (id, code, name, description, currency, monthly_fee, included_requests,
                              overage_per_1000, booking_fee, requests_per_minute, searches_per_day) values
  ('a0000000-0000-0000-0000-000000000001', 'api-basic', 'API Basic', 'Integrations getting started.',
   'GBP', 99, 10000, 2.00, 1.00, 60, 5000),
  ('a0000000-0000-0000-0000-000000000002', 'api-pro', 'API Pro', 'High-volume distribution.',
   'GBP', 499, 250000, 1.00, 0.50, 600, null);

insert into public.customers (id, tenant_id, owner_partner_id, customer_type, full_name, email) values
  ('a0000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-000000000001',
   '30000000-0000-0000-0000-000000000001', 'company', 'API: Skyline Booking API', 'api@skyline.local');
insert into public.api_clients (id, tenant_id, partner_id, customer_id, name, contact_email, created_by) values
  ('a0000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-000000000001',
   '30000000-0000-0000-0000-000000000001', 'a0000000-0000-0000-0000-0000000000c1', 'Skyline Booking API',
   'api@skyline.local', '10000000-0000-0000-0000-000000000002');
insert into public.api_subscriptions (api_client_id, plan_id, currency, monthly_fee, included_requests,
                                      overage_per_1000, booking_fee, requests_per_minute, searches_per_day, starts_on)
select 'a0000000-0000-0000-0000-0000000000a1', id, currency, monthly_fee, included_requests, overage_per_1000,
       booking_fee, requests_per_minute, searches_per_day, (date_trunc('month', now()) - interval '1 month')::date
from public.api_plans where code = 'api-basic';
-- Development only: fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001
insert into public.api_keys (api_client_id, name, prefix, key_hash, scopes) values
  ('a0000000-0000-0000-0000-0000000000a1', 'Development key', 'fz_live_skyline1',
   encode(extensions.digest('fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001', 'sha256'), 'hex'),
   array['search', 'bookings.read', 'bookings.write', 'bookings.cancel']);

-- -----------------------------------------------------------------------------
-- Phase 10: marketing — a demo metasearch channel and a marketing admin
-- -----------------------------------------------------------------------------
select pg_temp.seed_user('10000000-0000-0000-0000-000000000018', 'marketing@flyzenia.local', 'Marketing Admin');
update public.user_profiles set actor_type = 'platform_staff' where id = '10000000-0000-0000-0000-000000000018';
insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select '10000000-0000-0000-0000-000000000018'::uuid, id, 'platform'::public.scope_type, null
from public.roles where code = 'marketing_admin' and tenant_id is null;

-- Development only feed token: mkt_demometa_DevOnlyFeedTokenDoNotUseInProduction000001
insert into public.marketing_channels (id, code, name, kind, is_enabled, feed_token_prefix, feed_token_hash,
                                       cpa_percent, attribution_days, created_by) values
  ('b0000000-0000-0000-0000-000000000001', 'demo-meta', 'Demo Metasearch', 'metasearch', true, 'mkt_demometa',
   encode(extensions.digest('mkt_demometa_DevOnlyFeedTokenDoNotUseInProduction000001', 'sha256'), 'hex'),
   2.00, 30, '10000000-0000-0000-0000-000000000001');
insert into public.marketing_channel_scopes (channel_id, scope_type, scope_value, is_enabled) values
  ('b0000000-0000-0000-0000-000000000001', 'tenant', '00000000-0000-0000-0000-000000000001', true),
  ('b0000000-0000-0000-0000-000000000001', 'tenant', '00000000-0000-0000-0000-0000000000b1', true);
insert into public.marketing_campaigns (id, channel_id, code, name) values
  ('b0000000-0000-0000-0000-0000000000c1', 'b0000000-0000-0000-0000-000000000001', 'winter-sale', 'Winter sale');
