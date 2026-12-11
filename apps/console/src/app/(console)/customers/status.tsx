const STATUS_TONE: Record<string, string> = {
  active: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  suspended: "bg-amber-50 text-amber-800 ring-amber-200",
  closed: "bg-slate-100 text-slate-500 ring-slate-200",
  pending: "bg-slate-100 text-slate-500 ring-slate-200",
};

export function CustomerStatus({ status }: { status: string }) {
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${STATUS_TONE[status] ?? STATUS_TONE.pending}`}>{status}</span>;
}
