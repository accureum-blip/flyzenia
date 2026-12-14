/**
 * Console navigation (blueprint §7). Each item is shown only if the user holds
 * at least one of its permissions in some scope. The API enforces access again.
 */
export interface NavItem {
  label: string;
  href: string;
  anyOf: string[];
  /** "partner": members of a partner account; "brand": white-label brand staff; "internal": platform staff only. */
  audience?: "partner" | "brand" | "internal";
  /** Only for members of these kinds of partner account. */
  partnerTypes?: string[];
}

export interface NavContext {
  /** The user belongs to a partner account (agency, corporate, wholesaler). */
  isPartnerMember: boolean;
  /** agency, corporate or wholesaler; null for platform staff and consumers. */
  partnerType?: string | null;
  /** The user administers or works for a white-label brand. */
  isBrandStaff?: boolean;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

const AGENCY = ["agency", "wholesaler"];
const CORPORATE = ["corporate"];

export const consoleNavigation: NavGroup[] = [
  { label: "Overview", items: [{ label: "Dashboard", href: "/", anyOf: [] }] },
  {
    label: "Agent desk",
    items: [
      { label: "Desk", href: "/desk", anyOf: [], audience: "partner", partnerTypes: AGENCY },
      { label: "Search & book", href: "/desk/search", anyOf: ["search.execute"], audience: "partner", partnerTypes: AGENCY },
      { label: "Quotes", href: "/desk/quotes", anyOf: ["bookings.create", "bookings.read"], audience: "partner", partnerTypes: AGENCY },
      { label: "Bookings", href: "/desk/bookings", anyOf: ["bookings.create", "bookings.read"], audience: "partner", partnerTypes: AGENCY },
      { label: "Customers", href: "/desk/customers", anyOf: ["customers.read"], audience: "partner", partnerTypes: AGENCY },
    ],
  },
  {
    label: "My company",
    items: [
      { label: "Company & onboarding", href: "/company", anyOf: [], audience: "partner" },
      { label: "Branches & teams", href: "/organisation", anyOf: ["organisation.manage"], audience: "partner" },
      { label: "Branding", href: "/company/branding", anyOf: ["organisation.manage"], audience: "partner" },
      { label: "Colleagues", href: "/company/users", anyOf: ["users.read"], audience: "partner" },
      { label: "Wallet & credit", href: "/company/funds", anyOf: ["wallet.read", "credit.read"], audience: "partner" },
      { label: "Invoices & statement", href: "/company/invoices", anyOf: ["invoices.read"], audience: "partner" },
      { label: "Sales reports", href: "/company/reports", anyOf: ["reports.read"], audience: "partner" },
      { label: "Agency markup", href: "/company/markups", anyOf: ["pricing.read"], audience: "partner", partnerTypes: AGENCY },
      { label: "API access", href: "/company/api", anyOf: ["api_clients.manage"], audience: "partner", partnerTypes: AGENCY },
    ],
  },
  {
    label: "My brand",
    items: [
      { label: "Brand & theme", href: "/brand", anyOf: ["whitelabel.manage"], audience: "brand" },
      { label: "Domains", href: "/brand/domains", anyOf: ["whitelabel.manage"], audience: "brand" },
      { label: "Markup & fees", href: "/brand/pricing", anyOf: ["pricing.read"], audience: "brand" },
      { label: "Agent desk", href: "/brand/desk", anyOf: ["bookings.create"], audience: "brand" },
      { label: "Bookings", href: "/bookings", anyOf: ["bookings.read"], audience: "brand" },
      { label: "Customers", href: "/customers", anyOf: ["customers.read"], audience: "brand" },
      { label: "Sales reports", href: "/brand/reports", anyOf: ["reports.read"], audience: "brand" },
      { label: "Users", href: "/brand/users", anyOf: ["users.read"], audience: "brand" },
      { label: "Earnings & payouts", href: "/brand/earnings", anyOf: ["invoices.read"], audience: "brand" },
      { label: "Billing", href: "/brand/billing", anyOf: ["invoices.read"], audience: "brand" },
    ],
  },
  {
    label: "Reseller network",
    items: [
      { label: "Network & terms", href: "/reseller", anyOf: ["resellers.manage"], partnerTypes: AGENCY },
      { label: "Downstream sales", href: "/reseller/bookings", anyOf: ["resellers.manage", "reports.read"], partnerTypes: AGENCY },
      { label: "Reseller statement", href: "/reseller/statement", anyOf: ["resellers.manage", "reports.read"], partnerTypes: AGENCY },
    ],
  },
  {
    label: "Booking Operations",
    items: [
      { label: "All bookings", href: "/bookings", anyOf: ["bookings.read"], audience: "internal" },
      { label: "Schedule changes", href: "/bookings/schedule-changes", anyOf: ["bookings.read"], audience: "internal" },
      { label: "Customers", href: "/customers", anyOf: ["customers.read"], audience: "internal" },
    ],
  },
  {
    label: "B2B Management",
    items: [
      { label: "Partner accounts", href: "/partners", anyOf: ["partners.read"], audience: "internal" },
    ],
  },
  {
    label: "Commercials & Finance",
    items: [
      { label: "Pricing profiles", href: "/pricing", anyOf: ["pricing.read"], audience: "internal" },
      { label: "Promo codes & offers", href: "/promotions", anyOf: ["pricing.read"], audience: "internal" },
      { label: "Ledger reconciliation", href: "/finance/reconciliation", anyOf: ["finance.reconcile"], audience: "internal" },
      { label: "Invoices & ageing", href: "/finance/invoices", anyOf: ["invoices.read"], audience: "internal" },
      { label: "Refunds & chargebacks", href: "/finance/payments", anyOf: ["payments.read"], audience: "internal" },
      { label: "Bank transfers", href: "/finance/bank-transfers", anyOf: ["wallet.manage"], audience: "internal" },
      { label: "Brand subscription bills", href: "/finance/subscriptions", anyOf: ["invoices.read"], audience: "internal" },
      { label: "Agency payouts", href: "/finance/agency-payouts", anyOf: ["invoices.read"], audience: "internal" },
      { label: "API usage bills", href: "/finance/api-bills", anyOf: ["invoices.read"], audience: "internal" },
    ],
  },
  {
    label: "Corporate",
    items: [
      { label: "Travel home", href: "/corporate", anyOf: [], partnerTypes: CORPORATE },
      { label: "Book a trip", href: "/corporate/book", anyOf: ["search.execute"], partnerTypes: CORPORATE },
      { label: "Approvals", href: "/corporate/approvals", anyOf: ["corporate.approve"], partnerTypes: CORPORATE },
      { label: "Employees", href: "/corporate/employees", anyOf: ["corporate.policies_manage", "corporate.approve", "bookings.create"], partnerTypes: CORPORATE },
      { label: "Policies & set-up", href: "/corporate/setup", anyOf: ["corporate.policies_manage"], partnerTypes: CORPORATE },
      { label: "Spend by cost centre", href: "/corporate/spend", anyOf: ["corporate.policies_manage", "reports.read", "invoices.read"], partnerTypes: CORPORATE },
    ],
  },
  {
    label: "Platform",
    items: [
      { label: "White-label brands", href: "/tenants", anyOf: ["tenants.read"], audience: "internal" },
      { label: "Subscription plans", href: "/tenants/plans", anyOf: ["tenants.read"], audience: "internal" },
      { label: "Domain requests", href: "/tenants/domains", anyOf: ["tenants.read"], audience: "internal" },
      { label: "Website themes", href: "/tenants/themes", anyOf: ["tenants.read"], audience: "internal" },
      { label: "API clients", href: "/api-clients", anyOf: ["api_clients.manage"], audience: "internal" },
      { label: "API plans", href: "/api-clients/plans", anyOf: ["api_clients.manage"], audience: "internal" },
      { label: "Flight providers", href: "/providers", anyOf: ["providers.read"] },
      { label: "Provider performance", href: "/providers/performance", anyOf: ["providers.read"], audience: "internal" },
      { label: "Marketing", href: "/marketing", anyOf: ["marketing.manage"], audience: "internal" },
      { label: "Marketing report", href: "/marketing/report", anyOf: ["marketing.manage", "reports.read"], audience: "internal" },
      { label: "Support", href: "/support", anyOf: ["support.read"] },
      { label: "Reports", href: "/reports", anyOf: ["reports.read"], audience: "internal" },
    ],
  },
  {
    label: "System",
    items: [
      { label: "Users & roles", href: "/users", anyOf: ["users.read"], audience: "internal" },
      { label: "Platform settings", href: "/settings", anyOf: ["platform.settings_manage"], audience: "internal" },
      { label: "Audit log", href: "/audit", anyOf: ["audit.read"] },
      { label: "Account & security", href: "/account/security", anyOf: [] },
    ],
  },
];

export function visibleNavigation(permissions: Iterable<string>, context: NavContext): NavGroup[] {
  const held = new Set(permissions);
  const brand = context.isBrandStaff ?? false;
  const audienceOk = (a: NavItem["audience"]) =>
    a === undefined ? true
      : a === "partner" ? context.isPartnerMember
      : a === "brand" ? brand
      : !context.isPartnerMember && !brand;
  const forAudience = (i: NavItem) =>
    audienceOk(i.audience) &&
    (i.partnerTypes === undefined || i.partnerTypes.includes(context.partnerType ?? ""));
  return consoleNavigation
    .map((g) => ({
      ...g,
      items: g.items.filter((i) => forAudience(i) && (i.anyOf.length === 0 || i.anyOf.some((p) => held.has(p)))),
    }))
    .filter((g) => g.items.length > 0);
}
