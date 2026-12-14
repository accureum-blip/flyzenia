"use client";

import type { Schemas } from "@flyzenia/web-core/server";
import { useRef } from "react";
import { ThemePreview } from "./theme-preview";

/** Tick the themes an agency may use (form field `theme_ids`), with select all / none. */
export function ThemeChecklist({ themes, checked, locked }: {
  themes: Schemas["ThemeOut"][]; checked?: string[]; locked?: string | null;
}) {
  const box = useRef<HTMLFieldSetElement>(null);
  const setAll = (on: boolean) => box.current?.querySelectorAll<HTMLInputElement>("input[name=theme_ids]")
    .forEach((i) => { if (!i.disabled) i.checked = on; });
  return (
    <fieldset ref={box} className="flex flex-col gap-2 text-sm">
      <legend className="mb-1 flex items-center gap-3 text-slate-600">
        Website themes the agency may use
        <button type="button" onClick={() => setAll(true)} className="text-indigo-600 hover:underline">Select all</button>
        <button type="button" onClick={() => setAll(false)} className="text-indigo-600 hover:underline">None</button>
      </legend>
      <div className="grid max-h-[28rem] gap-2 overflow-y-auto pr-1 sm:grid-cols-3 lg:grid-cols-4">
        {themes.map((t) => (
          <label key={t.id} className="flex cursor-pointer flex-col gap-1 rounded-lg border p-2 has-[:checked]:border-slate-900">
            <ThemePreview layout={t.layout} style={t.style} name={t.name} />
            <span className="flex items-center gap-1.5">
              <input type="checkbox" name="theme_ids" value={t.id} defaultChecked={checked ? checked.includes(t.id) : true} />
              {t.name}
              {locked === t.id && <span className="text-xs text-slate-500">(in use)</span>}
            </span>
          </label>
        ))}
      </div>
      {locked && <p className="text-xs text-slate-500">The theme in use can only be removed after the agency switches to another.</p>}
    </fieldset>
  );
}
