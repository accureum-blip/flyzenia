import type { NextConfig } from "next";

/** The CRM is served under /crm on every website's own address (flyzenia.com/crm, <agency>.flyzenia.com/crm):
 * the storefront forwards /crm here. */
const CRM_BASE_PATH = "/crm";

const nextConfig: NextConfig = {
  basePath: CRM_BASE_PATH,
  // Its own session cookie, scoped to /crm, so a shopper signed in on the website and a CRM user on the same
  // address never share (or overwrite) a session.
  env: { FZ_AUTH_COOKIE: "fz-crm-auth", FZ_AUTH_COOKIE_PATH: CRM_BASE_PATH },
  async redirects() {
    return [{ source: "/", destination: CRM_BASE_PATH, basePath: false, permanent: false }];
  },
  cacheComponents: true,
  partialPrefetching: true,
  output: "standalone",
  transpilePackages: ["@flyzenia/web-core", "@flyzenia/api-client"],
  // Partner verification documents (up to 10 MB) are uploaded through a server action.
  experimental: { serverActions: { bodySizeLimit: "11mb" } },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
