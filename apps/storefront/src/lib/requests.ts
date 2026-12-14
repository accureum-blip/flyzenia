/** Help request status as customers see it: label and badge colours. */
export const REQUEST_STATUS: Record<string, [string, string]> = {
  open: ["Received", "bg-amber-100 text-amber-800"],
  in_progress: ["Being handled", "bg-sky-100 text-sky-800"],
  waiting_on_requester: ["Waiting for you", "bg-violet-100 text-violet-800"],
  resolved: ["Resolved", "bg-emerald-100 text-emerald-800"],
  closed: ["Closed", "bg-slate-200 text-slate-700"],
};
