import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type { components, paths };
export type Schemas = components["schemas"];

export interface ApiClientOptions {
  baseUrl: string;
  /** Returns the current Supabase access token, if signed in. */
  getAccessToken?: () => Promise<string | null | undefined>;
  fetch?: typeof globalThis.fetch;
}

/** Typed client for the Flyzenia API, generated from its OpenAPI document. */
export function createApiClient({ baseUrl, getAccessToken, fetch }: ApiClientOptions) {
  const client = createClient<paths>({ baseUrl, fetch });
  const auth: Middleware = {
    async onRequest({ request }) {
      const token = await getAccessToken?.();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      return request;
    },
  };
  client.use(auth);
  return client;
}

/** A fresh key per logical operation; reuse it when retrying that same operation. */
export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}
