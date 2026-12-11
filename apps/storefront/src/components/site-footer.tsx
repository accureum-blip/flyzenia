import { currentTenant } from "@/lib/tenant";

export async function SiteFooter() {
  const tenant = await currentTenant();
  if (!tenant) return null;
  const b = tenant.branding;
  return (
    <footer className="border-t bg-white px-8 py-6 text-sm text-gray-600">
      <div className="mx-auto flex max-w-5xl flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <span className="font-medium text-gray-800">{b.display_name}</span>
          {b.footer_text && <span className="whitespace-pre-line">{b.footer_text}</span>}
        </div>
        <div className="flex flex-col gap-1 text-right">
          {b.support_email && <a href={`mailto:${b.support_email}`} className="text-brand">{b.support_email}</a>}
          {b.support_phone && <span>{b.support_phone}</span>}
          <span className="flex gap-3">
            {b.terms_url && <a href={b.terms_url} className="underline" rel="noreferrer">Terms</a>}
            {b.privacy_url && <a href={b.privacy_url} className="underline" rel="noreferrer">Privacy</a>}
          </span>
        </div>
      </div>
    </footer>
  );
}
