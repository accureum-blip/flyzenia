/** Products a storefront can sell. All four are bookable; hotels, cars and cruises run on the built-in test
 * suppliers until a real supplier is connected (docs/AGENCY_CRM.md, part D). */
export type Product = "flights" | "hotels" | "cars" | "cruises";

export const PRODUCTS: { code: Product; label: string; bookable: boolean }[] = [
  { code: "flights", label: "Flights", bookable: true },
  { code: "hotels", label: "Hotels", bookable: true },
  { code: "cars", label: "Cars", bookable: true },
  { code: "cruises", label: "Cruises", bookable: true },
];

export const productList = (form: FormData, name = "products") =>
  form.getAll(name).map(String).filter((p): p is Product => PRODUCTS.some((x) => x.code === p));

/** Supplier, pricing-rule and booking product codes (singular). */
export const RULE_PRODUCTS = [["flight", "Flights"], ["hotel", "Hotels"], ["car", "Cars"], ["cruise", "Cruises"]] as const;
export type RuleProduct = (typeof RULE_PRODUCTS)[number][0];
export const PLURAL: Record<RuleProduct, Product> = { flight: "flights", hotel: "hotels", car: "cars", cruise: "cruises" };
