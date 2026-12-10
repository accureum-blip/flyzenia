import "server-only";
import { createApiClient, type Schemas } from "@flyzenia/api-client";
import { requestHost } from "@flyzenia/web-core/server";

export type Tenant = Schemas["PublicTenant"];

/** Resolves the storefront brand from the request host (white-label support, §4.5). */
export async function currentTenant(): Promise<Tenant | null> {
  const host = await requestHost();
  const api = createApiClient({ baseUrl: process.env.API_URL ?? "http://127.0.0.1:8000" });
  const { data } = await api.GET("/v1/tenants/resolve", { params: { query: { host } } });
  return data ?? null;
}
