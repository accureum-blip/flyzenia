-- Custom domains are approved by the platform before the agency is shown the DNS records (Agency CRM).
-- requested -> (approved) pending -> verified / failed; requested -> rejected (with the reason shown to the agency).
alter table public.tenant_domains drop constraint tenant_domains_status_check;
alter table public.tenant_domains
  add constraint tenant_domains_status_check
    check (status in ('requested', 'rejected', 'pending', 'verified', 'failed')),
  add column reviewed_by   uuid references public.user_profiles(id),
  add column reviewed_at   timestamptz,
  add column review_note   text check (char_length(review_note) <= 500),
  add constraint tenant_domains_rejected_reason check (status <> 'rejected' or review_note is not null);

create index tenant_domains_requested on public.tenant_domains (created_at) where status = 'requested';
