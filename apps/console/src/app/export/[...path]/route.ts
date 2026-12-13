import { apiDownload } from "@flyzenia/web-core/server";
import { NextResponse, type NextRequest } from "next/server";

/** API list endpoints that may be downloaded as CSV through the console (the API still checks permissions). */
const EXPORTABLE = new RegExp("^/v1/(" + [
  "admin/finance/[a-z0-9/-]+",
  "admin/tenant-bills",
  "admin/agency-payouts",
  "partner/(invoices|statement|reports/sales)(/[a-z0-9-]+)?",
  "corporate/spend",
  "reseller/bookings",
  "tenants/[0-9a-f-]{36}/(reports/sales|bills|marketing/report|earnings)",
  "admin/api-bills",
  "api-clients/[0-9a-f-]{36}/bills",
  "admin/marketing/(report|events)",
].join("|") + ")$");

/** Documents the API renders as PDF (invoices and bills), passed through as they are. */
const PDF = new RegExp("^/v1/(" + [
  "(admin/finance|partner)/invoices",
  "admin/(tenant|api)-bills",
  "tenants/[0-9a-f-]{36}/bills",
  "api-clients/[0-9a-f-]{36}/bills",
].join("|") + ")/[0-9a-f-]{36}/pdf$|^/v1/bookings/[0-9a-f-]{36}/documents/(itinerary|receipt)$");

/** `/export/v1/...?...` streams `/v1/...?...&format=csv` from the API as a download. */
export async function GET(request: NextRequest, { params }: RouteContext<"/export/[...path]">) {
  const { path } = await params;
  const apiPath = `/${path.join("/")}`;
  if (PDF.test(apiPath)) {
    const res = await apiDownload(apiPath, new URLSearchParams());
    if (!res.ok || res.headers.get("content-type") !== "application/pdf") {
      return new NextResponse(res.status === 403 ? "Not allowed" : "Download failed", { status: res.ok ? 502 : res.status });
    }
    return new NextResponse(res.body, {
      headers: {
        "content-type": "application/pdf",
        "content-disposition": res.headers.get("content-disposition") ?? 'attachment; filename="invoice.pdf"',
        "cache-control": "no-store",
      },
    });
  }
  if (!EXPORTABLE.test(apiPath)) return new NextResponse("Not exportable", { status: 404 });
  const query = new URLSearchParams(request.nextUrl.searchParams);
  query.set("format", "csv");
  const res = await apiDownload(apiPath, query);
  if (!res.ok || !res.headers.get("content-type")?.startsWith("text/csv")) {
    return new NextResponse(res.status === 403 ? "Not allowed" : "Export failed", { status: res.ok ? 502 : res.status });
  }
  return new NextResponse(res.body, {
    headers: {
      "content-type": "text/csv; charset=utf-8",
      "content-disposition": res.headers.get("content-disposition") ?? 'attachment; filename="export.csv"',
      "cache-control": "no-store",
    },
  });
}
