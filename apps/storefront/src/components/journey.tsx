import { day, duration, time } from "@/lib/format";

export interface JourneyLike {
  origin: string | null;
  destination: string | null;
  departure_at: string | null;
  arrival_at: string | null;
  duration_minutes?: number;
  segments: { carrier_name: string; flight_number: string; aircraft?: string | null }[];
}

export function JourneyRow({ journey }: { journey: JourneyLike }) {
  const seg = journey.segments[0];
  return (
    <div className="grid grid-cols-[6rem_1fr_6rem] items-center gap-4">
      <div>
        <div className="text-lg font-semibold">{journey.departure_at && time(journey.departure_at)}</div>
        <div className="text-xs text-gray-500">{journey.origin} · {journey.departure_at && day(journey.departure_at)}</div>
      </div>
      <div className="text-center text-xs text-gray-500">
        <div>{journey.duration_minutes ? duration(journey.duration_minutes) : ""}</div>
        <div className="border-t" />
        <div>{seg ? `${seg.carrier_name} · ${seg.flight_number}` : ""}{journey.segments.length > 1 ? " · 1+ stop" : " · direct"}</div>
      </div>
      <div className="text-right">
        <div className="text-lg font-semibold">{journey.arrival_at && time(journey.arrival_at)}</div>
        <div className="text-xs text-gray-500">{journey.destination}</div>
      </div>
    </div>
  );
}
