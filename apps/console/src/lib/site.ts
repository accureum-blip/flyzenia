import "server-only";
import { requestHost, serverApi, type Schemas } from "@flyzenia/web-core/server";
import { cache } from "react";

export type CrmSite = Schemas["CrmSite"];
type Me = Schemas["Me"];

/** The brand whose CRM this address is: the platform on the main website, an agency on its own website. */
export const crmSite = cache(async (): Promise<CrmSite | null> => {
  const api = await serverApi();
  const { data } = await api.GET("/v1/tenants/resolve-crm", { params: { query: { host: await requestHost() } } });
  return data ?? null;
});

/** Why this user may not use the CRM at this address (null when they may): only the brand's own team signs in. */
export function refusal(me: Me, site: CrmSite | null): string | null {
  if (me.is_guest || me.actor_type === "customer") {
    return "This sign-in is for staff. Customers sign in on the website.";
  }
  if (!site) return "There is no CRM at this address.";
  if (me.tenant_id !== site.id) {
    return `This sign-in is only for the ${site.display_name} team. Use your own company's CRM address.`;
  }
  return null;
}
