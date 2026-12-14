# Roles and permissions

This matrix lists the system roles (blueprint §6). It was generated from the database seed in migrations 002 and
008, with the changes from 009, 010 and the white-label (Phase 8) and API distribution (Phase 9) migrations, and the database is the source of truth: `app.has_permission()` decides every check at request time, and
the API and RLS policies both call it.

## How a permission applies

- A role is assigned at a **scope**: `platform`, `tenant` (a white-label brand), `partner`, `branch` or `team`.
- **Platform** roles apply everywhere. **Tenant** roles apply inside that brand.
- **Partner-side** roles (partner, branch and team scope) count only while the partner is `active` and the user's
  membership is `active`. Suspending a partner or deactivating a user removes access immediately, because tokens
  carry no permissions.
- Hierarchy: a partner-scope role also covers that partner's branches and teams. A branch-scope role also covers
  that branch's teams.
- Roles must fit the partner type:
  - agency: owner, admin, branch/team manager, travel agent, finance user.
  - corporate: owner, admin, corporate travel manager/approver/traveller, finance user.
  - wholesaler: owner, admin, reseller admin/agent, branch/team manager, finance user.
- **Escalation guard:** a user can grant a role only if they hold every permission in it at that scope. Platform
  staff who hold `roles.assign` platform-wide (super admin, B2B manager) may assign partner-side roles.
- **Booking and quote visibility** (migration 009, `app.can_read_booking` / `app.can_read_quote`):
  - Everyone sees bookings and quotes **they created**.
  - `bookings.read` widens that to the scope of the role: a team manager sees the team's, a branch manager the
    branch's (and its teams'), a partner owner/admin all of the partner's.
  - `travel_agent` and `reseller_agent` do **not** hold `bookings.read`, so an agent sees only their own work.
  - Each partner booking records partner, branch, team, agent and customer (`bookings.partner_id`, `branch_id`,
    `team_id`, `created_by_user_id`, `customer_id`); branch and team come from the agent's home assignment.
  - Customers are shared across the whole partner: any agent can book for any of the partner's customers.
  - Servicing: the creator may pay for their own booking. Cancelling needs `bookings.cancel` at a scope that
    covers the booking.
- **Two-factor:** when a partner turns on `require_mfa`, every agent desk call (search, customers, quotes,
  bookings) needs an `aal2` session. `/v1/me` stays open so the console can explain and link to enrolment.
- **Money** (migration 010):
  - Partner side: `wallet.read` / `credit.read` show the wallet, credit account, their movements and the earnings
    statement (**Wallet & credit**). `wallet.topup` adds funds by card. `pricing.read` / `pricing.manage` at partner
    scope show and change the agency's own markup.
  - Paying a booking from the wallet or credit needs only the right to pay for that booking (its creator, or
    `bookings.create` covering it) and the method enabled in the partner settings. Agents therefore book on
    account without seeing balances.
  - Staff: `wallet.manage` makes adjustments and pays out earnings; `credit.manage` sets limits, freezes credit and
    records settlements; `finance.reconcile` runs and reads ledger reconciliation. Every change is audited.
  - Pricing profiles are platform data: `pricing.read` / `pricing.manage` at platform scope.
  - Promo codes and offers for the Flyzenia website are platform data too: `pricing.read` lists them and their
    uses, `pricing.manage` creates, pauses, features and ends them (platform scope; partner owners and brand
    admins, who hold `pricing.*` in their own scope, cannot).
- **Corporate travel** (migration 011, Phase 5; corporate partners only, otherwise 403 `not_corporate`):
  - `corporate.book_self`: search and book trips for yourself. You need an active employee record linked to your
    user. A traveller sees their own employee record and trips, and nothing else in the company's set-up.
  - `bookings.create` (travel manager): book for any active employee of the company.
  - `corporate.approve`: decide any pending request in the company and see every request. Without it, only the
    person a rule names (line manager, department approver or a named user) decides. Nobody approves a trip they
    travel on or booked. When a rule would pick that person, the request is left to any approver.
  - `corporate.policies_manage`: cost centres, travel policies, departments, approval rules and employees.
  - Spend by cost centre: `corporate.policies_manage`, `reports.read` or `invoices.read`.
  - Booking visibility (`app.can_read_booking`) also covers the travelling employee, the designated approver and
    holders of `corporate.approve` in the company.
