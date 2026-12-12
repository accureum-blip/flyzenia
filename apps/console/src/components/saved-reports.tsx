import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { deleteReport, saveReport, scheduleReport, sendReport } from "@/app/(console)/reports/actions";

type Kind = Schemas["SavedReportIn"]["report"];
const RANGES = [["last_month", "Last month"], ["month_to_date", "Month to date"], ["last_7_days", "Last 7 days"], ["last_30_days", "Last 30 days"]];
const SCHEDULES = [["none", "Not emailed"], ["weekly", "Weekly (Mondays)"], ["monthly", "Monthly (1st)"]];

/** The caller's saved reports of one kind, and a form to save the report as shown (page = where it opens). */
export async function SavedReports({ kind, page, params }: { kind: Kind; page: string; params: Record<string, string | null | undefined> }) {
  const api = await serverApi();
  const { data } = await api.GET("/v1/reports/saved");
  const mine = (data ?? []).filter((r) => r.report === kind && (kind !== "brand_sales" || r.params.tenant_id === params.tenant_id));
  const open = (p: Record<string, unknown>) => {
    const q = new URLSearchParams(Object.entries(p).filter(([k, v]) => k !== "tenant_id" && v).map(([k, v]) => [k, String(v)]));
    return `${page}${q.size ? `${page.includes("?") ? "&" : "?"}${q}` : ""}`;
  };
  return (
    <section className="flex flex-col gap-3 text-sm">
      <h2 className="font-semibold">Saved reports</h2>
      {mine.length > 0 && (
        <table className="max-w-5xl">
          <thead className="text-left text-xs text-slate-500"><tr><th className="py-1 pr-4">Name</th><th className="pr-4">Period</th><th className="pr-4">Email</th><th className="pr-4">Last sent</th><th /></tr></thead>
          <tbody>
            {mine.map((r) => (
              <tr key={r.id} className="border-t align-top">
                <td className="py-1.5 pr-4"><Link href={open(r.params)} className="font-medium text-indigo-600 hover:underline">{r.name}</Link>
                  {r.last_error && <div className="text-xs text-red-700">Last run failed: {r.last_error}</div>}</td>
                <td className="pr-4">{RANGES.find(([v]) => v === r.date_range)?.[1]}</td>
                <td className="pr-4">
                  <ActionForm action={scheduleReport} className="flex items-center gap-2">
                    <input type="hidden" name="report_id" value={r.id} />
                    <select name="schedule" defaultValue={r.schedule} aria-label="Email schedule" className={inputClass}>
                      {SCHEDULES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                    <Submit tone="plain">Set</Submit>
                  </ActionForm>
                </td>
                <td className="pr-4 text-slate-500">{r.last_sent_at ? when(r.last_sent_at) : "Never"}</td>
                <td className="flex gap-2">
                  <ActionForm action={sendReport}><input type="hidden" name="report_id" value={r.id} /><Submit tone="plain">Email me now</Submit></ActionForm>
                  <ActionForm action={deleteReport}><input type="hidden" name="report_id" value={r.id} /><Submit tone="plain">Delete</Submit></ActionForm>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ActionForm action={saveReport} className="flex flex-wrap items-end gap-3">
        <input type="hidden" name="report" value={kind} />
        {Object.entries(params).map(([k, v]) => v ? <input key={k} type="hidden" name={k} value={v} /> : null)}
        <Field label="Save the report as shown, named"><input name="name" required minLength={2} maxLength={120} className={`${inputClass} w-64`} /></Field>
        <Field label="Period each time">
          <select name="date_range" defaultValue="last_month" className={inputClass}>{RANGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        </Field>
        <Field label="Email it to me">
          <select name="schedule" defaultValue="none" className={inputClass}>{SCHEDULES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        </Field>
        <Submit tone="plain">Save report</Submit>
      </ActionForm>
    </section>
  );
}
