import { updateSession } from "@flyzenia/web-core/proxy";
import { NextResponse, type NextRequest } from "next/server";

/** Where the CRM (the console app, served under /crm) runs; each website forwards its /crm there. */
const CRM_ORIGIN = process.env.CRM_ORIGIN ?? "http://127.0.0.1:3001";

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (pathname === "/crm" || pathname.startsWith("/crm/")) {
    // The CRM finds its brand (and who may sign in) from the website's address, so pass it on.
    const headers = new Headers(request.headers);
    // A load balancer in front may already have set them; otherwise this request's own host and scheme.
    if (!headers.has("x-forwarded-host")) headers.set("x-forwarded-host", request.headers.get("host") ?? request.nextUrl.host);
    if (!headers.has("x-forwarded-proto")) headers.set("x-forwarded-proto", request.nextUrl.protocol.replace(":", ""));
    return NextResponse.rewrite(new URL(`${pathname}${search}`, CRM_ORIGIN), { request: { headers } });
  }
  const { response } = await updateSession(request);
  return response;
}

export const config = {
  matcher: [
    "/crm",
    "/crm/:path*",
    "/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)",
  ],
};
