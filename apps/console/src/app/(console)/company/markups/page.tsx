import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { RulesTable } from "@/components/funds-ui";
import { RuleFields } from "@/components/rule-fields";
import { permissionCodes, requireMe } from "@/lib/session";
import { addMarkup, endMarkup } from "../../pricing/actions";

export default function MarkupsPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
      <Markups />
    </Suspense>
  );
}

async function Markups() {
  const api = await serverApi();
  const [me, { data: rules, error }, { data: partner }] = await Promise.all([
    requireMe(), api.GET("/v1/partner/markups"), api.GET("/v1/partner"),
  ]);
  if (!rules) return <p className="text-sm text-slate-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("pricing.manage");
  const currency = partner?.currency ?? "GBP";
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">Agency markup</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Your markup is added to the net price on every offer your agents see, and is part of what the customer pays.
          When there are several rules, the one with the lowest priority number that matches the offer applies. Changes apply
          to new searches; existing bookings keep the price they were booked at.
        </p>
      </header>
      <RulesTable rules={rules} end={canManage ? (r) => (
        <ActionForm action={endMarkup}>
          <input type="hidden" name="rule_id" value={r.id} />
          <Submit tone="plain">End</Submit>
        </ActionForm>
      ) : undefined} />
      {canManage && (
        <section>
          <h2 className="mb-2 font-semibold">Add a markup rule</h2>
          <ActionForm action={addMarkup} className="grid max-w-5xl grid-cols-4 gap-3">
            <RuleFields currency={currency} />
            <div className="col-span-4"><Submit>Add markup</Submit></div>
          </ActionForm>
        </section>
      )}
    </div>
  );
}
