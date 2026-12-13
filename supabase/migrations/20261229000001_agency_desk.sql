-- =============================================================================
-- Agency CRM part C (docs/AGENCY_CRM.md): the agent desk for white-label agency staff.
--
-- Agency staff search with their storefront's prices, keep a customer list, book for a customer and send the
-- customer a link to pay by card on the agency's site. Administrators may also change or cancel any of the
-- agency's bookings (bookings.amend at the brand's tenant scope).
-- =============================================================================

insert into public.role_permissions (role_id, permission_code)
select r.id, x.perm
from (values
    ('tenant_admin', 'search.execute'), ('tenant_admin', 'bookings.create'), ('tenant_admin', 'customers.manage'),
    ('tenant_admin', 'bookings.amend'),
    ('tenant_staff', 'search.execute'), ('tenant_staff', 'bookings.create'), ('tenant_staff', 'customers.manage')
  ) as x(role_code, perm)
join public.roles r on r.code = x.role_code and r.tenant_id is null
on conflict do nothing;
