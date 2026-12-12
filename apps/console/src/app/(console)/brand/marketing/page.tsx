import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { CsvLink, GroupPicker, RangeForm } from "@/components/finance-ui";
import { money } from "@/lib/format";
import { Loading, one, type Query } from "../../desk/ui";
import { setBrandChannel } from "../../marketing/actions";
import { BrandHeader, brandContext, Hidden, Refused } from "../ui";

const GROUPS: [string, string][] = [["channel", "Channel"], ["campaign", "Campaign"], ["day", "Day"]];
type Group = "channel" | "campaign" | "day";

export default function BrandMarketingPage({ searchParams }: PageProps<"/brand/marketing">) {
  return <Suspense fallback={<Loading />}><Marketing searchParams={searchParams} /></Suspense>;
}

async function Marketing({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const { tenantId, suffix } = await brandContext(q);
  const group = (GROUPS.some(([g]) => g === one(q, "group_by")) ? one(q, "group_by") : "channel") as Group;
  const range = { from: one(q, "from") ?? null, to: one(q, "to") ?? null };
  const api = await serverApi();
  const path = { tenant_id: tenantId };
  const [{ data: b, error }, { data: channels, error: cerr }, { data: rows, error: rerr }] = await Promise.all([
    api.GET("/v1/tenants/{tenant_id}", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/marketing/channels", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/marketing/report", { params: { path, query: { group_by: group, ...range } } }),
  ]);
  if (!b) return <Refused error={error} />;
  return (
    <div className="flex flex-col gap-6 text-sm">
      <BrandHeader brand={b} suffix={suffix} active="/brand/marketing" />
      <p className="max-w-3xl text-slate-600">
        Metasearch sites and affiliates that can advertise your storefront. You can switch any of them off for your
        storefront at once; channels open to brands can also be switched on by you. A channel the platform switched off
        for your brand stays off. The channel&apos;s cost (CPA) is charged by the platform on ticketed bookings.
      </p>
      {!channels ? <Refused error={cerr} /> : channels.length === 0 ? <p className="text-slate-500">No channels are available to your brand yet.</p> : (
        <table>
          <thead><tr className="text-left text-slate-500"><th className="pr-4">Channel</th><th className="pr-4">Advertising you</th><th className="pr-4">Set by platform</th><th className="pr-4 text-right">CPA</th><th className="pr-4 text-right">Clicks (30 days)</th><th className="pr-4 text-right">Bookings</th><th></th></tr></thead>
          <tbody>
            {channels.map((c) => (
              <tr key={c.channel_id} className="border-t align-middle">
                <td className="py-1.5 pr-4"><span className="font-medium">{c.name}</span> <span className="text-xs text-slate-500">{c.kind}</span></td>
                <td className={`pr-4 ${c.active ? "text-green-700" : "text-slate-500"}`}>{c.active ? "Yes" : "No"}{c.brand_choice !== null && <span className="text-xs text-slate-500"> (your choice)</span>}</td>
                <td className="pr-4">{c.staff_setting ?? (c.self_serve ? "open to brands" : "—")}</td>
                <td className="pr-4 text-right">{c.cpa_percent}%</td>
                <td className="pr-4 text-right">{c.clicks_30d}</td>
                <td className="pr-4 text-right">{c.bookings_30d}</td>
                <td className="flex gap-2 py-1">
                  {c.active ? <Choice tenantId={b.id} channelId={c.channel_id} choice="off" label="Switch off" />
                    : c.can_switch_on && <Choice tenantId={b.id} channelId={c.channel_id} choice="on" label="Switch on" />}
                  {c.brand_choice !== null && <Choice tenantId={b.id} channelId={c.channel_id} choice="default" label="Use platform setting" />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <section className="flex flex-col gap-3">
        <h2 className="font-semibold">Results</h2>
        <RangeForm from={range.from ?? undefined} to={range.to ?? undefined}>
          {suffix && <input type="hidden" name="tenant" value={tenantId} />}
          <GroupPicker value={group} options={GROUPS} />
        </RangeForm>
        <div><CsvLink path={`/v1/tenants/${tenantId}/marketing/report`} query={{ group_by: group, ...range }} /></div>
        {!rows ? <Refused error={rerr} /> : rows.length === 0 ? <p className="text-slate-500">No clicks in this period.</p> : (
          <table>
            <thead><tr className="text-left text-slate-500"><th className="pr-4">{GROUPS.find(([g]) => g === group)?.[1]}</th><th className="pr-4 text-right">Clicks</th><th className="pr-4 text-right">Bookings</th><th className="pr-4 text-right">Conversion</th><th className="pr-4 text-right">Ticketed</th><th className="pr-4 text-right">Booked value</th><th className="pr-4 text-right">Cost</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className="border-t">
                  <td className="py-1.5 pr-4">{r.label}</td>
                  <td className="pr-4 text-right">{r.clicks}</td>
                  <td className="pr-4 text-right">{r.bookings}</td>
                  <td className="pr-4 text-right">{r.conversion_rate === null ? "—" : `${(r.conversion_rate * 100).toFixed(1)}%`}</td>
                  <td className="pr-4 text-right">{r.conversions}</td>
                  <td className="pr-4 text-right">{money(r.booked_amount, r.currency ?? b.settings.default_currency)}</td>
                  <td className="pr-4 text-right">{money(r.cost, r.currency ?? b.settings.default_currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="text-xs text-slate-500">Amounts in other currencies are converted at the latest exchange rate.</p>
      </section>
    </div>
  );
}

function Choice({ tenantId, channelId, choice, label }: { tenantId: string; channelId: string; choice: string; label: string }) {
  return (
    <ActionForm action={setBrandChannel}>
      <Hidden tenantId={tenantId} />
      <input type="hidden" name="channel_id" value={channelId} />
      <input type="hidden" name="choice" value={choice} />
      <Submit tone={choice === "off" ? "danger" : "plain"}>{label}</Submit>
    </ActionForm>
  );
}
