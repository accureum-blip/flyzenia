import type { Schemas } from "@flyzenia/web-core/server";

type Offer = Schemas["ProductOfferOut"];

export interface ResultPhoto {
  src: string;
  /** The supplier's own photo of this hotel or car; otherwise a stock photo standing in for it. */
  supplier: boolean;
  /** Cars from suppliers are cut-outs (shown whole); photos fill the frame. */
  fit: "cover" | "contain";
}

/** Stock photos in public/images/results (Unsplash, free licence). */
const HOTEL_PHOTOS = 7;

function supplierImage(o: Offer): string | null {
  const v = o.facts.image;
  return typeof v === "string" && v.startsWith("https://") ? v : null;
}

/** A small stable hash, so a hotel keeps the same stock photo across searches. */
function hash(text: string): number {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) >>> 0;
  return h;
}

export function hotelPhoto(o: Offer): ResultPhoto {
  const own = supplierImage(o);
  if (own) return { src: own, supplier: true, fit: "cover" };
  const n = (hash(String(o.facts.hotel_id ?? `${o.name}|${o.location}`)) % HOTEL_PHOTOS) + 1;
  return { src: `/images/results/hotel-${n}.jpg`, supplier: false, fit: "cover" };
}

/** The car's class from its category and name ("Mini · Manual · 4 seats", "Toyota RAV4 or similar"). */
function carClass(o: Offer): "mini" | "compact" | "suv" | "premium" {
  const text = `${o.category} ${o.name} ${String(o.facts.car_code ?? "")}`.toLowerCase();
  if (/\b(suv|4x4|crossover|jeep)\b/.test(text)) return "suv";
  if (/\b(premium|luxury|executive|full[- ]?size|standard elite|prestige)\b/.test(text)) return "premium";
  if (/\b(mini|economy|city)\b/.test(text)) return "mini";
  return "compact";
}

export function carPhoto(o: Offer): ResultPhoto {
  const own = supplierImage(o);
  return own ? { src: own, supplier: true, fit: "contain" }
    : { src: `/images/results/car-${carClass(o)}.jpg`, supplier: false, fit: "cover" };
}

/** The supplier's photos of a hotel (Hotelbeds), for the hotel's page. */
export function hotelGallery(o: Offer): string[] {
  const v = o.facts.images;
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && x.startsWith("https://")) : [];
}
