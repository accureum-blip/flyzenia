import { NextResponse, type NextRequest } from "next/server";
import { THEME_PREVIEW_COOKIE } from "@/lib/tenant";

/** Preview this website in another of the brand's themes (only in this browser, for an hour): ?code=<theme>.
 *  ?stop=1 ends the preview. Themes the brand may not use are ignored by the API. */
export function GET(request: NextRequest) {
  const code = request.nextUrl.searchParams.get("code");
  // Relative, so it stays on the brand's own host (request.url carries the dev server's bound host).
  const res = new NextResponse(null, { status: 303, headers: { Location: "/" } });
  if (request.nextUrl.searchParams.get("stop") || !code || !/^[a-z0-9-]{2,40}$/.test(code)) {
    res.cookies.delete(THEME_PREVIEW_COOKIE);
  } else {
    res.cookies.set(THEME_PREVIEW_COOKIE, code, { path: "/", maxAge: 3600, httpOnly: true, sameSite: "lax" });
  }
  return res;
}
