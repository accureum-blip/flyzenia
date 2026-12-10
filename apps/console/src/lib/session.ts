import "server-only";
import { serverApi, type Schemas } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";

export type Me = Schemas["Me"];

/** The signed-in console user, or a redirect to /login. */
export async function requireMe(): Promise<Me> {
  const api = await serverApi();
  const { data } = await api.GET("/v1/me");
  if (!data) redirect("/login");
  return data;
}

export function permissionCodes(me: Me): string[] {
  return [...new Set(me.permissions.map((p) => p.permission_code))];
}
