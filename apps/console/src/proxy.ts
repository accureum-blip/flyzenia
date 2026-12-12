import { updateSession } from "@flyzenia/web-core/proxy";
import { NextResponse, type NextRequest } from "next/server";

// Partner applications and invitation links work without a session.
const PUBLIC_PATHS = ["/login", "/apply", "/auth/"];

/** Refreshes the session and sends signed-out visitors to /login. Pages and the API still authorise. */
export async function proxy(request: NextRequest) {
  const { response, userId } = await updateSession(request);
  if (!userId && !PUBLIC_PATHS.some((p) => request.nextUrl.pathname.startsWith(p))) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = "";
    // Invitations for existing accounts come back here after signing in.
    if (request.nextUrl.pathname === "/join") url.searchParams.set("next", "/join");
    return NextResponse.redirect(url);
  }
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
