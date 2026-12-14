import { serverApi } from "@flyzenia/web-core/server";
import Link from "next/link";
import { Suspense } from "react";
import { AccountShell } from "@/components/account-shell";
import { ReplyForm } from "../forms";
import { REQUEST_STATUS } from "@/lib/requests";

export default function RequestPage({ params }: PageProps<"/account/requests/[id]">) {
  return (
    <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
      <Request params={params} />
    </Suspense>
  );
}

async function Request({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const api = await serverApi({ storefront: true });
  const { data: t } = await api.GET("/v1/support/tickets/{ticket_id}", { params: { path: { ticket_id: id } } });
  return (
    <AccountShell active="/account/requests" next={`/account/requests/${id}`}>
      <Link href="/account/requests" className="text-sm text-slate-500 hover:text-brand">← Help requests</Link>
      {!t ? <p className="text-slate-600">This request was not found.</p> : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h1 className="text-2xl font-semibold text-slate-900">{t.subject}</h1>
              <p className="text-sm text-slate-500">
                <span className="font-mono">{t.reference}</span>
                {t.booking && <> · <Link href={`/trips/${t.booking.id}`} className="text-brand hover:underline">booking {t.booking.reference}</Link></>}
              </p>
            </div>
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${(REQUEST_STATUS[t.status] ?? ["", "bg-slate-100"])[1]}`}>
              {(REQUEST_STATUS[t.status] ?? [t.status])[0]}
            </span>
          </div>
          <ol className="flex flex-col gap-3">
            {t.messages.filter((m) => !m.is_internal).map((m) => {
              const mine = m.author_kind === "requester";
              return (
                <li key={m.id} className={`max-w-[85%] rounded-2xl p-4 text-sm ${mine ? "self-end bg-brand text-white" : "self-start bg-white shadow-sm"}`}>
                  <div className={`mb-1 text-xs ${mine ? "text-white/70" : "text-slate-500"}`}>
                    {mine ? "You" : (m.author_name ?? "Support team")} · {new Date(m.created_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" })}
                  </div>
                  <p className="whitespace-pre-line">{m.body}</p>
                </li>
              );
            })}
          </ol>
          {t.can_reply ? <ReplyForm ticketId={t.id} /> : <p className="text-sm text-slate-500">This request is closed. Open a new one if you need more help.</p>}
        </>
      )}
    </AccountShell>
  );
}
