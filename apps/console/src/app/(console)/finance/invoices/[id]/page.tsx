import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { InvoiceView } from "@/components/finance-ui";
import { Loading } from "../../../desk/ui";

export default function InvoicePage({ params }: PageProps<"/finance/invoices/[id]">) {
  return <Suspense fallback={<Loading />}><Invoice params={params} /></Suspense>;
}

async function Invoice({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/finance/invoices/{invoice_id}", { params: { path: { invoice_id: id } } });
  if (!data) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Invoice not found."}</p>;
  return <InvoiceView inv={data} bookingHref={(b) => `/bookings/${b}`} csvPath={`/v1/admin/finance/invoices/${id}`} />;
}
