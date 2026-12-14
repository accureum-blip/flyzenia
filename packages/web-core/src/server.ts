import "server-only";
import { createApiClient } from "@flyzenia/api-client";
import { createServerClient } from "@supabase/ssr";
import { io } from "next/cache";
import { cookies, headers } from "next/headers";
import { env } from "./env";

export type { Schemas } from "@flyzenia/api-client";

/** Cookie holding the storefront shopper's chosen currency. */
export const CURRENCY_COOKIE = "fz_currency";

/** Cookie holding the signed attribution token of the shopper's last marketing click (set by /r/<token>). */
export const ATTRIBUTION_COOKIE = "fz_attr";

/** Supabase client bound to the request cookies (Server Components, Server Functions, Route Handlers). */
export async function createSupabaseServerClient() {
  const cookieStore = await cookies();
  await io(); // supabase-js reads the clock to check session expiry: keep that out of prerendering
  return createServerClient(env.supabaseUrl, env.supabasePublishableKey, {
    cookieOptions: env.authCookie,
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
  /** Use this access token instead of the session cookie's (e.g. straight after signing in). */
  accessToken?: string;
}

/** Typed Flyzenia API client that forwards the user's token and a correlation id. */
export async function serverApi(options: ServerApiOptions = {}) {
  const token = options.accessToken ?? (await getAccessToken());
  const correlationId = (await headers()).get("x-correlation-id") ?? crypto.randomUUID();
  const host = options.storefront ? await requestHost() : null;
  const shopperIp = options.storefront ? await requestClientIp() : null;
  const storefrontSecret = env.storefrontSecret;
  // Storefront shoppers choose a selling currency (cookie set by the currency switcher); the API checks it.
  const jar = options.storefront ? await cookies() : null;
  const currency = jar?.get(CURRENCY_COOKIE)?.value ?? null;
  // The API credits a new booking to this click when it belongs to the same brand and is inside its window.
  const attribution = jar?.get(ATTRIBUTION_COOKIE)?.value ?? null;
  return createApiClient({
    baseUrl: env.apiUrl,
    getAccessToken: async () => token,
    fetch: (input, init) => {
      const request = new Request(input, init);
      request.headers.set("x-correlation-id", correlationId);
      if (host) request.headers.set("x-storefront-host", host);
      // Rate limits (find my booking, contact form) count per shopper, not per storefront server.
      if (shopperIp && storefrontSecret) {
        request.headers.set("x-shopper-ip", shopperIp);
        request.headers.set("x-storefront-secret", storefrontSecret);
      }
      if (currency && /^[A-Z]{3}$/.test(currency)) request.headers.set("x-currency", currency);
      if (attribution && /^[A-Za-z0-9_.-]{10,2000}$/.test(attribution)) request.headers.set("x-attribution", attribution);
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

/** The shopper's address: the last X-Forwarded-For entry, which the proxy in front of this server (the edge, or
 *  Next itself locally) appends; earlier entries come from the client and are not trusted. */
export async function requestClientIp(): Promise<string | null> {
  const h = await headers();
  const forwarded = h.get("x-forwarded-for")?.split(",").map((s) => s.trim()).filter(Boolean).at(-1);
  const ip = forwarded ?? h.get("x-real-ip")?.trim();
  return ip && /^[0-9a-fA-F:.]{2,45}$/.test(ip) ? ip : null;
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
