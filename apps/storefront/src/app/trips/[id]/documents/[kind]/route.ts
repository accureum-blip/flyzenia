import { apiDownload } from "@flyzenia/web-core/server";
import { NextResponse, type NextRequest } from "next/server";

/** E-ticket and itinerary, or receipt, as a PDF in the brand's name (the API checks the shopper may see it). */
export async function GET(_: NextRequest, { params }: RouteContext<"/trips/[id]/documents/[kind]">) {
  const { id, kind } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id) || (kind !== "itinerary" && kind !== "receipt")) {
    return new NextResponse("Not found", { status: 404 });
  }
  const res = await apiDownload(`/v1/bookings/${id}/documents/${kind}`, new URLSearchParams());
  if (!res.ok || res.headers.get("content-type") !== "application/pdf") {
    return new NextResponse(res.status === 409 ? "Nothing has been paid for this booking yet" : "Download failed",
                            { status: res.ok ? 502 : res.status });
  }
  return new NextResponse(res.body, {
    headers: {
      "content-type": "application/pdf",
      "content-disposition": res.headers.get("content-disposition") ?? `attachment; filename="${kind}.pdf"`,
      "cache-control": "no-store",
    },
  });
}
