/**
 * Console navigation (blueprint §7). Each item is shown only if the user holds
 * at least one of its permissions in some scope. The API enforces access again.
 */
export interface NavItem {
  label: string;
  href: string;
  anyOf: string[];
  /** "partner": only for members of a partner account; "internal": never for them. */
  audience?: "partner" | "internal";
}

export interface NavContext {
  /** The user belongs to a partner account (agency, corporate, wholesaler). */
  isPartnerMember: boolean;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const consoleNavigation: NavGroup[] = [
  { label: "Overview", items: [{ label: "Dashboard", href: "/", anyOf: [] }] },
  {
    label: "Agent desk",
    items: [
      { label: "Desk", href: "/desk", anyOf: [], audience: "partner" },
      { label: "Search & book", href: "/desk/search", anyOf: ["search.execute"], audience: "partner" },
      { label: "Quotes", href: "/desk/quotes", anyOf: ["bookings.create", "bookings.read"], audience: "partner" },
      { label: "Bookings", href: "/desk/bookings", anyOf: ["bookings.create", "bookings.read"], audience: "partner" },
      { label: "Customers", href: "/desk/customers", anyOf: ["customers.read"], audience: "partner" },
    ],
  },
  {
    label: "My company",
    items: [
      { label: "Company & onboarding", href: "/company", anyOf: [], audience: "partner" },
      { label: "Branches & teams", href: "/organisation", anyOf: ["organisation.manage"], audience: "partner" },
      { label: "Colleagues", href: "/company/users", anyOf: ["users.read"], audience: "partner" },
      { label: "Wallet & credit", href: "/company/funds", anyOf: ["wallet.read", "credit.read"], audience: "partner" },
      { label: "Agency markup", href: "/company/markups", anyOf: ["pricing.read"], audience: "partner" },
    ],
  },
  {
    label: "Booking Operations",
    items: [
      { label: "All bookings", href: "/bookings", anyOf: ["bookings.read"], audience: "internal" },
      { label: "Customers", href: "/customers", anyOf: ["customers.read"], audience: "internal" },
    ],
  },
  {
    label: "B2B Management",
    items: [
      { label: "Partner accounts", href: "/partners", anyOf: ["partners.read"], audience: "internal" },
      { label: "Resellers", href: "/resellers", anyOf: ["resellers.manage"] },
    ],
  },
  {
    label: "Commercials & Finance",
    items: [
      { label: "Pricing profiles", href: "/pricing", anyOf: ["pricing.read"], audience: "internal" },
      { label: "Ledger reconciliation", href: "/finance/reconciliation", anyOf: ["finance.reconcile"], audience: "internal" },
      { label: "Invoices & statements", href: "/finance/invoices", anyOf: ["invoices.read"] },
    ],
  },
  {
    label: "Corporate",
    items: [
      { label: "Policies & approvals", href: "/corporate", anyOf: ["corporate.policies_manage", "corporate.approve"] },
    ],
  },
  {
    label: "Platform",
    items: [
      { label: "White-label brands", href: "/tenants", anyOf: ["tenants.read", "whitelabel.manage"] },
      { label: "API clients", href: "/api-clients", anyOf: ["api_clients.manage"] },
      { label: "Flight providers", href: "/providers", anyOf: ["providers.read"] },
      { label: "Marketing", href: "/marketing", anyOf: ["marketing.manage"] },
      { label: "Support", href: "/support", anyOf: ["support.read"] },
      { label: "Reports", href: "/reports", anyOf: ["reports.read"] },
    ],
  },
  {
    label: "System",
    items: [
      { label: "Users & roles", href: "/users", anyOf: ["users.read"], audience: "internal" },
      { label: "Audit log", href: "/audit", anyOf: ["audit.read"] },
      { label: "Account security", href: "/account/security", anyOf: [] },
    ],
  },
];

export function visibleNavigation(permissions: Iterable<string>, context: NavContext): NavGroup[] {
  const held = new Set(permissions);
  const forAudience = (i: NavItem) =>
    i.audience === undefined || (i.audience === "partner") === context.isPartnerMember;
  return consoleNavigation
    .map((g) => ({
      ...g,
      items: g.items.filter((i) => forAudience(i) && (i.anyOf.length === 0 || i.anyOf.some((p) => held.has(p)))),
    }))
    .filter((g) => g.items.length > 0);
}
