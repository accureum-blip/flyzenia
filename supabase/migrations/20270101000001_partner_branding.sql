-- Partner branding: an agency's own name, logo, colour and contact details on its customers' documents and emails
-- and in the partner portal. Agencies a distributor created brand themselves only when the distributor allows it
-- (b2b_partner_relationships.allow_own_branding); otherwise they show the nearest upstream brand.

alter table public.b2b_partner_relationships
  add column allow_own_branding boolean not null default false;
comment on column public.b2b_partner_relationships.allow_own_branding is
  'The parent lets this partner put its own brand on documents, emails and the portal.';

create table public.b2b_partner_branding (
  partner_id     uuid primary key references public.b2b_partners(id) on delete cascade,
  display_name   text not null check (char_length(display_name) between 2 and 120),
  logo_path      text check (char_length(logo_path) <= 300),          -- object in the public 'branding' bucket
  primary_color  text not null default '#0f172a' check (primary_color ~ '^#[0-9a-f]{6}$'),
  support_email  text check (support_email is null or char_length(support_email) <= 254),
  support_phone  text check (support_phone is null or char_length(support_phone) <= 40),
  footer_text    text check (footer_text is null or char_length(footer_text) <= 300),
  updated_by     uuid references public.user_profiles(id),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);
create trigger b2b_partner_branding_updated_at before update on public.b2b_partner_branding
  for each row execute function app.set_updated_at();

alter table public.b2b_partner_branding enable row level security;
-- Written only by the API. Readable by staff and by the partner's own managers.
create policy b2b_partner_branding_read on public.b2b_partner_branding for select to authenticated
  using ((select app.has_permission('partners.read'))
         or app.has_permission('organisation.manage', 'partner', partner_id));
