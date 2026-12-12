import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { when } from "@/lib/format";
import { Loading } from "../../desk/ui";
import {
  createCampaign, deleteScope, makeLink, revokeFeedToken, rotateFeedToken, setScope, switchChannel, toggleCampaign,
  updateChannel,
} from "../actions";

export default function ChannelPage({ params }: PageProps<"/marketing/[id]">) {
  return (
    <div className="flex flex-col gap-8">
      <Link href="/marketing" className="text-sm text-indigo-600 hover:underline">← Marketing channels</Link>
      <Suspense fallback={<Loading />}><Channel params={params} /></Suspense>
    </div>
  );
}

async function Channel({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const [{ data: c, error }, { data: tenants }] = await Promise.all([
    api.GET("/v1/admin/marketing/channels/{channel_id}", { params: { path: { channel_id: id } } }),
    api.GET("/v1/admin/marketing/brands"),
  ]);
  if (!c) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const brands = tenants ?? [];
  const hidden = <input type="hidden" name="channel_id" value={c.id} />;
  return (
    <>
      <header className="flex items-start justify-between gap-6">
        <div>
          <h1 className="text-2xl font-semibold">{c.name} <span className="font-mono text-sm text-slate-500">{c.code} · {c.kind}</span></h1>
          <p className="text-sm text-slate-600">
            {c.clicks_30d} clicks and {c.bookings_30d} bookings in 30 days ·{" "}
            <Link href={`/marketing/report?channel_id=${c.id}&group_by=campaign`} className="text-indigo-600 hover:underline">report</Link>
          </p>
        </div>
        <ActionForm action={switchChannel} className="flex flex-col items-end gap-1">
          {hidden}
          <input type="hidden" name="is_enabled" value={String(!c.is_enabled)} />
          <span className={`text-sm font-medium ${c.is_enabled ? "text-green-700" : "text-red-700"}`}>Master switch: {c.is_enabled ? "on" : "off"}</span>
          <Submit tone={c.is_enabled ? "danger" : "primary"}>{c.is_enabled ? "Switch off" : "Switch on"}</Submit>
        </ActionForm>
      </header>

      <section>
        <h2 className="mb-2 font-semibold">Settings</h2>
        <ActionForm action={updateChannel} className="grid max-w-3xl grid-cols-3 gap-3">
          {hidden}
          <Field label="Name"><input name="name" defaultValue={c.name} className={inputClass} /></Field>
          <Field label="CPA (% of a ticketed booking)"><input name="cpa_percent" type="number" step="0.01" min={0} max={50} defaultValue={c.cpa_percent} className={inputClass} /></Field>
          <Field label="Attribution window (days)"><input name="attribution_days" type="number" min={1} max={90} defaultValue={c.attribution_days} className={inputClass} /></Field>
          <Field label="Feed requests per minute"><input name="feed_requests_per_minute" type="number" min={1} defaultValue={c.feed_requests_per_minute} className={inputClass} /></Field>
          <Field label="Offers per feed response"><input name="max_offers" type="number" min={1} max={100} defaultValue={c.max_offers} className={inputClass} /></Field>
          <Field label="Notes"><input name="notes" defaultValue={c.notes ?? ""} className={inputClass} /></Field>
          <label className="col-span-3 flex items-center gap-2">
            <input type="checkbox" name="brand_self_serve" value="1" defaultChecked={c.brand_self_serve} />
            Open to brands: white-label brands can switch this channel on for their own storefront
          </label>
          <div className="col-span-3"><Submit>Save</Submit></div>
        </ActionForm>
      </section>

      <section className="max-w-3xl">
        <h2 className="mb-2 font-semibold">Metasearch feed</h2>
        <p className="mb-2 text-sm text-slate-600">
          The partner calls <code>GET /meta/v1/flights?origin=…&amp;destination=…&amp;departure_date=…&amp;site=&lt;brand domain&gt;</code>{" "}
          with the token in the <code>X-Feed-Token</code> header. Offers are priced as on the brand&apos;s storefront and
          carry signed deeplinks. Current token: <span className="font-mono">{c.feed_token_prefix ? `${c.feed_token_prefix}_…` : "none"}</span>
        </p>
        <div className="flex gap-3">
          <ActionForm action={rotateFeedToken} className="flex flex-col gap-2">{hidden}<Submit>{c.feed_token_prefix ? "Issue a new token" : "Issue a token"}</Submit></ActionForm>
          {c.feed_token_prefix && <ActionForm action={revokeFeedToken}>{hidden}<Submit tone="danger">Revoke</Submit></ActionForm>}
        </div>
      </section>

      <section>
        <h2 className="mb-2 font-semibold">Brands and airports</h2>
        <p className="mb-2 max-w-3xl text-sm text-slate-600">
          The channel serves a brand only when the brand is switched on here. An airport switched off excludes every
          route from or to it.
        </p>
        {c.scopes.length > 0 && (
          <table className="mb-3 text-sm">
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Scope</th><th className="pr-4">Value</th><th className="pr-4">State</th><th /></tr></thead>
            <tbody>
              {c.scopes.map((s) => (
                <tr key={s.id} className="border-t">
                  <td className="py-1 pr-4">{s.scope_type === "tenant" ? "brand" : "airport"}</td>
                  <td className="pr-4">{s.label ?? <span className="font-mono">{s.scope_value}</span>}</td>
                  <td className={`pr-4 ${s.is_enabled ? "text-green-700" : "text-red-700"}`}>{s.is_enabled ? "on" : "off"}</td>
                  <td><ActionForm action={deleteScope}>{hidden}<input type="hidden" name="scope_id" value={s.id} /><Submit tone="plain">Remove</Submit></ActionForm></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="flex flex-wrap gap-8">
          <ActionForm action={setScope} className="flex items-end gap-2">
            {hidden}
            <input type="hidden" name="scope_type" value="tenant" />
            <Field label="Brand">
              {brands.length > 0 ? (
                <select name="scope_value" className={inputClass}>
                  {brands.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.domain})</option>)}
                </select>
              ) : <input name="scope_value" required placeholder="brand id" className={inputClass} />}
            </Field>
            <select name="is_enabled" aria-label="State" className={inputClass}><option value="true">on</option><option value="false">off</option></select>
            <Submit>Set</Submit>
          </ActionForm>
          <ActionForm action={setScope} className="flex items-end gap-2">
            {hidden}
            <input type="hidden" name="scope_type" value="airport" />
            <Field label="Airport (IATA)"><input name="scope_value" required pattern="[A-Za-z]{3}" className={`${inputClass} w-24 uppercase`} /></Field>
            <select name="is_enabled" aria-label="State" className={inputClass}><option value="false">off</option><option value="true">on</option></select>
            <Submit>Set</Submit>
          </ActionForm>
        </div>
      </section>

      <section>
        <h2 className="mb-2 font-semibold">Campaigns</h2>
        {c.campaigns.length > 0 && (
          <table className="mb-3 text-sm">
            <thead><tr className="text-left text-slate-500"><th className="pr-4">Campaign</th><th className="pr-4">Code</th><th className="pr-4">Runs</th><th className="pr-4">State</th><th /></tr></thead>
            <tbody>
              {c.campaigns.map((k) => (
                <tr key={k.id} className="border-t">
                  <td className="py-1 pr-4">{k.name}</td><td className="pr-4 font-mono">{k.code}</td>
                  <td className="pr-4">{k.starts_on ?? "…"} – {k.ends_on ?? "…"}</td>
                  <td className="pr-4">{k.is_active ? "active" : "paused"}</td>
                  <td>
                    <ActionForm action={toggleCampaign}>
                      {hidden}<input type="hidden" name="campaign_id" value={k.id} />
                      <input type="hidden" name="is_active" value={String(!k.is_active)} />
                      <Submit tone="plain">{k.is_active ? "Pause" : "Resume"}</Submit>
                    </ActionForm>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <ActionForm action={createCampaign} className="flex flex-wrap items-end gap-2">
          {hidden}
          <Field label="Name"><input name="name" required minLength={2} className={inputClass} /></Field>
          <Field label="Code"><input name="code" required pattern="[a-z0-9][a-z0-9-]{1,39}" className={inputClass} /></Field>
          <Field label="Starts"><input name="starts_on" type="date" className={inputClass} /></Field>
          <Field label="Ends"><input name="ends_on" type="date" className={inputClass} /></Field>
          <Submit>Add campaign</Submit>
        </ActionForm>
      </section>

      <section className="max-w-3xl">
        <h2 className="mb-2 font-semibold">Campaign link</h2>
        <p className="mb-2 text-sm text-slate-600">
          A signed link to a brand&apos;s storefront page, or to a search when you give a route and date. Clicks are
          attributed to this channel (and campaign) while the channel and brand stay switched on.
        </p>
        <ActionForm action={makeLink} className="grid grid-cols-3 gap-3">
          {hidden}
          <Field label="Brand">
            {brands.length > 0 ? (
              <select name="tenant_id" className={inputClass}>
                {brands.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            ) : <input name="tenant_id" required placeholder="brand id" className={inputClass} />}
          </Field>
          <Field label="Campaign">
            <select name="campaign_id" className={inputClass}>
              <option value="">(none)</option>
              {c.campaigns.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
            </select>
          </Field>
          <Field label="Page"><input name="path" defaultValue="/" className={inputClass} /></Field>
          <Field label="From (optional)"><input name="origin" pattern="[A-Za-z]{3}" className={`${inputClass} uppercase`} /></Field>
          <Field label="To"><input name="destination" pattern="[A-Za-z]{3}" className={`${inputClass} uppercase`} /></Field>
          <Field label="Departure"><input name="departure_date" type="date" className={inputClass} /></Field>
          <div className="col-span-3"><Submit>Create link</Submit></div>
        </ActionForm>
      </section>
      <p className="text-xs text-slate-400">Created {when(c.created_at)} · updated {when(c.updated_at)}</p>
    </>
  );
}
