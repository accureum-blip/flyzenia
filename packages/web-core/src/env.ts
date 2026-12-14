function required(name: string, value: string | undefined): string {
  if (!value) throw new Error(`Missing environment variable ${name}`);
  return value;
}

export const env = {
  get supabaseUrl() {
    return required("NEXT_PUBLIC_SUPABASE_URL", process.env.NEXT_PUBLIC_SUPABASE_URL);
  },
  get supabasePublishableKey() {
    return required("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY);
  },
  /** Session cookie name and path when an app must not share the default Supabase cookie (the CRM under /crm). */
  get authCookie(): { name: string; path: string } | undefined {
    const name = process.env.FZ_AUTH_COOKIE;
    return name ? { name, path: process.env.FZ_AUTH_COOKIE_PATH ?? "/" } : undefined;
  },
  /** Shared with the API: proves storefront calls may forward the shopper's address. Development default only
   *  outside production builds. */
  get storefrontSecret(): string | undefined {
    return process.env.STOREFRONT_SECRET
      ?? (process.env.NODE_ENV === "production" ? undefined : "dev-only-storefront-secret-change-me");
  },
  /** Server-side base URL of the Flyzenia API. */
  get apiUrl() {
    return process.env.API_URL ?? "http://127.0.0.1:8000";
  },
};
