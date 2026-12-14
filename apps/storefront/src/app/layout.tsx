import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Suspense } from "react";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { brandCss, currentTenant } from "@/lib/tenant";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  description: "Search, compare and book flights.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col">
        <Suspense><BrandStyle /></Suspense>
        <Suspense><PreviewBanner /></Suspense>
        <SiteHeader />
        <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-8 px-6 py-8">{children}</main>
        <Suspense><SiteFooter /></Suspense>
      </body>
    </html>
  );
}

/** The brand's colours, font and page title (white-label theming, §4.5). */
async function BrandStyle() {
  const tenant = await currentTenant();
  const b = tenant?.branding;
  return (
    <>
      <title>{b ? `${b.display_name}${b.tagline ? ` — ${b.tagline}` : ""}` : "Storefront unavailable"}</title>
      <style>{brandCss(tenant)}</style>
    </>
  );
}

/** Shown while this browser previews another theme (from the CRM's theme page). */
async function PreviewBanner() {
  const tenant = await currentTenant();
  if (!tenant?.previewing || !tenant.theme) return null;
  return (
    <div className="bg-amber-100 px-6 py-2 print:hidden text-center text-sm text-amber-900">
      Previewing the <strong>{tenant.theme.name}</strong> theme. Only you see this; your visitors see your current theme.{" "}
      <a href="/theme-preview?stop=1" className="font-medium underline">Stop preview</a>
    </div>
  );
}
