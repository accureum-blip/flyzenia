import { createSupabaseServerClient } from "@flyzenia/web-core/server";
import { NextResponse, type NextRequest } from "next/server";

/** Signs out a session that does not belong to this CRM (another brand's user, or a customer) and says why. */
export async function GET(request: NextRequest) {
  const supabase = await createSupabaseServerClient();
  await supabase.auth.signOut({ scope: "local" });
  const target = request.nextUrl.clone();
  target.pathname = "/login";
  target.search = "?error=other_site";
  return NextResponse.redirect(target);
}
