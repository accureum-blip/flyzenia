import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { BalanceTable, PayoutTable } from "@/components/earnings-ui";
import { CsvLink } from "@/components/finance-ui";
import { PayoutForm } from "@/components/payout-form";
import { permissionCodes, requireMe } from "@/lib/session";
import { Loading } from "../../desk/ui";

export default function AgencyPayoutsPage() {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Agency payouts</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          White-label agencies earn the markup and service fee from their own pricing rules on each ticketed booking; refunds take
          back the same share. Send the bank transfer, then record it here with its reference: the agency&apos;s open subscription
          bills in that currency are deducted first, oldest first, while they fit, and marked paid.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Payouts /></Suspense>
    </div>
  );
}

async function Payouts() {
  const api = await serverApi();
  const [me, { data: owed, error }, { data: payouts }] = await Promise.all([
    requireMe(), api.GET("/v1/admin/agency-earnings"), api.GET("/v1/admin/agency-payouts"),
  ]);
  if (!owed) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canPay = permissionCodes(me).includes("invoices.manage");
  return (
    <>
      <section className="flex flex-col gap-2 text-sm">
        <h2 className="font-semibold">Owed to agencies</h2>
        <BalanceTable rows={owed} showBrand
          action={(b) => (
            <div className="flex items-center gap-3">
              {canPay && Number(b.owed) > 0 && <PayoutForm tenantId={b.tenant_id} currency={b.currency} />}
              <Link href={`/brand/earnings?tenant=${b.tenant_id}`} className="text-indigo-600 hover:underline">Statement</Link>
            </div>
          )} />
      </section>
      <section className="flex flex-col gap-2 text-sm">
        <div className="flex items-baseline gap-4"><h2 className="font-semibold">Payouts</h2><CsvLink path="/v1/admin/agency-payouts" /></div>
        <PayoutTable rows={payouts ?? []} showBrand />
      </section>
    </>
  );
}
