-- Agency access (docs/AGENCY_CRM.md, part A): the master CRM decides which products each brand may sell; the brand
-- chooses which of those its storefront shows. Supplier access per brand uses tenant-scope routing rows that the
-- platform sets (brand_managed = false), which the brand cannot change.

alter table public.tenant_settings drop constraint tenant_settings_products_check;
alter table public.tenant_settings
  add column allowed_products text[] not null default array['flights']
    check (allowed_products <@ array['flights', 'hotels', 'cars', 'cruises'] and cardinality(allowed_products) >= 1);

-- Existing brands keep what they sell today; the platform's own storefront may sell everything.
update public.tenant_settings s set allowed_products = s.products
  from public.tenants t where t.id = s.tenant_id and t.kind <> 'platform' and cardinality(s.products) > 0;
update public.tenant_settings s set allowed_products = array['flights', 'hotels', 'cars', 'cruises']
  from public.tenants t where t.id = s.tenant_id and t.kind = 'platform';

alter table public.tenant_settings add constraint tenant_settings_products_allowed
  check (products <@ allowed_products);

comment on column public.tenant_settings.allowed_products is
  'Products the platform lets this brand sell (set by platform staff); products must be a subset.';
