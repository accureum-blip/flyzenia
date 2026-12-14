"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { type FormState, problem, required, text } from "@/lib/forms";

type Passenger = Schemas["PassengerIn"] | Schemas["SavedTravellerRef"];

/** Passenger slots p0_…, p1_…: a saved traveller (p{i}_traveller_id) or details typed in. */
function passengersFrom(form: FormData): Passenger[] {
  const count = Number(form.get("passenger_count") ?? 0);
  const out: Passenger[] = [];
  for (let i = 0; i < count; i++) {
    const f = (k: string) => text(form, `p${i}_${k}`) ?? null;
    const type = String(form.get(`p${i}_passenger_type`)) as "adult" | "child" | "infant";
    const saved = f("traveller_id");
    if (saved) {
      out.push({ traveller_id: saved, passenger_type: type });
      continue;
    }
    const doc = f("document_number");
    out.push({
      passenger_type: type,
      title: f("title") as Schemas["PassengerIn"]["title"],
      given_name: f("given_name") ?? "",
      family_name: f("family_name") ?? "",
      date_of_birth: f("date_of_birth"),
      gender: (f("gender") ?? "unspecified") as Schemas["PassengerIn"]["gender"],
      nationality: f("nationality")?.toUpperCase() ?? null,
      document_type: doc ? "passport" : null,
      document_number: doc,
      document_expiry: f("document_expiry"),
      document_country: doc ? f("nationality")?.toUpperCase() ?? null : null,
    });
  }
  return out;
}

/** Book an offer or a quote. A changed price comes back as newTotal so the agent can confirm it. */
export async function book(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const email = text(form, "contact_email");
  const quoteId = text(form, "quote_id");
  const { data, error } = await api.POST("/v1/partner/bookings", {
    params: { header: { "Idempotency-Key": `${form.get("action_key")}:${form.get("expected_total")}` } },
    body: {
      offer_id: quoteId ? null : text(form, "offer_id") ?? null,
      quote_id: quoteId ?? null,
      customer_id: quoteId ? null : text(form, "customer_id") ?? null,
      expected_total: String(form.get("expected_total")),
      passengers: passengersFrom(form),
      contact: email ? { email, phone: text(form, "contact_phone") ?? null } : null,
      save_travellers: form.get("save_travellers") === "on",
      downstream_reference: text(form, "downstream_reference") ?? null,
    },
  });
  if (error || !data) {
    const p = error as { code?: string; new_total?: string };
    if (p?.code === "price_changed" && p.new_total) {
      return { error: "The airline's price has changed. Check the new total with your customer.", newTotal: p.new_total };
    }
    return problem(error);
  }
  redirect(`/desk/bookings/${data.id}`);
}

/** White-label agency desk: book for one of the agency's customers, then go to the booking to send a payment link. */
export async function bookForAgency(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const email = text(form, "contact_email");
  const { data, error } = await api.POST("/v1/tenants/{tenant_id}/desk/bookings", {
    params: { path: { tenant_id: String(form.get("tenant_id")) },
              header: { "Idempotency-Key": `${form.get("action_key")}:${form.get("expected_total")}` } },
    body: {
      offer_id: String(form.get("offer_id")),
      customer_id: String(form.get("customer_id")),
      expected_total: String(form.get("expected_total")),
      passengers: passengersFrom(form),
      contact: email ? { email, phone: text(form, "contact_phone") ?? null } : null,
      save_travellers: form.get("save_travellers") === "on",
    },
  });
  if (error || !data) {
    const p = error as { code?: string; new_total?: string };
    if (p?.code === "price_changed" && p.new_total) {
      return { error: "The airline's price has changed. Check the new total with your customer.", newTotal: p.new_total };
    }
    return problem(error);
  }
  redirect(`/bookings/${data.id}`);
}

/** White-label agency desk: a hotel, car or cruise for one of the agency's customers, then the payment link. */
export async function bookStayForAgency(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const email = text(form, "contact_email");
  const product = String(form.get("product")) as "hotel" | "car" | "cruise";
  const { data, error } = await api.POST("/v1/tenants/{tenant_id}/desk/{product}/bookings", {
    params: { path: { tenant_id: String(form.get("tenant_id")), product },
              header: { "Idempotency-Key": `${form.get("action_key")}:${form.get("expected_total")}` } },
    body: {
      offer_id: String(form.get("offer_id")),
      customer_id: String(form.get("customer_id")),
      expected_total: String(form.get("expected_total")),
      guests: passengersFrom(form),
      contact: email ? { email, phone: text(form, "contact_phone") ?? null } : null,
      save_travellers: form.get("save_travellers") === "on",
    },
  });
  if (error || !data) {
    const p = error as { code?: string; new_total?: string };
    if (p?.code === "price_changed" && p.new_total) {
      return { error: "The supplier's price has changed. Check the new total with your customer.", newTotal: p.new_total };
    }
    return problem(error);
  }
  redirect(`/bookings/${data.id}`);
}

