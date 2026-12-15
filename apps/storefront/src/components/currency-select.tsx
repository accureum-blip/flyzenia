"use client";

import { useSyncExternalStore } from "react";

const noSubscribe = () => () => {};

/** The currency list: choosing one switches straight away. The "Change" button is for browsers without
 *  JavaScript only, so the page works either way. */
export function CurrencySelect({ current, currencies }: { current: string; currencies: string[] }) {
  const js = useSyncExternalStore(noSubscribe, () => true, () => false);   // false while server-rendered
  return (
    <>
      <select name="currency" defaultValue={current} aria-label="Currency"
              onChange={(e) => e.currentTarget.form?.requestSubmit()}
              className="rounded-full !border-0 bg-transparent py-0.5 pl-2 pr-1 font-medium">
        {currencies.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
      {!js && (
        <button className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 hover:bg-slate-200">
          Change
        </button>
      )}
    </>
  );
}
