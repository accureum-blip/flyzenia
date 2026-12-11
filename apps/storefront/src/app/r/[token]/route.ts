import { ATTRIBUTION_COOKIE, CURRENCY_COOKIE, requestHost, serverApi } from "@flyzenia/web-core/server";
import { NextResponse, type NextRequest } from "next/server";

/**
 * Landing route for metasearch deeplinks and campaign links: `/r/<signed token>`.
 * The API checks the token, records the click and says where to go; we keep the attribution token in a cookie
 * (forwarded to the API when the shopper books) and the currency the partner showed. Always redirects.
 */
export async function GET(request: NextRequest, { params }: RouteContext<"/r/[token]">) {
  const { token } = await params;
  const api = await serverApi({ storefront: true });
  const visitorIp = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || null;
  const { data } = await api.POST("/v1/marketing/clicks", {
    body: { token, visitor_ip: visitorIp, user_agent: request.headers.get("user-agent")?.slice(0, 300) ?? null },
  });
  const target = data?.redirect?.startsWith("/") && !data.redirect.startsWith("//") ? data.redirect : "/";
  // Stay on the brand's own host (request.nextUrl reflects the server's bind address, not the Host header).
  const proto = request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim() || request.nextUrl.protocol.replace(":", "");
  const response = NextResponse.redirect(new URL(target, `${proto}://${await requestHost()}`), 302);
  response.headers.set("cache-control", "no-store");
  response.headers.set("referrer-policy", "no-referrer");
  if (data?.recorded && data.attribution) {
    response.cookies.set(ATTRIBUTION_COOKIE, data.attribution, {
      path: "/", httpOnly: true, sameSite: "lax", secure: proto === "https",
      maxAge: data.max_age_seconds,
    });
  }
  if (data?.currency && /^[A-Z]{3}$/.test(data.currency)) {
    response.cookies.set(CURRENCY_COOKIE, data.currency, { path: "/", sameSite: "lax", maxAge: 60 * 60 * 24 * 365 });
  }
  return response;
}
