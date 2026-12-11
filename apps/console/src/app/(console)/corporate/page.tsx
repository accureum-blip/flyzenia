import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { Loading, Row } from "../desk/ui";
import { ApprovalTable, NotCorporate } from "./ui";

export default function CorporateHomePage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Business travel</h1>
      <Suspense fallback={<Loading />}><Home /></Suspense>
    </div>
  );
}

async function Home() {
  const api = await serverApi();
  const { data: me, error } = await api.GET("/v1/corporate/me");
  if (!me) return <NotCorporate error={error} />;
  const [{ data: mine }, { data: waiting }] = await Promise.all([
    api.GET("/v1/corporate/approvals", { params: { query: { mine: true } } }),
    me.can_approve ? api.GET("/v1/corporate/approvals", { params: { query: { status: "pending" } } }) : Promise.resolve({ data: [] }),
  ]);
  const toDecide = (waiting ?? []).filter((a) => a.can_decide);
  const e = me.employee;
  return (
    <div className="flex flex-col gap-8 text-sm">
      <section className="flex flex-col gap-2">
        <p>{me.company_name} · prices in {me.currency}</p>
        {e ? (
          <dl className="grid max-w-2xl grid-cols-[10rem_1fr] gap-y-1">
            <Row label="Traveller">{e.given_name} {e.family_name}{e.job_title ? ` · ${e.job_title}` : ""}</Row>
            <Row label="Department">{e.department_name ?? "—"}</Row>
            <Row label="Cost centre">{e.cost_centre_code ?? "—"}</Row>
            <Row label="Travel policy">{e.policy_name ?? "none"}</Row>
            <Row label="Line manager">{e.manager_name ?? "—"}</Row>
            <Row label="Passport">{e.document_number_masked ?? <span className="text-amber-700">not on file: ask your travel manager</span>}</Row>
          </dl>
        ) : (
          <p className="text-slate-600">You don&apos;t have a traveller profile here, so you can&apos;t book for yourself.</p>
        )}
        <div className="mt-2 flex gap-3">
          {(e || me.can_book_for_others) && <Link href="/corporate/book" className="rounded-lg bg-slate-900 px-4 py-1.5 text-white">Book a trip</Link>}
          {me.can_approve && <Link href="/corporate/approvals" className="rounded-lg border px-4 py-1.5">Approvals ({me.pending_approvals})</Link>}
        </div>
      </section>

      {toDecide.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Waiting for your decision</h2>
          <ApprovalTable rows={toDecide} />
        </section>
      )}

      <section>
        <h2 className="mb-2 font-semibold">My trips</h2>
        <p className="mb-2 text-slate-500">Trips you travel on or booked for someone else.</p>
        <ApprovalTable rows={mine ?? []} />
      </section>
    </div>
  );
}
