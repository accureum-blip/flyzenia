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
  const stops = journey.segments.length - 1;
  return (
    <div className="grid grid-cols-[5.5rem_1fr_5.5rem] items-center gap-3 sm:grid-cols-[7rem_1fr_7rem] sm:gap-5">
      <div>
        <div className="text-xl font-semibold tabular-nums text-slate-900">{journey.departure_at && time(journey.departure_at)}</div>
        <div className="text-xs text-slate-500">
          <span className="font-semibold text-slate-700">{journey.origin}</span> · {journey.departure_at && day(journey.departure_at)}
        </div>
      </div>
      <div className="flex flex-col items-center gap-1 text-xs text-slate-500">
        <span>{journey.duration_minutes ? duration(journey.duration_minutes) : ""}</span>
        <span className="relative flex w-full items-center">
          <span className="h-2 w-2 rounded-full border-2 border-brand bg-white" />
          <span className="h-px flex-1 bg-gradient-to-r from-brand/60 via-slate-300 to-brand/60" />
          {stops > 0 && <span className="absolute left-1/2 h-2 w-2 -translate-x-1/2 rounded-full bg-amber-400 ring-2 ring-white" />}
          <svg viewBox="0 0 24 24" className="h-4 w-4 rotate-90 text-brand" fill="currentColor" aria-hidden>
            <path d="M21 15.5v-2l-8-5V3.5a1.5 1.5 0 00-3 0V8.5l-8 5v2l8-2.5V18l-2 1.5V21l3.5-1 3.5 1v-1.5L13 18v-5z" />
          </svg>
        </span>
        <span className="text-center">
          {seg ? `${seg.carrier_name} · ${seg.flight_number}` : ""}
          <span className={stops > 0 ? "font-medium text-amber-600" : "font-medium text-emerald-600"}>
            {stops > 0 ? ` · ${stops} stop${stops > 1 ? "s" : ""}` : " · Direct"}
          </span>
        </span>
      </div>
      <div className="text-right">
        <div className="text-xl font-semibold tabular-nums text-slate-900">{journey.arrival_at && time(journey.arrival_at)}</div>
        <div className="text-xs font-semibold text-slate-700">{journey.destination}</div>
      </div>
    </div>
  );
}
