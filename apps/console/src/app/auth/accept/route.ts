import { createSupabaseServerClient } from "@flyzenia/web-core/server";
import type { EmailOtpType } from "@supabase/supabase-js";
import { NextResponse, type NextRequest } from "next/server";

const ALLOWED: EmailOtpType[] = ["invite", "magiclink"];

/** Landing point of invitation emails: exchanges the one-time token for a session, then asks for a password. */
export async function GET(request: NextRequest) {
  const tokenHash = request.nextUrl.searchParams.get("token_hash");
  const type = request.nextUrl.searchParams.get("type") as EmailOtpType | null;
  const target = request.nextUrl.clone();
  target.search = "";

  if (tokenHash && type && ALLOWED.includes(type)) {
    const supabase = await createSupabaseServerClient();
    const { error } = await supabase.auth.verifyOtp({ token_hash: tokenHash, type });
    if (!error) {
      target.pathname = "/auth/set-password";
      return NextResponse.redirect(target);
    }
  }
  target.pathname = "/login";
  target.searchParams.set("error", "invitation");
  return NextResponse.redirect(target);
}
