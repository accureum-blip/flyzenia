-- =============================================================================
-- Phase 1 / Phase 2 follow-ups.
-- =============================================================================

-- One-time sign-in links (invitations) are removed from the outbox once an email has left; scrub the rows
-- delivered before that rule existed.
update public.notifications_outbox
   set payload = payload || jsonb_build_object('link', '[one-time link removed after delivery]')
 where status in ('sent', 'failed')
   and (payload->>'link' like '%token_hash=%' or payload->>'link' like '%token=%');

-- Partner documents are scanned for malware on upload; infected files are refused and never stored.
alter table public.partner_documents
  add column scan_status text not null default 'not_scanned' check (scan_status in ('clean', 'not_scanned')),
  add column scan_engine text,
  add column scanned_at  timestamptz;

-- Inviting someone who already has an account (e.g. a customer) links that account once they accept.
alter table public.b2b_partner_invitations
  add column existing_account boolean not null default false,
  drop constraint b2b_partner_invitations_status_check,
  add constraint b2b_partner_invitations_status_check check (status in ('pending', 'accepted', 'revoked', 'declined'));

-- Guest checkout: a guest (anonymous session) who later adds an email, password and name keeps the same user,
-- so the profile follows the new email, and picks up the name if it had none.
create or replace function app.sync_auth_email()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  update public.user_profiles
     set email = new.email,
         full_name = coalesce(full_name, nullif(new.raw_user_meta_data ->> 'full_name', ''))
   where id = new.id
     and (email is distinct from new.email
          or (full_name is null and nullif(new.raw_user_meta_data ->> 'full_name', '') is not null));
  return new;
end $$;

create trigger on_auth_user_email_changed
  after update of email, raw_user_meta_data on auth.users
  for each row execute function app.sync_auth_email();
