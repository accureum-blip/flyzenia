import { serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { StyleSummary, ThemePreview } from "@/components/theme-preview";
import { LAYOUTS } from "@/lib/themes";
import { Loading, type Query } from "../../desk/ui";
import { chooseTheme } from "../actions";
import { BrandHeader, brandContext, Hidden, Refused } from "../ui";

export default function BrandThemesPage({ searchParams }: PageProps<"/brand/themes">) {
  return <Suspense fallback={<Loading />}><Themes searchParams={searchParams} /></Suspense>;
}

async function Themes({ searchParams }: { searchParams: Promise<Query> }) {
  const { tenantId, suffix } = await brandContext(await searchParams);
  const api = await serverApi();
  const path = { tenant_id: tenantId };
  const [{ data: b, error }, { data: themes }] = await Promise.all([
    api.GET("/v1/tenants/{tenant_id}", { params: { path } }),
    api.GET("/v1/tenants/{tenant_id}/themes", { params: { path } }),
  ]);
  if (!b || !themes) return <Refused error={error} />;
  const colours = { primary: b.branding.primary_color, accent: b.branding.accent_color };
  const current = themes.current;
  const preview = (code: string) => b.storefront_url ? `${b.storefront_url}/theme-preview?code=${encodeURIComponent(code)}` : null;
  return (
    <div className="flex flex-col gap-6">
      <BrandHeader brand={b} suffix={suffix} active="/brand/themes" />
      <p className="max-w-3xl text-sm text-slate-600">
        Pick how your website looks: the homepage layout, fonts, corners, page background and header. Your logo, colours and
        text stay when you switch (tick &quot;use its colours&quot; to take the theme&apos;s colours instead). Previews below use your
        colours. Open a preview on your website to see it with your real content before switching; only you see it.
      </p>
      {current && (
        <section className="flex flex-wrap items-start gap-4 rounded-lg border border-slate-900 p-3 text-sm">
          <div className="w-72"><ThemePreview layout={current.layout} style={current.style} colours={colours} name={current.name} /></div>
          <div className="flex flex-col gap-1">
            <span className="text-xs uppercase tracking-wide text-slate-500">Your website uses</span>
            <strong className="text-base">{current.name}</strong>
            <span className="text-slate-600">{LAYOUTS[current.layout].label} layout · {LAYOUTS[current.layout].about.toLowerCase()}</span>
            <StyleSummary style={current.style} />
            {current.status === "retired" && <span className="text-xs text-amber-700">This theme has been retired: you can keep it, but once you switch you cannot come back to it.</span>}
          </div>
        </section>
      )}
      {themes.available.length === 0 && <p className="text-sm text-slate-500">No themes are available to your agency. Contact the platform.</p>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {themes.available.map((t) => {
          const href = preview(t.code);
          return (
            <div key={t.id} className={`flex flex-col gap-2 rounded-lg border p-3 text-sm ${t.id === current?.id ? "border-slate-900" : ""}`}>
              <ThemePreview layout={t.layout} style={t.style} colours={colours} name={t.name} />
              <span className="font-medium">{t.name}</span>
              <span className="text-xs text-slate-600">{LAYOUTS[t.layout].label}: {t.description ?? LAYOUTS[t.layout].about}</span>
              <StyleSummary style={t.style} />
              {t.id === current?.id ? (
                <span className="text-xs font-medium text-emerald-700">In use</span>
              ) : (
                <ActionForm action={chooseTheme} className="flex flex-col gap-2 border-t pt-2">
                  <Hidden tenantId={b.id} />
                  <input type="hidden" name="theme_id" value={t.id} />
                  <label className="flex items-center gap-2 text-xs">
                    <input type="checkbox" name="use_theme_colours" /> Use its colours
                    <span className="inline-block h-3 w-3 rounded-sm" style={{ background: t.style.primary }} />
                    <span className="inline-block h-3 w-3 rounded-sm" style={{ background: t.style.accent }} />
                  </label>
                  <div className="flex flex-wrap items-center gap-3 whitespace-nowrap">
                    <Submit tone="plain">Use this theme</Submit>
                    {href && <a href={href} target="_blank" rel="noreferrer" className="text-xs text-indigo-600 hover:underline">Preview on website ↗</a>}
                  </div>
                </ActionForm>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