- **Reseller networks** (migration 012, Phase 6; agencies and wholesalers):
  - `resellers.manage`: change terms and account references for partners directly below yours, and allow or
    withdraw their own branding. Your partner must have hierarchy enabled by staff to refer new partners.
  - `organisation.manage`: also sets the partner's own brand (My company → Branding), when the partner may use one.
  - `resellers.manage` or `reports.read`:
    - the network page, and downstream sales of every partner below yours, at any depth;
    - the reseller statement.
  - Restricted view: an upstream partner never gets the downstream booking itself (`app.can_read_booking` is
    unchanged). The API returns only reference, status, route, dates, passenger count, the seller's reference, the
    seller's net and your own markup.
  - Terms: both sides of a contract can read it (RLS). Only the parent changes it. A partner two levels up sees
    that the partner exists, but not its terms.
  - A suspended or inactive upstream partner blocks sales by every partner below it (`upstream_inactive`).
- **Finance & reporting** (migrations 013/014, Phase 7):
  - Staff, at platform scope:
    - `invoices.read`: every invoice, ageing and partner statements;
    - `invoices.manage`: run billing;
    - `payments.read`: refunds and chargebacks;
    - `refunds.issue`: record and close chargebacks;
    - `reports.read`: sales and supplier reports.
  - Partners:
    - `invoices.read` held anywhere in the partner: the company's invoices, lines and statement. Invoice RLS
      allows platform scope or the partner's own scope.
    - `reports.read`: partner sales. The whole company if held at partner scope; otherwise only the branches or
      teams where it is held.
  - The `reporting` schema (`reporting.booking_facts`) is not granted to signed-in users. The API reads it as the
    owner after checking permissions.
  - CSV exports go through the same endpoints and checks. The console's `/export` route only proxies an
    allow-list of list endpoints.
- **Marketing** (Phase 10):
  - `marketing.manage` (platform; `marketing_admin`, `super_admin`): channels, master and scoped switches, feed
    tokens, campaigns, campaign links, the report and attribution events.
  - Platform `reports.read` (e.g. finance, operations, reporting staff): the marketing report and events only.
    Brand staff hold `reports.read` at tenant scope, which does not count; brands have no marketing access yet.
  - Channel rows (feed token hashes) are not readable by signed-in users at all; the API reads them as the owner.
  - The feed (`X-Feed-Token`) and click recording are not user sessions: a feed token only returns priced offers,
    and clicks are anonymous.
  - Provider performance: `providers.read` to view scores and the routing mode, `providers.manage` to change the
    mode or recompute.
 while a partner is `under_review`, its active owner/admin may edit the company profile
  and upload documents, even though their roles are not in force yet.

## Internal and white-label roles

