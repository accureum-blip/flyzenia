import { type Schemas, serverApi } from "@flyzenia/web-core/server";
import { Suspense } from "react";
import { ActionForm, Field, inputClass, Submit } from "@/components/action-form";
import { StyleSummary, ThemePreview } from "@/components/theme-preview";
import { permissionCodes, requireMe } from "@/lib/session";
import { FONTS, HEADERS, LAYOUTS, RADII, SURFACES, type ThemeLayout, type ThemeStyle } from "@/lib/themes";
import { Loading } from "../../desk/ui";
import { copyTheme, updateTheme } from "../actions";

export default function ThemesPage() {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">Website themes</h1>
        <p className="max-w-3xl text-sm text-slate-600">
          Each theme is a homepage layout with a style: fonts, corners, page background, header and suggested colours.
          You choose which themes each agency may use when you onboard it (all of them unless you untick some) and can change
          that later on the agency&apos;s page. Agencies pick from their themes under My brand → Theme; their logo, colours and
          text stay when they switch. Copy a theme to make a new one with other colours, fonts or shapes. Retired themes are no
          longer offered, but agencies already using one keep it until they switch.
        </p>
      </header>
      <Suspense fallback={<Loading />}><Library /></Suspense>
    </div>
  );
}

async function Library() {
  const api = await serverApi();
  const [me, { data: themes, error }] = await Promise.all([requireMe(), api.GET("/v1/admin/themes")]);
  if (!themes) return <p className="text-sm text-red-600">{(error as { detail?: string })?.detail ?? "Not available."}</p>;
  const canManage = permissionCodes(me).includes("tenants.manage");
  const active = themes.filter((t) => t.status === "active").length;
  return (
    <div className="flex flex-col gap-8">
      <p className="text-sm text-slate-600">{active} active themes, {themes.length - active} retired.</p>
      {(Object.keys(LAYOUTS) as ThemeLayout[]).map((layout) => {
        const rows = themes.filter((t) => t.layout === layout);
        if (rows.length === 0) return null;
        return (
          <section key={layout} className="flex flex-col gap-3">
            <h2 className="font-semibold">{LAYOUTS[layout].label} <span className="text-sm font-normal text-slate-500">· {LAYOUTS[layout].about}</span></h2>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {rows.map((t) => <ThemeCard key={t.id} t={t} canManage={canManage} source={themes.find((s) => s.id === t.based_on)} />)}
            </div>
          </section>
        );
      })}
    </div>
  );
}

function ThemeCard({ t, canManage, source }: { t: Schemas["ThemeOut"]; canManage: boolean; source?: Schemas["ThemeOut"] }) {
  return (
    <div className={`flex flex-col gap-2 rounded-lg border p-3 text-sm ${t.status === "retired" ? "opacity-60" : ""}`}>
      <ThemePreview layout={t.layout} style={t.style} name={t.name} />
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-medium">{t.name}</span>
        <span className="font-mono text-xs text-slate-500">{t.code}</span>
      </div>
      {t.description && <span className="text-xs text-slate-600">{t.description}</span>}
      <StyleSummary style={t.style} />
      <span className="text-xs text-slate-500">
        {t.builtin ? "Built-in" : `Copy${source ? ` of ${source.name}` : ""}`} · {t.agencies_allowed} agencies may use · {t.agencies_using} using
        {t.status === "retired" && <strong className="text-amber-700"> · retired</strong>}
      </span>
      {canManage && (
        <div className="flex flex-col gap-2 border-t pt-2">
          <details>
            <summary className="cursor-pointer text-indigo-600">Rename{t.builtin ? "" : " or restyle"}</summary>
            <ActionForm action={updateTheme} className="mt-2 flex flex-col gap-2">
              <input type="hidden" name="theme_id" value={t.id} />
              <Field label="Name"><input name="name" required minLength={2} maxLength={60} defaultValue={t.name} className={inputClass} /></Field>
              <Field label="Description"><input name="description" maxLength={300} defaultValue={t.description ?? ""} className={inputClass} /></Field>
              {!t.builtin && <><input type="hidden" name="restyle" value="1" /><StyleFields style={t.style} /></>}
              <div><Submit tone="plain">Save</Submit></div>
            </ActionForm>
          </details>
          <details>
            <summary className="cursor-pointer text-indigo-600">Copy as a new theme</summary>
            <ActionForm action={copyTheme} className="mt-2 flex flex-col gap-2">
              <input type="hidden" name="from_theme_id" value={t.id} />
              <Field label="Name"><input name="name" required minLength={2} maxLength={60} placeholder={`${t.name} 2`} className={inputClass} /></Field>
              <Field label="Code"><input name="code" required pattern="[a-z0-9][a-z0-9-]{1,39}" placeholder={`${t.code}-2`} className={`${inputClass} font-mono`} /></Field>
              <Field label="Description"><input name="description" maxLength={300} className={inputClass} /></Field>
              <StyleFields style={t.style} />
              <label className="flex items-center gap-2"><input type="checkbox" name="grant_all" defaultChecked /> Offer it to every agency that may use {t.name}</label>
              <div><Submit tone="plain">Add theme</Submit></div>
            </ActionForm>
          </details>
          <ActionForm action={updateTheme}>
            <input type="hidden" name="theme_id" value={t.id} />
            <input type="hidden" name="status" value={t.status === "active" ? "retired" : "active"} />
            <Submit tone={t.status === "active" ? "danger" : "plain"}>{t.status === "active" ? "Retire" : "Offer again"}</Submit>
          </ActionForm>
        </div>
      )}
    </div>
  );
}

function StyleFields({ style }: { style: ThemeStyle }) {
  const select = (name: string, value: string, options: [string, string][]) => (
    <select name={name} defaultValue={value} className={inputClass}>
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
  return (
    <div className="grid grid-cols-2 gap-2">
      <Field label="Main colour"><input name="primary" type="color" defaultValue={style.primary} className="h-9 w-20 rounded-lg border" /></Field>
      <Field label="Accent colour"><input name="accent" type="color" defaultValue={style.accent} className="h-9 w-20 rounded-lg border" /></Field>
      <Field label="Font">{select("font", style.font, Object.entries(FONTS).map(([k, v]) => [k, v.label]))}</Field>
      <Field label="Corners">{select("radius", style.radius, Object.entries(RADII))}</Field>
      <Field label="Page background">{select("surface", style.surface, Object.entries(SURFACES).map(([k, v]) => [k, v.label]))}</Field>
      <Field label="Header">{select("header", style.header, Object.entries(HEADERS))}</Field>
    </div>
  );
}
