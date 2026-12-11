export const CATEGORIES: Record<string, string> = {
  booking_change: "Booking change", cancellation_refund: "Cancellation / refund", payment: "Payment",
  schedule_change: "Schedule change", ticketing: "Ticketing", account: "Account", technical: "Technical", other: "Other",
};

export const STATUS_LABEL: Record<string, string> = {
  open: "Open", in_progress: "In progress", waiting_on_requester: "Waiting on requester", resolved: "Resolved", closed: "Closed",
};

const STATUS_TONE: Record<string, string> = {
  open: "bg-sky-50 text-sky-700 ring-sky-200",
  in_progress: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  waiting_on_requester: "bg-amber-50 text-amber-800 ring-amber-200",
  resolved: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  closed: "bg-slate-100 text-slate-500 ring-slate-200",
};

const PRIORITY_TONE: Record<string, string> = {
  urgent: "bg-red-50 text-red-700 ring-red-200",
  high: "bg-orange-50 text-orange-700 ring-orange-200",
  normal: "bg-slate-100 text-slate-600 ring-slate-200",
  low: "bg-slate-50 text-slate-400 ring-slate-200",
};

const chip = "rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 whitespace-nowrap";

export function TicketStatus({ status }: { status: string }) {
  return <span className={`${chip} ${STATUS_TONE[status] ?? STATUS_TONE.closed}`}>{STATUS_LABEL[status] ?? status}</span>;
}

export function PriorityChip({ priority }: { priority: string }) {
  return <span className={`${chip} ${PRIORITY_TONE[priority] ?? PRIORITY_TONE.normal}`}>{priority}</span>;
}

export function SlaChip({ breached }: { breached: boolean }) {
  return breached ? <span className={`${chip} bg-red-600 text-white ring-red-600`}>SLA breached</span> : null;
}
