"use server";

import { serverApi, type ApiProblem, type Schemas } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import type { ProductKey } from "@/lib/products";
import type { PromoProduct } from "@/lib/promo";
import { quotePromo } from "@/lib/promo-actions";

export interface ReserveState {
  error?: string;
  /** The new price (before any promotion) after a price change, and the discount at it for `promoFor`. */
  newTotal?: string;
  discount?: string;
  promoFor?: string;
}

function describe(problem: ApiProblem | undefined): string {
  if (!problem) return "Something went wrong. Please try again.";
  const errors = problem.errors as { loc: (string | number)[]; msg: string }[] | undefined;
  if (errors?.length) return errors.map((e) => `${e.loc.slice(1).join(" › ")}: ${e.msg}`).join("; ");
  return problem.detail ?? problem.title ?? "Something went wrong.";
}

export async function reserveAndPay(_: ReserveState, form: FormData): Promise<ReserveState> {
  const api = await serverApi({ storefront: true });
  const key = String(form.get("action_key"));
  const product = String(form.get("product")) as ProductKey;
  const count = Number(form.get("guest_count"));
  const guests: Schemas["PassengerIn"][] = Array.from({ length: count }, (_, i) => ({
    passenger_type: String(form.get(`g${i}_type`)) as Schemas["PassengerIn"]["passenger_type"],
    given_name: String(form.get(`g${i}_given_name`) ?? "").trim(),
    family_name: String(form.get(`g${i}_family_name`) ?? "").trim(),
    date_of_birth: String(form.get(`g${i}_date_of_birth`) || "") || null,
    gender: "unspecified",
  }));
  const created = await api.POST("/v1/products/{product}/bookings", {
    params: { path: { product }, header: { "Idempotency-Key": key } },
    body: {
      offer_id: String(form.get("offer_id")), expected_total: String(form.get("expected_total")), guests,
      contact: { email: String(form.get("email")), phone: String(form.get("phone") || "") || null },
      save_travellers: false,
      promo_code: String(form.get("promo_code") || "") || null,
    },
  });
  if (created.error || !created.data) {
    const problem = created.error as ApiProblem | undefined;
    if (problem?.code === "price_changed") {
      const promoFor = String(form.get("promo_code") || "");
      const promo = await quotePromo(String(form.get("offer_id")), product as PromoProduct, promoFor || null);
      if (promo.error || !promo.totalBefore) return { error: promo.error ?? "The price changed. Please reload the page." };
      return { newTotal: promo.totalBefore, discount: promo.discount, promoFor,
               error: "The price changed. Please review and confirm." };
    }
    return { error: describe(problem) };
  }
  await api.POST("/v1/bookings/{booking_id}/payments", {
    params: { path: { booking_id: created.data.id }, header: { "Idempotency-Key": `${key}:pay` } },
    body: { method: "card", payment_token: String(form.get("payment_token")) },
  });
  redirect(`/trips/${created.data.id}`);
}
