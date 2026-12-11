export function money(amount: string | number | null | undefined, currency: string): string {
  if (amount === null || amount === undefined) return "—";
  return new Intl.NumberFormat("en", { style: "currency", currency }).format(Number(amount));
}

export function when(iso: string | null | undefined): string {
  return iso ? new Date(iso).toISOString().replace("T", " ").slice(0, 16) : "—";
}

export const STATUSES = ["pending_approval", "approval_rejected", "pending_payment", "payment_failed", "payment_authorised", "supplier_booking", "supplier_failed",
  "confirmed", "ticketed", "cancel_requested", "cancelled", "expired"] as const;

export function StatusBadge({ status }: { status: string }) {
  const tone = status === "ticketed" ? "bg-green-100 text-green-800"
    : ["supplier_failed", "payment_failed", "expired", "approval_rejected"].includes(status) ? "bg-red-100 text-red-800"
    : status === "cancelled" ? "bg-gray-200 text-gray-700" : status === "pending_approval" ? "bg-sky-100 text-sky-800" : "bg-amber-100 text-amber-800";
  return <span className={`rounded-lg px-2 py-0.5 text-xs font-medium ${tone}`}>{status.replaceAll("_", " ")}</span>;
}

export function time(iso: string): string {
  return new Date(iso).toISOString().slice(11, 16);
}

export function day(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function duration(minutes: number): string {
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

export function QuoteBadge({ status }: { status: string }) {
  const tone = status === "booked" ? "bg-green-100 text-green-800"
    : ["cancelled", "expired"].includes(status) ? "bg-gray-200 text-gray-700" : "bg-sky-100 text-sky-800";
  return <span className={`rounded-lg px-2 py-0.5 text-xs font-medium ${tone}`}>{status}</span>;
}
