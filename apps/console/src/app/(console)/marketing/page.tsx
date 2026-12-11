import { newActionKey, serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { Loading } from "../desk/ui";
import { createChannel } from "./actions";

export default function MarketingPage() {
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">Marketing channels</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Metasearch partners, affiliates and campaigns. Each channel has a master switch and must be switched on for
          each brand it may advertise; airports can be excluded. Channels are independent of flight providers:
          switching one never changes supplier routing.{" "}
          <Link href="/marketing/report" className="text-indigo-600 hover:underline">Report</Link>
        </p>
      </header>
      <Suspense fallback={<Loading />}><Channels /></Suspense>
    </div>
  );
}

async function Channels() {
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/marketing/channels");
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <>
      {data.length === 0 ? <p className="text-sm text-slate-500">No channels yet.</p> : (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-slate-500"><th className="pr-4">Channel</th><th className="pr-4">Kind</th><th className="pr-4">Master switch</th><th className="pr-4">Feed</th><th className="pr-4 text-right">CPA</th><th className="pr-4 text-right">Clicks 30 d</th><th className="pr-4 text-right">Bookings 30 d</th></tr>
          </thead>
          <tbody>
            {data.map((c) => (
              <tr key={c.id} className="border-t">
                <td className="py-1.5 pr-4"><Link href={`/marketing/${c.id}`} className="text-indigo-600 hover:underline">{c.name}</Link> <span className="font-mono text-xs text-slate-500">{c.code}</span></td>
                <td className="pr-4">{c.kind}</td>
                <td className={`pr-4 ${c.is_enabled ? "text-green-700" : "text-red-700"}`}>{c.is_enabled ? "on" : "off"}</td>
                <td className="pr-4 font-mono text-xs">{c.feed_token_prefix ?? "—"}</td>
                <td className="pr-4 text-right">{c.cpa_percent}%</td>
                <td className="pr-4 text-right">{c.clicks_30d}</td>
                <td className="pr-4 text-right">{c.bookings_30d}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <section>
        <h2 className="mb-2 font-semibold">Add a channel</h2>
        <p className="mb-2 text-sm text-slate-600">New channels start switched off and for no brand.</p>
        <ActionForm action={createChannel} className="grid max-w-3xl grid-cols-2 gap-3">
          <input type="hidden" name="action_key" value={newActionKey()} />
          <Field label="Name"><input name="name" required minLength={2} className={inputClass} /></Field>
          <Field label="Code (lowercase, e.g. flight-compare)"><input name="code" required pattern="[a-z0-9][a-z0-9-]{1,39}" className={inputClass} /></Field>
          <Field label="Kind">
            <select name="kind" className={inputClass}>
              <option value="metasearch">metasearch</option><option value="affiliate">affiliate</option>
              <option value="campaign">campaign</option>
            </select>
          </Field>
          <Field label="Cost per ticketed booking (% of total)"><input name="cpa_percent" type="number" step="0.01" min={0} max={50} defaultValue="0" className={inputClass} /></Field>
          <Field label="Attribution window (days)"><input name="attribution_days" type="number" min={1} max={90} defaultValue={30} className={inputClass} /></Field>
          <div className="col-span-2"><Submit>Add channel</Submit></div>
        </ActionForm>
      </section>
    </>
  );
}
