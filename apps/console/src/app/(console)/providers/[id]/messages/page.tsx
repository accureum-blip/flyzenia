import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { ActionForm, Submit } from "@/components/action-form";
import { ackMessages } from "../../actions";

export default function SupplierMessagesPage({ params }: PageProps<"/providers/[id]/messages">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link href="/providers" className="text-sm font-medium text-indigo-600 hover:underline">← API connections</Link>
        <h1 className="mt-1 text-2xl font-semibold">Supplier messages</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Unread schedule changes, time-limit changes and comments from the supplier (up to 100 at a time). Review the
          affected booking, contact the traveller if needed, then mark the messages as read.
        </p>
      </div>
      <Suspense fallback={<p className="text-slate-400">Loading from the supplier…</p>}>
        <Messages params={params} />
      </Suspense>
    </div>
  );
}

const TYPE_TONE: Record<string, string> = {
  ScheduleChange: "bg-amber-50 text-amber-800 ring-amber-200",
  TimeLimitChange: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  Comment: "bg-slate-100 text-slate-600 ring-slate-200",
};

async function Messages({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi();
  const { data, error } = await api.GET("/v1/admin/providers/{provider_id}/messages", {
    params: { path: { provider_id: id } },
  });
  if (error || !data) {
    const detail = (error as { detail?: string } | undefined)?.detail;
    return <p className="text-sm text-red-600">{detail ?? "Could not load messages from the supplier."}</p>;
  }
  if (data.length === 0) return <p className="text-sm text-slate-500">No unread messages.</p>;
  return (
    <ActionForm action={ackMessages} className="flex flex-col gap-3">
      <input type="hidden" name="provider_id" value={id} />
      {data.map((m) => (
        <label key={m.id} className="flex gap-3 rounded-xl border bg-white p-4 text-sm shadow-xs">
          <input type="checkbox" name="message_id" value={m.id} defaultChecked className="mt-1" />
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${TYPE_TONE[m.type] ?? TYPE_TONE.Comment}`}>{m.type}</span>
              <span className="text-xs text-slate-500">{m.date.replace("T", " ").slice(0, 16)}</span>
              <span className="text-xs text-slate-500">supplier order {m.supplier_order_id}</span>
              {m.booking_id
                ? <Link href={`/bookings/${m.booking_id}`} className="font-mono text-xs font-medium text-indigo-600 hover:underline">{m.booking_reference}</Link>
                : <span className="text-xs text-amber-700">no matching booking</span>}
            </div>
            {(m.old_segments.length > 0 || m.new_segments.length > 0) && (
              <div className="grid gap-2 text-xs sm:grid-cols-2">
                <Segments title="Was" items={m.old_segments} />
                <Segments title="Now" items={m.new_segments} />
              </div>
            )}
            <p className="whitespace-pre-wrap text-xs text-slate-600">{m.comment}</p>
          </div>
        </label>
      ))}
      <div><Submit>Mark selected as read</Submit></div>
    </ActionForm>
  );
}

function Segments({ title, items }: { title: string; items: Record<string, string>[] }) {
  return (
    <div className="rounded-lg bg-slate-50 p-2">
      <div className="mb-1 font-semibold text-slate-500">{title}</div>
      {items.length === 0 ? <div className="text-slate-400">—</div> : items.map((s, i) => (
        <div key={i} className="font-mono">
          {s.flight} {s.from}→{s.to} {s.departure}–{s.arrival.slice(-5)} {s.status && <span className="text-red-600">{s.status}</span>}
        </div>
      ))}
    </div>
  );
}