| Permission | `super_admin`<br>(platform) | `operations_admin`<br>(platform) | `b2b_manager`<br>(platform) | `finance_admin`<br>(platform) | `supplier_manager`<br>(platform) | `marketing_admin`<br>(platform) | `support_agent`<br>(platform) | `reporting_analyst`<br>(platform) | `compliance_audit`<br>(platform) | `tenant_admin`<br>(tenant) | `tenant_staff`<br>(tenant) |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| `api_clients.manage` | ● |  | ● |  |  |  |  |  |  |  |  |
| `audit.read` | ● |  |  |  |  |  |  |  | ● | ● |  |
| `organisation.manage` | ● |  | ● |  |  |  |  |  |  |  |  |
| `partners.approve` | ● |  | ● |  |  |  |  |  |  |  |  |
| `partners.manage` | ● |  | ● |  |  |  |  |  |  |  |  |
| `partners.read` | ● |  | ● | ● |  |  |  |  | ● |  |  |
| `resellers.manage` | ● |  | ● |  |  |  |  |  |  |  |  |
| `bookings.amend` | ● | ● |  |  |  |  |  |  |  |  |  |
| `bookings.cancel` | ● | ● |  |  |  |  |  |  |  |  |  |
| `bookings.create` | ● |  |  |  |  |  |  |  |  |  |  |
| `bookings.read` | ● | ● |  | ● |  |  | ● |  | ● | ● | ● |
| `bookings.ticket` | ● | ● |  |  |  |  |  |  |  |  |  |
| `search.execute` | ● | ● |  |  |  |  |  |  |  |  |  |
| `pricing.manage` | ● |  | ● |  |  |  |  |  |  | ● |  |
| `pricing.read` | ● |  | ● |  |  |  |  |  |  | ● |  |
| `corporate.approve` | ● |  |  |  |  |  |  |  |  |  |  |
| `corporate.book_self` | ● |  |  |  |  |  |  |  |  |  |  |
| `corporate.policies_manage` | ● |  |  |  |  |  |  |  |  |  |  |
| `customers.manage` | ● |  |  |  |  |  |  |  |  |  |  |
| `customers.read` | ● | ● |  |  |  |  | ● |  |  | ● | ● |
| `credit.manage` | ● |  |  | ● |  |  |  |  |  |  |  |
| `credit.read` | ● |  | ● | ● |  |  |  |  |  |  |  |
| `finance.reconcile` | ● |  |  | ● |  |  |  |  |  |  |  |
| `invoices.manage` | ● |  |  | ● |  |  |  |  |  |  |  |
| `invoices.read` | ● |  |  | ● |  |  |  |  |  | ● |  |
| `payments.read` | ● | ● |  | ● |  |  |  |  |  |  |  |
| `refunds.issue` | ● |  |  | ● |  |  |  |  |  |  |  |
| `wallet.manage` | ● |  |  | ● |  |  |  |  |  |  |  |
| `wallet.read` | ● |  | ● | ● |  |  |  |  |  |  |  |
| `wallet.topup` | ● |  |  |  |  |  |  |  |  |  |  |
| `marketing.manage` | ● |  |  |  |  | ● |  |  |  |  |  |
| `reports.read` | ● | ● | ● | ● | ● | ● |  | ● | ● | ● | ● |
| `providers.manage` | ● |  |  |  | ● |  |  |  |  |  |  |
| `providers.read` | ● | ● |  |  | ● |  |  |  |  |  |  |
| `support.manage` | ● | ● |  |  |  |  | ● |  |  |  |  |
| `support.read` | ● | ● |  |  |  |  | ● |  |  |  |  |
| `platform.settings_manage` | ● |  |  |  |  |  |  |  |  |  |  |
| `tenants.manage` | ● |  | ● |  |  |  |  |  |  |  |  |
| `tenants.read` | ● | ● | ● | ● |  |  |  |  |  |  |  |
| `whitelabel.manage` | ● |  |  |  |  |  |  |  |  | ● |  |
| `roles.assign` | ● |  | ● |  |  |  |  |  |  | ● |  |
| `users.manage` | ● |  | ● |  |  |  |  |  |  | ● |  |
| `users.read` | ● |  | ● |  |  |  |  |  | ● | ● |  |

**White-label brands (Phase 8).**
- `tenant_admin` and `tenant_staff` are granted at **tenant** scope, so they apply only inside their own brand.
  Row-level security limits bookings, customers, reports and bills to that brand's rows.
- `tenant_admin` runs the brand: theme, settings, domains, markup and fees (`pricing.manage`), users, and
  subscription bills (`invoices.read`). Brand admins can invite only `tenant_admin` or `tenant_staff`, and never a
  role above their own.
