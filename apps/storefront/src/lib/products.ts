/** Hotels, car rentals and cruises: wording per product (docs/AGENCY_CRM.md, part D). */
export type ProductKey = "hotel" | "car" | "cruise";

export interface ProductMeta {
  key: ProductKey;
  setting: string;   // tenant setting name: hotels, cars, cruises
  tab: string;
  place: string;
  placeholder: string;
  start: string;
  end: string;
  unit: string;      // what an offer is: "stay", "rental", "cruise"
  search: string;
}

export const PRODUCT_META: Record<ProductKey, ProductMeta> = {
  hotel: { key: "hotel", setting: "hotels", tab: "Hotels", place: "City", placeholder: "LIS", start: "Check-in",
           end: "Check-out", unit: "stay", search: "Search hotels" },
  car: { key: "car", setting: "cars", tab: "Car rental", place: "Pick-up airport", placeholder: "FAO",
         start: "Pick-up", end: "Drop-off", unit: "rental", search: "Search cars" },
  cruise: { key: "cruise", setting: "cruises", tab: "Cruises", place: "Departure port", placeholder: "BCN",
            start: "Sails", end: "Returns", unit: "cruise", search: "Search cruises" },
};

export function productMeta(slug: string): ProductMeta | null {
  return slug in PRODUCT_META ? PRODUCT_META[slug as ProductKey] : null;
}
