/** Products a storefront can sell. Only `bookable` ones have search and booking built so far. */
export type Product = "flights" | "hotels" | "cars" | "cruises";

export const PRODUCTS: { code: Product; label: string; bookable: boolean }[] = [
  { code: "flights", label: "Flights", bookable: true },
  { code: "hotels", label: "Hotels", bookable: false },
  { code: "cars", label: "Cars", bookable: false },
  { code: "cruises", label: "Cruises", bookable: false },
];

export const productList = (form: FormData, name = "products") =>
  form.getAll(name).map(String).filter((p): p is Product => PRODUCTS.some((x) => x.code === p));
