import { serverApi } from "@flyzenia/web-core/server";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { AddTravellerForm, RemoveTravellerButton } from "./forms";

export default function TravellersPage() {
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Travellers</h1>
        <p className="mt-1 text-slate-600">People you book for. Pick them at checkout instead of typing their details again.</p>
      </div>
      <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
        <Travellers />
      </Suspense>
    </>
  );
}

async function Travellers() {
  const api = await serverApi({ storefront: true });
  const { data, response } = await api.GET("/v1/me/travellers");
  if (response.status === 401) redirect("/login?next=/travellers");
  const list = data ?? [];
  return (
    <>
      {list.length === 0 ? (
        <p className="text-slate-600">No saved travellers yet. Add one below, or tick &ldquo;save for next time&rdquo; when you book.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {list.map((t) => {
            const name = `${t.given_name} ${t.family_name}`;
            return (
              <li key={t.id} className="flex items-center justify-between gap-4 card p-4">
                <div>
                  <div className="font-semibold">{t.title ? `${t.title[0].toUpperCase()}${t.title.slice(1)} ` : ""}{name}</div>
                  <div className="text-sm text-slate-500">
                    {[
                      t.date_of_birth && `Born ${new Date(t.date_of_birth).toLocaleDateString("en-GB", { timeZone: "UTC" })}`,
                      t.nationality,
                      t.document_number_masked && `Passport ${t.document_number_masked}`,
                      t.document_expiry && `expires ${new Date(t.document_expiry).toLocaleDateString("en-GB", { timeZone: "UTC" })}`,
                    ].filter(Boolean).join(" · ") || "No travel document saved"}
                  </div>
                </div>
                <RemoveTravellerButton id={t.id} name={name} />
              </li>
            );
          })}
        </ul>
      )}
      <AddTravellerForm />
      <p className="text-xs text-slate-500">Passport numbers are stored encrypted; only the last four characters are ever shown.</p>
    </>
  );
}
