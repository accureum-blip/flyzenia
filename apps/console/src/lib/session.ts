import "server-only";
import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import { crmSite, refusal } from "./site";

export type Me = Schemas["Me"];

/** The signed-in console user, or a redirect to /login. A user from another brand (or a customer) is signed out. */
export async function requireMe(): Promise<Me> {
  const api = await serverApi();
  const [{ data }, site] = await Promise.all([api.GET("/v1/me"), crmSite()]);
  if (!data) redirect("/login");
  if (refusal(data, site)) redirect("/auth/leave");
  return data;
}

export function permissionCodes(me: Me): string[] {
  return [...new Set(me.permissions.map((p) => p.permission_code))];
}
