"use server";

import { CURRENCY_COOKIE } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { cookies } from "next/headers";

/** Remember the shopper's currency. The API only honours currencies the brand sells in. */
export async function setCurrency(form: FormData): Promise<void> {
  const currency = String(form.get("currency") ?? "").toUpperCase();
  if (/^[A-Z]{3}$/.test(currency)) {
    (await cookies()).set(CURRENCY_COOKIE, currency, { path: "/", sameSite: "lax", maxAge: 60 * 60 * 24 * 365 });
  }
  refresh();
}