/** White-label agency desk: add a customer, then carry on to `return_to?customer=<id>`. */
export async function createAgencyCustomer(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/tenants/{tenant_id}/desk/customers", {
    params: { path: { tenant_id: String(form.get("tenant_id")) }, header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      full_name: String(form.get("full_name") ?? "").trim(),
      email: text(form, "email") ?? null,
      phone: text(form, "phone") ?? null,
      customer_type: (text(form, "customer_type") ?? "individual") as "individual" | "company",
    },
  });
  if (error || !data) return problem(error);
  const back = String(form.get("return_to") ?? "/customers");
  redirect(back.startsWith("/") ? `${back}?customer=${data.id}` : `/customers/${data.id}`);
}

export async function pay(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const id = String(form.get("booking_id"));
  const method = String(form.get("method") ?? "card") as "card" | "wallet" | "credit";
  const { error } = await api.POST("/v1/bookings/{booking_id}/payments", {
    params: { path: { booking_id: id }, header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: method === "card"
      ? { method, payment_token: String(form.get("payment_token")) }
      : { method, payment_token: null },
  });
  refresh();
  return error ? problem(error) : { ok: "Payment taken; the booking is being confirmed with the airline." };
}

export async function cancelBooking(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/bookings/{booking_id}/cancel", {
    params: { path: { booking_id: String(form.get("booking_id")) },
              header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: { reason: text(form, "reason") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Cancellation requested" };
}

export async function sendItinerary(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/bookings/{booking_id}/send-itinerary", {
    params: { path: { booking_id: String(form.get("booking_id")) } },
    body: { email: text(form, "email") ?? null },
  });
  return error ? problem(error) : { ok: "Itinerary sent" };
}

export async function createQuote(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/partner/quotes", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      offer_id: String(form.get("offer_id")),
      customer_id: String(form.get("customer_id")),
      notes: text(form, "notes") ?? null,
      valid_hours: Number(form.get("valid_hours") ?? 48),
    },
  });
  if (error || !data) return problem(error);
  redirect(`/desk/quotes/${data.id}`);
}

export async function sendQuote(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/quotes/{quote_id}/send", {
    params: { path: { quote_id: String(form.get("quote_id")) } },
    body: { email: text(form, "email") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Quote emailed" };
}

export async function repriceQuote(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/partner/quotes/{quote_id}/reprice", {
    params: { path: { quote_id: String(form.get("quote_id")) } },
    body: { notify: form.get("notify") === "on" },
  });
  refresh();
  if (error || !data) return problem(error);
  if (data.previous_total_amount == null || data.repriced_at == null) return { ok: "Price unchanged" };
  return { ok: "Price updated" + (data.status === "sent" && form.get("notify") === "on" ? "; the customer was emailed" : "") };
}

export async function cancelQuote(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/quotes/{quote_id}/cancel", {
    params: { path: { quote_id: String(form.get("quote_id")) } },
  });
  refresh();
  return error ? problem(error) : {};
}

export async function createCustomer(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/partner/customers", {
    params: { header: { "Idempotency-Key": String(form.get("action_key")) } },
    body: {
      customer_type: String(form.get("customer_type") ?? "individual") as "individual" | "company",
      full_name: required(form, "full_name") ?? "",
      email: text(form, "email") ?? null,
      phone: text(form, "phone") ?? null,
      notes: text(form, "notes") ?? null,
    },
  });
  if (error || !data) return problem(error);
  const back = text(form, "return_to");
  redirect(back ? `${back}${back.includes("?") ? "&" : "?"}customer=${data.id}` : `/desk/customers/${data.id}`);
}

export async function updateCustomer(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/partner/customers/{customer_id}", {
    params: { path: { customer_id: String(form.get("customer_id")) } },
    body: {
      full_name: required(form, "full_name"),
      email: text(form, "email"),
      phone: text(form, "phone"),
      notes: text(form, "notes"),
      ...(form.has("status") ? { status: String(form.get("status")) as "active" | "closed" } : {}),
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function addTraveller(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const doc = text(form, "document_number") ?? null;
  const { error } = await api.POST("/v1/partner/customers/{customer_id}/travellers", {
    params: { path: { customer_id: String(form.get("customer_id")) } },
    body: {
      title: (text(form, "title") ?? null) as Schemas["TravellerIn"]["title"],
      given_name: required(form, "given_name") ?? "",
      family_name: required(form, "family_name") ?? "",
      date_of_birth: text(form, "date_of_birth") ?? null,
      gender: (text(form, "gender") ?? "unspecified") as Schemas["TravellerIn"]["gender"],
      nationality: text(form, "nationality")?.toUpperCase() ?? null,
      document_type: doc ? "passport" : null,
      document_number: doc,
      document_expiry: text(form, "document_expiry") ?? null,
      document_country: doc ? text(form, "nationality")?.toUpperCase() ?? null : null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Traveller saved" };
}

export async function removeTraveller(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/partner/customers/{customer_id}/travellers/{traveller_id}", {
    params: { path: { customer_id: String(form.get("customer_id")), traveller_id: String(form.get("traveller_id")) } },
  });
  refresh();
  return error ? problem(error) : {};
}
