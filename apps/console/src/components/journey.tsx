import { day, duration, time } from "@/lib/format";

export interface JourneyLike {
  origin: string | null;
  destination: string | null;
  departure_at: string | null;
  arrival_at: string | null;
  duration_minutes?: number;
  segments: { carrier: string; carrier_name: string; flight_number: string }[];
}

/** One direction of travel: times, airports, carrier and flight numbers. */
export function JourneyRow({ journey }: { journey: JourneyLike }) {
  const flights = journey.segments.map((s) => `${s.carrier}${s.flight_number}`).join(" + ");
  return (
    <div className="grid grid-cols-[9rem_1fr_6rem] items-center gap-4 text-sm">
      <div>
        <div className="font-semibold">{journey.departure_at && time(journey.departure_at)} {journey.origin}</div>
        <div className="text-xs text-slate-500">{journey.departure_at && day(journey.departure_at)}</div>
      </div>
      <div className="text-center text-xs text-slate-500">
        <div>{journey.duration_minutes ? duration(journey.duration_minutes) : ""}</div>
        <div className="border-t" />
        <div>{journey.segments[0]?.carrier_name} · {flights}{journey.segments.length > 1 ? ` · ${journey.segments.length - 1} stop` : " · direct"}</div>
      </div>
      <div className="text-right font-semibold">{journey.arrival_at && time(journey.arrival_at)} {journey.destination}</div>
    </div>
  );
}
