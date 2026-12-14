import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { day, money } from "@/lib/format";
import { permissionCodes, requireMe } from "@/lib/session";
import { createPromotion, updatePromotion } from "./actions";

type Promotion = Schemas["PromotionOut"];

export default function PromotionsPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Promotions />
    </Suspense>
  );
}

const STATE: Record<Promotion["state"], string> = {
  live: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  scheduled: "bg-sky-50 text-sky-700 ring-sky-200",
  paused: "bg-amber-50 text-amber-700 ring-amber-200",
  used_up: "bg-slate-100 text-slate-600 ring-slate-200",
  ended: "bg-slate-100 text-slate-500 ring-slate-200",
};
const PRODUCT = { flight: "Flights", hotel: "Hotels", car: "Cars", cruise: "Cruises" } as const;

function discountText(p: Pick<Promotion, "kind" | "value" | "currency" | "max_discount">): string {
  if (p.kind === "fixed") return `${money(p.value, p.currency ?? "")} off`;
  const pct = `${Number(p.value)}% off`;
  return p.max_discount ? `${pct} (up to ${money(p.max_discount, p.currency ?? "")})` : pct;
}

function rules(p: Promotion): string[] {
  const out: string[] = [];
  out.push(p.products.length === 4 ? "All products" : p.products.map((x) => PRODUCT[x as keyof typeof PRODUCT]).join(", "));
  if (p.origins.length) out.push(`from ${p.origins.join(", ")}`);
  if (p.destinations.length) out.push(`to ${p.destinations.join(", ")}`);
  if (p.travel_from || p.travel_to) out.push(`travel ${p.travel_from ? day(p.travel_from) : "…"} – ${p.travel_to ? day(p.travel_to) : "…"}`);
  if (p.min_spend) out.push(`min. ${money(p.min_spend, p.currency ?? "")}`);
  if (p.first_booking_only) out.push("first booking only");
  out.push(p.per_customer_limit ? `${p.per_customer_limit}× per customer` : "unlimited per customer");
  return out;
}