- `tenant_staff` can read bookings, customers and reports.
- Platform staff manage brands with `tenants.manage` (`b2b_manager`), which includes approving or rejecting agencies'
  domain requests (`tenants.read` sees the queue). `tenants.read` lets operations and finance
  see the brand list. Subscription bills use the platform's `invoices.read` and `invoices.manage`.
- Console audiences: **internal** pages are for platform staff only. The **brand** audience (the *My brand* group)
  appears for brand users, and for staff who open a brand with `?tenant=<id>`.

**API clients (Phase 9).**
- API keys are not users. They hold none of these permissions and cannot sign in to the console.
- A key carries **scopes**: `search`, `bookings.read`, `bookings.write`, `bookings.cancel`. It acts only for its
  own client's bookings, and only while the client and its partner are active.
- `api_clients.manage` at **platform** scope (`super_admin`, `b2b_manager`) registers clients, sets plans and
  suspends clients.
- At **partner** scope (`partner_owner`, `partner_admin`), it lets the partner manage its own clients: keys,
  allowed addresses and webhooks, plus usage and bills.
- API usage bills use the platform's `invoices.read` and `invoices.manage`.

## Partner and corporate roles

| Permission | `partner_owner`<br>(partner) | `partner_admin`<br>(partner) | `branch_manager`<br>(branch) | `team_manager`<br>(team) | `travel_agent`<br>(partner) | `corporate_travel_manager`<br>(partner) | `corporate_approver`<br>(partner) | `corporate_traveller`<br>(partner) | `reseller_admin`<br>(partner) | `reseller_agent`<br>(partner) | `partner_finance_user`<br>(partner) |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| `organisation.manage` | ● | ● |  |  |  |  |  |  |  |  |  |
| `resellers.manage` | ● |  |  |  |  |  |  |  | ● |  |  |
| `bookings.amend` | ● | ● | ● | ● |  |  |  |  |  |  |  |
| `bookings.cancel` | ● | ● | ● |  |  | ● |  |  | ● |  |  |
| `bookings.create` | ● | ● | ● | ● | ● | ● |  |  | ● | ● |  |
| `bookings.read` | ● | ● | ● | ● |  | ● | ● |  | ● |  |  |
| `search.execute` | ● | ● | ● | ● | ● | ● |  | ● | ● | ● |  |
| `pricing.manage` | ● |  |  |  |  |  |  |  | ● |  |  |
| `pricing.read` | ● | ● |  |  |  |  |  |  | ● |  | ● |
| `corporate.approve` | ● |  |  |  |  | ● | ● |  |  |  |  |
| `corporate.book_self` |  |  |  |  |  |  |  | ● |  |  |  |
| `corporate.policies_manage` | ● |  |  |  |  | ● |  |  |  |  |  |
| `customers.manage` | ● | ● | ● | ● | ● |  |  |  | ● | ● |  |
| `customers.read` | ● | ● | ● | ● | ● |  |  |  | ● | ● |  |
| `credit.read` | ● |  |  |  |  |  |  |  | ● |  | ● |
| `invoices.read` | ● |  |  |  |  | ● |  |  | ● |  | ● |
| `payments.read` |  |  |  |  |  |  |  |  |  |  | ● |
| `wallet.read` | ● |  |  |  |  |  |  |  | ● |  | ● |
| `wallet.topup` | ● |  |  |  |  |  |  |  | ● |  | ● |
| `reports.read` | ● | ● | ● | ● |  | ● |  |  | ● |  |  |
| `support.manage` | ● | ● |  |  |  |  |  |  |  |  |  |
| `support.read` | ● | ● |  |  |  |  |  |  |  |  |  |
| `roles.assign` | ● | ● |  |  |  |  |  |  | ● |  |  |
| `users.manage` | ● | ● |  |  |  | ● |  |  | ● |  |  |
| `users.read` | ● | ● | ● | ● |  | ● |  |  | ● |  |  |
| `api_clients.manage` | ● | ● |  |  |  |  |  |  |  |  |  |
