import { updateSession } from "@flyzenia/web-core/proxy";
import { NextResponse, type NextRequest } from "next/server";

/** Refreshes the session and sends signed-out visitors to /login. Pages and the API still authorise. */
export async function proxy(request: NextRequest) {
  const { response, userId } = await updateSession(request);
  if (!userId && !request.nextUrl.pathname.startsWith("/login")) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = "";
    return NextResponse.redirect(url);
  }
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