async function Promotions() {
  const me = await requireMe();
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/promotions");
  if (!data) return <p className="text-sm text-slate-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("pricing.manage");
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">Promo codes &amp; offers</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Discounts for customers booking on the Flyzenia website. A <b>promo code</b> applies when the customer enters it at
          checkout; an <b>automatic offer</b> (no code) applies by itself when the trip matches, the best one if several do.
          A code replaces an automatic offer; they never stack. Agents, agency desks, agency websites and API clients never
          get them. The discount comes off the trip price (not seats or bags) and is our cost: it is booked to
          &ldquo;Promotional discounts&rdquo; and reduces the platform margin in reports.
        </p>
      </header>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="pr-4">Promotion</th><th className="pr-4">Discount</th><th className="pr-4">Applies to</th>
              <th className="pr-4">Runs</th><th className="pr-4">Uses</th><th className="pr-4">Given</th><th>State</th>
              {canManage && <th />}
            </tr>
          </thead>
          <tbody>
            {data.length === 0 && (
              <tr className="border-t"><td colSpan={8} className="py-4 text-slate-500">No promotions yet.</td></tr>
            )}
            {data.map((p) => (
              <tr key={p.id} className="border-t align-top">
                <td className="py-2 pr-4">
                  <Link href={`/promotions/${p.id}`} className="font-medium text-indigo-600 hover:underline">{p.name}</Link>
                  <div className="mt-0.5">
                    {p.code
                      ? <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-xs text-white">{p.code}</span>
                      : <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-xs text-indigo-700">Automatic offer</span>}
                    {p.featured && <span className="ml-1 rounded bg-amber-50 px-1.5 py-0.5 text-xs text-amber-700">On home page</span>}
                  </div>
                </td>
                <td className="pr-4 whitespace-nowrap">{discountText(p)}</td>
                <td className="pr-4 text-xs text-slate-600">{rules(p).join(" · ")}</td>
                <td className="pr-4 text-xs whitespace-nowrap text-slate-600">
                  {day(p.starts_at)}<br />{p.ends_at ? `to ${day(p.ends_at)}` : "no end"}
                </td>
                <td className="pr-4">{p.uses}{p.max_redemptions ? ` / ${p.max_redemptions}` : ""}</td>
                <td className="pr-4 text-xs whitespace-nowrap">
                  {Object.entries(p.discount_given).map(([cur, amt]) => <div key={cur}>{money(amt, cur)}</div>)}
                  {Object.keys(p.discount_given).length === 0 && <span className="text-slate-400">—</span>}
                </td>
                <td><span className={`rounded-full px-2 py-0.5 text-xs ring-1 ${STATE[p.state]}`}>{p.state.replace("_", " ")}</span></td>
                {canManage && (
                  <td className="pl-3">
                    {p.state !== "ended" && (
                      <div className="flex flex-wrap gap-1">
                        <ActionForm action={updatePromotion}>
                          <input type="hidden" name="promotion_id" value={p.id} />
                          <input type="hidden" name="status" value={p.status === "active" ? "paused" : "active"} />
                          <Submit tone="plain">{p.status === "active" ? "Pause" : "Resume"}</Submit>
                        </ActionForm>
                        <ActionForm action={updatePromotion}>
                          <input type="hidden" name="promotion_id" value={p.id} />
                          <input type="hidden" name="featured" value={p.featured ? "false" : "true"} />
                          <Submit tone="plain">{p.featured ? "Hide from home" : "Show on home"}</Submit>
                        </ActionForm>
                        <ActionForm action={updatePromotion}>
                          <input type="hidden" name="promotion_id" value={p.id} />
                          <input type="hidden" name="end_now" value="1" />
                          <Submit tone="danger">End</Submit>
                        </ActionForm>
                      </div>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {canManage && (
        <section className="rounded-xl border bg-white p-5">
          <h2 className="mb-1 font-semibold">New promo code or offer</h2>
          <p className="mb-4 text-xs text-slate-500">
            Amounts (fixed discount, cap, minimum spend) are in the currency you choose and converted at today&apos;s rate
            when a customer books in another currency.
          </p>
          <ActionForm action={createPromotion} className="grid gap-4 md:grid-cols-4">
            <Field label="Code (customers type it)">
              <input name="code" placeholder="SUMMER25" pattern="[A-Za-z0-9][A-Za-z0-9\-]{2,29}" className={`${inputClass} font-mono uppercase`} />
            </Field>
            <label className="flex items-center gap-2 self-end pb-2 text-sm">
              <input type="checkbox" name="automatic" /> No code: automatic offer
            </label>
            <Field label="Name (shown to customers)"><input name="name" required minLength={2} maxLength={80} className={inputClass} /></Field>
            <Field label="Description"><input name="description" maxLength={300} className={inputClass} /></Field>

            <Field label="Discount">
              <select name="kind" className={inputClass} defaultValue="percent">
                <option value="percent">Percent off</option>
                <option value="fixed">Amount off</option>
              </select>
            </Field>
            <Field label="Value"><input name="value" required inputMode="decimal" placeholder="10" className={inputClass} /></Field>
            <Field label="Currency (amounts)"><input name="currency" maxLength={3} placeholder="USD" className={`${inputClass} uppercase`} /></Field>
            <Field label="Cap (percent discounts)"><input name="max_discount" inputMode="decimal" className={inputClass} /></Field>

            <Field label="Minimum trip price"><input name="min_spend" inputMode="decimal" className={inputClass} /></Field>
            <fieldset className="md:col-span-3">
              <legend className="mb-1 text-xs font-medium text-slate-600">Products</legend>
              <div className="flex gap-4 pt-1 text-sm">
                {Object.entries(PRODUCT).map(([k, label]) => (
                  <label key={k} className="flex items-center gap-1.5">
                    <input type="checkbox" name="products" value={k} defaultChecked /> {label}
                  </label>
                ))}
              </div>
            </fieldset>

            <Field label="From (airports, cities, ports)"><input name="origins" placeholder="LHR, MAN" className={`${inputClass} uppercase`} /></Field>
            <Field label="To (flights) / place"><input name="destinations" placeholder="JFK, LIS" className={`${inputClass} uppercase`} /></Field>
            <Field label="Travel from"><input type="date" name="travel_from" className={inputClass} /></Field>
            <Field label="Travel to"><input type="date" name="travel_to" className={inputClass} /></Field>

            <Field label="Bookable from, UTC (empty: now)"><input type="datetime-local" name="starts_at" className={inputClass} /></Field>
            <Field label="Bookable until, UTC (empty: no end)"><input type="datetime-local" name="ends_at" className={inputClass} /></Field>
            <Field label="Total uses (empty: unlimited)"><input type="number" min={1} name="max_redemptions" className={inputClass} /></Field>
            <Field label="Uses per customer (0: unlimited)"><input type="number" min={0} name="per_customer_limit" defaultValue={1} className={inputClass} /></Field>

            <div className="flex flex-wrap items-center gap-6 md:col-span-3 text-sm">
              <label className="flex items-center gap-2"><input type="checkbox" name="first_booking_only" /> First booking only</label>
              <label className="flex items-center gap-2"><input type="checkbox" name="featured" /> Show on the website&apos;s home page</label>
            </div>
            <div className="self-end justify-self-end"><Submit>Create</Submit></div>
          </ActionForm>
        </section>
      )}
    </div>
  );
}
