import { FindBookingForm } from "./find-form";

export default function FindBookingPage() {
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Find my booking</h1>
        <p className="mt-1 text-slate-600">Booked as a guest, or on another device? Enter your booking reference and the email address you booked with.</p>
      </div>
      <FindBookingForm />
    </>
  );
}
