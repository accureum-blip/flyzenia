-- =============================================================================
-- Multiple flight API connections (XML.Agency and future adapters)
--
-- * flight_api_providers gains non-secret connection settings (endpoint, login,
--   currency...) and the active environment (test / production).
-- * provider_credentials can now hold the secrets themselves, encrypted by the
--   API with the application key (Fernet), as an alternative to a reference to
--   an external secrets manager (`env:NAME`). The ciphertext is never readable
--   through PostgREST: only the backend (service role) selects it.
-- * bookings keep the supplier's own ids (order id, guid, price) needed to
--   ticket, cancel and match supplier messages (supplier_meta). Never secrets.
-- =============================================================================

alter table public.flight_api_providers
  add column settings    jsonb not null default '{}'::jsonb,
  add column environment text  not null default 'test' check (environment in ('test', 'production')),
  add column created_by  uuid references public.user_profiles(id);

alter table public.provider_credentials
  alter column secret_ref drop not null,
  add column secret_ciphertext text,
  add column secret_keys       text[] not null default '{}',     -- which secrets are set (for masked display)
  add column updated_by        uuid references public.user_profiles(id),
  add constraint provider_credentials_has_secret check (secret_ref is not null or secret_ciphertext is not null);

-- Column-level: authenticated users with providers.manage may see that credentials exist, never the ciphertext.
revoke select on public.provider_credentials from authenticated;
grant select (id, provider_id, environment, secret_ref, secret_keys, created_at, rotated_at)
  on public.provider_credentials to authenticated;

alter table public.bookings
  add column supplier_meta jsonb not null default '{}'::jsonb;

create index bookings_supplier_order on public.bookings (provider_code, (supplier_meta ->> 'book_id'))
  where supplier_meta ? 'book_id';
