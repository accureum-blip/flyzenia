import "server-only";
import { createApiClient } from "@flyzenia/api-client";
import { createServerClient } from "@supabase/ssr";
import { io } from "next/cache";
import { cookies, headers } from "next/headers";
import { env } from "./env";

export type { Schemas } from "@flyzenia/api-client";

/** Cookie holding the storefront shopper's chosen currency. */
export const CURRENCY_COOKIE = "fz_currency";

/** Supabase client bound to the request cookies (Server Components, Server Functions, Route Handlers). */
export async function createSupabaseServerClient() {
  const cookieStore = await cookies();
  await io(); // supabase-js reads the clock to check session expiry: keep that out of prerendering
  return createServerClient(env.supabaseUrl, env.supabasePublishableKey, {
    cookies: {
      getAll: () => cookieStore.getAll(),
      setAll(cookiesToSet) {
        try {
          cookiesToSet.forEach(({ name, value, options }) => cookieStore.set(name, value, options));
        } catch {
          // Called from a Server Component: cookies are read-only there. proxy.ts refreshes them.
        }
      },
    },
  });
}

/** Access token of the signed-in user, verified locally against the project's JWKS. */
export async function getAccessToken(): Promise<string | null> {
  const supabase = await createSupabaseServerClient();
  const { data: claims } = await supabase.auth.getClaims();
  if (!claims) return null;
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

export interface ServerApiOptions {
  /** Storefront apps send their host so anonymous calls are priced for the right brand. */
  storefront?: boolean;
}

/** Typed Flyzenia API client that forwards the user's token and a correlation id. */
export async function serverApi(options: ServerApiOptions = {}) {
  const token = await getAccessToken();
  const correlationId = (await headers()).get("x-correlation-id") ?? crypto.randomUUID();
  const host = options.storefront ? await requestHost() : null;
  // Storefront shoppers choose a selling currency (cookie set by the currency switcher); the API checks it.
  const currency = options.storefront ? (await cookies()).get(CURRENCY_COOKIE)?.value ?? null : null;
  return createApiClient({
    baseUrl: env.apiUrl,
    getAccessToken: async () => token,
    fetch: (input, init) => {
      const request = new Request(input, init);
      request.headers.set("x-correlation-id", correlationId);
      if (host) request.headers.set("x-storefront-host", host);
      if (currency && /^[A-Z]{3}$/.test(currency)) request.headers.set("x-currency", currency);
      return fetch(request, { cache: "no-store" });
    },
  });
}

/**
 * Raw GET against the API as the signed-in user, for file downloads (CSV exports) that the typed client would parse.
 * `path` must start with /v1/; the caller decides which paths it exposes.
 */
export async function apiDownload(path: string, query: URLSearchParams): Promise<Response> {
  if (!path.startsWith("/v1/") || path.includes("..")) throw new Error("apiDownload: invalid path");
  const token = await getAccessToken();
  const correlationId = (await headers()).get("x-correlation-id") ?? crypto.randomUUID();
  const url = new URL(path, env.apiUrl);
  url.search = query.toString();
  return fetch(url, {
    cache: "no-store",
    headers: { "x-correlation-id": correlationId, ...(token ? { Authorization: `Bearer ${token}` } : {}) },
  });
}

/** Host name of the current request (white-label storefronts resolve their tenant from it). */
export async function requestHost(): Promise<string> {
  const h = await headers();
  return (h.get("x-forwarded-host") ?? h.get("host") ?? "localhost").split(",")[0].trim();
}

/** A new idempotency key for one user action; render it into the form so a resubmit reuses it. */
export function newActionKey(): string {
  return crypto.randomUUID();
}

/** Problem+json body returned by the API on errors. */
export interface ApiProblem {
  code?: string;
  title?: string;
  detail?: string | null;
  status?: number;
  [key: string]: unknown;
}
