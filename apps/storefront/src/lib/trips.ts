import type { Schemas } from "@flyzenia/api-client";

export type Trip = Schemas["BookingSummary"];

const INCOMPLETE = new Set(["pending_payment", "payment_failed", "supplier_failed", "expired"]);

export type TripGroup = "upcoming" | "past" | "cancelled" | "incomplete";

/** upcoming: booked and not yet travelled; past: travelled; cancelled; incomplete: never paid or confirmed. */
export function tripGroup(t: Trip, now = Date.now()): TripGroup {
  if (t.status === "cancelled") return "cancelled";
  if (INCOMPLETE.has(t.status)) return "incomplete";
  const end = t.ends_at ?? t.departure_at;
  return end && new Date(end).getTime() < now ? "past" : "upcoming";
}

export const PRODUCT_LABEL: Record<string, string> = { flight: "Flight", hotel: "Hotel", car: "Car rental", cruise: "Cruise" };

export function tripTitle(t: Trip): string {
  if (t.title) return t.title;
  return t.origin && t.destination ? `${t.origin} → ${t.destination}` : t.reference;
}

export function hasTicket(t: Trip): boolean {
  return ["confirmed", "ticketed", "cancel_requested"].includes(t.status) && !t.balance_due_at;
}

export function statusTone(status: string): string {
  if (status === "ticketed" || status === "confirmed") return "bg-emerald-100 text-emerald-800";
  if (["cancelled", "expired", "supplier_failed", "payment_failed"].includes(status)) return "bg-slate-200 text-slate-700";
  return "bg-amber-100 text-amber-800";
}

export function daysUntil(iso: string, now = Date.now()): number {
  return Math.ceil((new Date(iso).getTime() - now) / 86400000);
}
