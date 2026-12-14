export type PromoProduct = "flight" | "hotel" | "car" | "cruise";

/** The discount on an offer: from a code, or without one the best automatic offer. */
export interface Promo {
  /** Code entered (null: automatic offer or none). */
  code: string | null;
  name: string | null;
  description?: string | null;
  discount: string;
  /** The price before the discount, as the API priced it now. */
  totalBefore?: string;
  error?: string;
}

export const NO_PROMO: Promo = { code: null, name: null, discount: "0" };

/** Money arithmetic in cents. */
export function cents(...parts: (string | number)[]): number {
  return parts.reduce<number>((sum, v) => sum + Math.round(Number(v) * 100), 0);
}
