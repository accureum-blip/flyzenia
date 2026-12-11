import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { CsvLink, InvoiceTable, RangeForm, StatementView } from "@/components/finance-ui";
import { Loading, one, type Query } from "../../desk/ui";

export default function MyInvoicesPage({ searchParams }: PageProps<"/company/invoices">) {
  return (
    <div className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold">Invoices &amp; statement</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Bookings charged to your credit account are invoiced on the 1st of each month, less refunds to the account.
          Your payments are matched to the oldest invoice first.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Mine searchParams={searchParams} /></Suspense>
    </div>
  );
}

async function Mine({ searchParams }: { searchParams: Promise<Query> }) {
  const q = await searchParams;
  const range = { from: one(q, "from") ?? null, to: one(q, "to") ?? null };
  const api = await serverApi();
  const [{ data: invoices, error }, { data: s }] = await Promise.all([
    api.GET("/v1/partner/invoices"),
    api.GET("/v1/partner/statement", { params: { query: range } }),
  ]);
  if (!invoices) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  return (
    <>
      <section className="flex flex-col gap-2">
        <div className="flex items-baseline gap-4">
          <h2 className="font-semibold">Invoices</h2>
          <CsvLink path="/v1/partner/invoices" />
        </div>
        <InvoiceTable rows={invoices} href={(id) => `/company/invoices/${id}`} />
      </section>
      {s && (
        <section className="flex flex-col gap-3">
          <div className="flex items-baseline gap-4">
            <h2 className="font-semibold">Statement of account</h2>
            <CsvLink path="/v1/partner/statement" query={range} />
          </div>
          <RangeForm from={s.date_from} to={s.date_to} />
          <StatementView s={s} invoiceHref={(id) => `/company/invoices/${id}`} />
        </section>
      )}
    </>
  );
}
