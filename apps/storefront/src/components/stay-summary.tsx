import type { Schemas } from "@flyzenia/api-client";
import { day } from "@/lib/format";
import type { ProductMeta } from "@/lib/products";

export function StaySummary({ offer, m }: { offer: Schemas["ProductOfferOut"]; m: ProductMeta }) {
  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-lg font-semibold text-slate-900">{offer.name}</h3>
      <p className="text-sm text-slate-600">{offer.category} · {offer.location_name}</p>
      <p className="text-sm text-slate-600">{m.start} {day(offer.start_at)} · {m.end} {day(offer.end_at)}</p>
      <div className="flex flex-wrap gap-1.5 text-xs">
        {offer.features.map((f) => <span key={f} className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">{f}</span>)}
      </div>
    </div>
  );
}
