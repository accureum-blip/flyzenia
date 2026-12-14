"use server";

import { createSupabaseServerClient, serverApi, type ApiProblem, type Schemas } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import { quotePromo } from "@/lib/promo-actions";
import { currentTenant } from "@/lib/tenant";

export interface BookState {
  error?: string;
  /** The airline's new fare total (extras and promotion excluded) after a price change. */
  newTotal?: string;
  /** The promotion's discount at that new price, and the code it is for ("" = automatic offer). */
  discount?: string;
  promoFor?: string;
}

type Passenger = Schemas["PassengerIn"];
type SavedRef = Schemas["SavedTravellerRef"];

function passengersFrom(form: FormData): (Passenger | SavedRef)[] {
  const count = Number(form.get("passenger_count"));
  return Array.from({ length: count }, (_, i) => {
    const f = (k: string) => {
      const v = String(form.get(`p${i}_${k}`) ?? "").trim();
      return v === "" ? null : v;
    };
    const travellerId = f("traveller_id");
    if (travellerId) {
      return { traveller_id: travellerId, passenger_type: f("passenger_type") as SavedRef["passenger_type"] };
    }
    const doc = f("document_number");
    return {
      passenger_type: f("passenger_type") as Passenger["passenger_type"],
      title: f("title") as Passenger["title"],
      given_name: f("given_name") ?? "",
      family_name: f("family_name") ?? "",
      date_of_birth: f("date_of_birth"),
      gender: (f("gender") ?? "unspecified") as Passenger["gender"],
      nationality: f("nationality")?.toUpperCase() ?? null,
      document_type: doc ? "passport" : null,
      document_number: doc,
      document_expiry: f("document_expiry"),
      document_country: f("nationality")?.toUpperCase() ?? null,
    };
  });
}

function describe(problem: ApiProblem | undefined): string {
  if (!problem) return "Something went wrong. Please try again.";
  const errors = problem.errors as { loc: (string | number)[]; msg: string }[] | undefined;
  if (errors?.length) return errors.map((e) => `${e.loc.slice(1).join(" › ")}: ${e.msg}`).join("; ");
  return problem.detail ?? problem.title ?? "Something went wrong.";
}

export async function bookAndPay(_: BookState, form: FormData): Promise<BookState> {
  const api = await serverApi({ storefront: true });
  const key = String(form.get("action_key"));
  const created = await api.POST("/v1/bookings", {
    params: { header: { "Idempotency-Key": key } },
    body: {
      offer_id: String(form.get("offer_id")),
      expected_total: String(form.get("expected_total")),
      passengers: passengersFrom(form),
      contact: { email: String(form.get("email")), phone: String(form.get("phone") || "") || null },
      save_travellers: form.get("save_travellers") === "on",
      extras: JSON.parse(String(form.get("extras") || "[]")) as Schemas["ExtraSelection"][],
      promo_code: String(form.get("promo_code") || "") || null,
    },
  });
  if (created.error || !created.data) {
    const problem = created.error as ApiProblem | undefined;
    if (problem?.code === "price_changed") {
      // The fare (without extras or discount) and the discount at the new price, so extras and the promo code
      // can still be changed.
      const promoFor = String(form.get("promo_code") || "");
      const promo = await quotePromo(String(form.get("offer_id")), "flight", promoFor || null);
      if (promo.error || !promo.totalBefore) return { error: promo.error ?? "The price changed. Please reload the page." };
      return { newTotal: promo.totalBefore, discount: promo.discount, promoFor,
               error: "The airline changed the price. Please review and confirm." };
    }
    if (problem?.code === "extras_expired") {
      return { error: "Seat and bag prices have expired. Please reload the page to choose them again." };
    }
    return { error: describe(problem) };
  }
  const booking = created.data;
  await api.POST("/v1/bookings/{booking_id}/payments", {
    params: { path: { booking_id: booking.id }, header: { "Idempotency-Key": `${key}:pay` } },
    body: { method: "card", payment_token: String(form.get("payment_token")) },
  });
  redirect(`/trips/${booking.id}`);
}

/** Guest checkout: an anonymous session for this storefront, so the booking flow is the same as for members. */
export async function continueAsGuest(form: FormData): Promise<void> {
  const next = String(form.get("next") ?? "/");
  const supabase = await createSupabaseServerClient();
  const tenant = await currentTenant();
  const { error } = await supabase.auth.signInAnonymously({ options: { data: { tenant_code: tenant?.code } } });
  if (error) redirect(`/login?next=${encodeURIComponent(next)}&guest=unavailable`);
  redirect(next.startsWith("/book/") || next.startsWith("/reserve/") ? next : "/");
}
