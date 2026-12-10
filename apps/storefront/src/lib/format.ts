export function money(amount: string | number, currency: string, locale = "en"): string {
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format(Number(amount));
}

export function time(iso: string): string {
  return new Date(iso).toISOString().slice(11, 16);
}

export function day(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}

export function duration(minutes: number): string {
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

export const STATUS_LABEL: Record<string, string> = {
  pending_payment: "Awaiting payment",
  payment_failed: "Payment failed",
  payment_authorised: "Processing",
  supplier_booking: "Confirming with airline",
  supplier_failed: "Could not be confirmed",
  confirmed: "Confirmed",
  ticketed: "Ticketed",
  cancel_requested: "Cancellation in progress",
  cancelled: "Cancelled",
  expired: "Expired",
};

export const IN_PROGRESS = new Set(["payment_authorised", "supplier_booking", "confirmed", "cancel_requested"]);
