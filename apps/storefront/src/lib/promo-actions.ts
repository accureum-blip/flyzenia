"use server";

import { serverApi, type ApiProblem } from "@flyzenia/web-core/server";
import { NO_PROMO, type Promo, type PromoProduct } from "@/lib/promo";

/** What a promo code (or, without one, the best automatic offer) takes off an offer now. */
export async function quotePromo(offerId: string, product: PromoProduct, code: string | null): Promise<Promo> {
  const api = await serverApi({ storefront: true });
  const { data, error } = await api.POST("/v1/promotions/quote", {
    body: { offer_id: offerId, product, code: code?.trim().toUpperCase() || null },
  });
  if (!data) {
    const p = error as ApiProblem | undefined;
    return { ...NO_PROMO, error: p?.detail ?? "This promo code cannot be used" };
  }
  if (!data.applied) return { ...NO_PROMO, totalBefore: data.total_before };
  return { code: data.code ?? null, name: data.name ?? null, description: data.description,
           discount: data.discount_amount ?? "0", totalBefore: data.total_before };
}
