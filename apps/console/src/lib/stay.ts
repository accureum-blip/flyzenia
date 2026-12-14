/** Hotels, cars and cruises at the agent desk: labels shared by the search form and the booking page. */
export type StayProduct = "hotel" | "car" | "cruise";

export const STAY_LABELS: Record<StayProduct, { place: string; placeholder: string; start: string; end: string; search: string }> = {
  hotel: { place: "City (3-letter code)", placeholder: "LON", start: "Check-in", end: "Check-out", search: "Search hotels" },
  car: { place: "Pick-up airport or city", placeholder: "LHR", start: "Pick-up date", end: "Drop-off date", search: "Search cars" },
  cruise: { place: "Departure port", placeholder: "MIA", start: "Sailing from", end: "Back by", search: "Search cruises" },
};

export type StayDefaults = Partial<Record<"location" | "start_date" | "end_date" | "adults" | "children" | "rooms" | "child_ages" |
  "end_location" | "start_time" | "end_time" | "driver_age" | "customer", string>>;
