/**
 * Console navigation (blueprint §7). Each item is shown only if the user holds
 * at least one of its permissions in some scope. The API enforces access again.
 */
export interface NavItem {
  label: string;
  href: string;
  anyOf: string[];
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const consoleNavigation: NavGroup[] = [
  { label: "Overview", items: [{ label: "Dashboard", href: "/", anyOf: [] }] },
  {
    label: "Booking Operations",
    items: [
      { label: "All bookings", href: "/bookings", anyOf: ["bookings.read"] },
      { label: "Customers", href: "/customers", anyOf: ["customers.read"] },
    ],
  },
  {
    label: "B2B Management",
    items: [
      { label: "Partner accounts", href: "/partners", anyOf: ["partners.read"] },
      { label: "Organisation", href: "/organisation", anyOf: ["organisation.manage"] },
      { label: "Resellers", href: "/resellers", anyOf: ["resellers.manage"] },
    ],
  },
  {
    label: "Commercials & Finance",
    items: [
      { label: "Pricing & markups", href: "/pricing", anyOf: ["pricing.read"] },
      { label: "Wallets & credit", href: "/finance/wallets", anyOf: ["wallet.read", "credit.read"] },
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
      { label: "Users & roles", href: "/users", anyOf: ["users.read"] },
      { label: "Audit log", href: "/audit", anyOf: ["audit.read"] },
    ],
  },
];

export function visibleNavigation(permissions: Iterable<string>): NavGroup[] {
  const held = new Set(permissions);
  return consoleNavigation
    .map((g) => ({ ...g, items: g.items.filter((i) => i.anyOf.length === 0 || i.anyOf.some((p) => held.has(p))) }))
    .filter((g) => g.items.length > 0);
}
