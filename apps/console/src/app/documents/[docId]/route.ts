import { serverApi } from "@flyzenia/web-core/server";
import { NextResponse, type NextRequest } from "next/server";

/** Redirects to a short-lived signed URL. Staff pass ?partner=<id>; partner users get their own documents. */
export async function GET(request: NextRequest, { params }: RouteContext<"/documents/[docId]">) {
  const { docId } = await params;
  const partnerId = request.nextUrl.searchParams.get("partner");
  const api = await serverApi();
  const { data } = partnerId
    ? await api.GET("/v1/admin/partners/{partner_id}/documents/{document_id}/download", {
        params: { path: { partner_id: partnerId, document_id: docId } },
      })
    : await api.GET("/v1/partner/documents/{document_id}/download", { params: { path: { document_id: docId } } });
  if (!data) return new NextResponse("Not found", { status: 404 });
  return NextResponse.redirect(data.url);
}
