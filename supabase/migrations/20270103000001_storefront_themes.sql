-- Website themes (Agency CRM): a library the platform curates, which themes each agency may use, and the one it
-- uses. A theme is a homepage layout plus a style (fonts, corners, page background, header, suggested colours).
-- The agency's own logo, colours and text stay when it switches theme.
create table public.storefront_themes (
  id           uuid primary key default gen_random_uuid(),
  code         text not null unique check (code ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
  name         text not null check (char_length(name) between 2 and 60),
  description  text check (char_length(description) <= 300),
  layout       text not null check (layout in ('horizon', 'split', 'spotlight', 'minimal', 'magazine')),
  style        jsonb not null check (jsonb_typeof(style) = 'object'),
  builtin      boolean not null default false,
  based_on     uuid references public.storefront_themes(id),
  status       text not null default 'active' check (status in ('active', 'retired')),
  sort         int not null default 100,
  created_by   uuid references public.user_profiles(id),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create trigger storefront_themes_updated_at before update on public.storefront_themes
  for each row execute function app.set_updated_at();

create table public.tenant_theme_access (
  tenant_id   uuid not null references public.tenants(id) on delete cascade,
  theme_id    uuid not null references public.storefront_themes(id) on delete cascade,
  granted_by  uuid references public.user_profiles(id),
  created_at  timestamptz not null default now(),
  primary key (tenant_id, theme_id)
);
create index tenant_theme_access_theme on public.tenant_theme_access (theme_id);

alter table public.tenant_branding add column theme_id uuid references public.storefront_themes(id);

alter table public.storefront_themes enable row level security;
alter table public.tenant_theme_access enable row level security;
grant select on public.storefront_themes, public.tenant_theme_access to authenticated;
create policy storefront_themes_read on public.storefront_themes for select to authenticated using (true);
create policy tenant_theme_access_read on public.tenant_theme_access for select to authenticated
  using ((select app.has_permission('tenants.read')) or app.has_permission('whitelabel.manage', 'tenant', tenant_id));

-- The built-in library: five layouts, each in several styles.
insert into public.storefront_themes (code, name, description, layout, style, builtin, sort) values
  ('horizon-classic',   'Horizon Classic',   'Full-width colour band with the search card overlapping it.', 'horizon',
   '{"primary":"#0369a1","accent":"#f59e0b","font":"sans","radius":"soft","surface":"light","header":"light"}', true, 1),
  ('horizon-sunset',    'Horizon Sunset',    'Warm band, rounded type and soft cards.', 'horizon',
   '{"primary":"#c2410c","accent":"#facc15","font":"rounded","radius":"round","surface":"warm","header":"light"}', true, 2),
  ('horizon-emerald',   'Horizon Emerald',   'Green band under a coloured header.', 'horizon',
   '{"primary":"#047857","accent":"#f97316","font":"sans","radius":"soft","surface":"cool","header":"brand"}', true, 3),
  ('horizon-royal',     'Horizon Royal',     'Indigo and pink with geometric type.', 'horizon',
   '{"primary":"#4338ca","accent":"#ec4899","font":"geometric","radius":"round","surface":"light","header":"brand"}', true, 4),
  ('horizon-noir',      'Horizon Noir',      'Black and gold, serif headings, square corners.', 'horizon',
   '{"primary":"#111827","accent":"#eab308","font":"serif","radius":"sharp","surface":"light","header":"dark"}', true, 5),
  ('split-coast',       'Split Coast',       'Message on the left, search on the right.', 'split',
   '{"primary":"#0e7490","accent":"#f59e0b","font":"sans","radius":"soft","surface":"light","header":"light"}', true, 6),
  ('split-terracotta',  'Split Terracotta',  'Earthy tones with a classic serif.', 'split',
   '{"primary":"#9a3412","accent":"#0d9488","font":"serif","radius":"soft","surface":"warm","header":"light"}', true, 7),
  ('split-lagoon',      'Split Lagoon',      'Bright turquoise with friendly rounded type.', 'split',
   '{"primary":"#0891b2","accent":"#84cc16","font":"rounded","radius":"round","surface":"cool","header":"brand"}', true, 8),
  ('split-orchid',      'Split Orchid',      'Purple and pink, geometric and airy.', 'split',
   '{"primary":"#7e22ce","accent":"#f472b6","font":"geometric","radius":"round","surface":"light","header":"light"}', true, 9),
  ('split-slate',       'Split Slate',       'Business-like slate with condensed type.', 'split',
   '{"primary":"#334155","accent":"#0ea5e9","font":"condensed","radius":"sharp","surface":"cool","header":"dark"}', true, 10),
  ('spotlight-midnight','Spotlight Midnight','Centred search on a deep night-blue stage.', 'spotlight',
   '{"primary":"#1e3a8a","accent":"#fbbf24","font":"geometric","radius":"soft","surface":"light","header":"dark"}', true, 11),
  ('spotlight-aurora',  'Spotlight Aurora',  'Teal stage with violet highlights.', 'spotlight',
   '{"primary":"#0f766e","accent":"#c084fc","font":"sans","radius":"round","surface":"cool","header":"brand"}', true, 12),
  ('spotlight-ruby',    'Spotlight Ruby',    'Rich red with an elegant serif.', 'spotlight',
   '{"primary":"#9f1239","accent":"#fcd34d","font":"serif","radius":"soft","surface":"warm","header":"light"}', true, 13),
  ('spotlight-ocean',   'Spotlight Ocean',   'Ocean blue with mint, rounded and playful.', 'spotlight',
   '{"primary":"#075985","accent":"#34d399","font":"rounded","radius":"round","surface":"light","header":"brand"}', true, 14),
  ('spotlight-graphite','Spotlight Graphite','Graphite and coral, sharp and modern.', 'spotlight',
   '{"primary":"#27272a","accent":"#f43f5e","font":"condensed","radius":"sharp","surface":"light","header":"dark"}', true, 15),
  ('minimal-paper',     'Minimal Paper',     'No banner: editorial serif on warm paper.', 'minimal',
   '{"primary":"#111827","accent":"#2563eb","font":"serif","radius":"sharp","surface":"warm","header":"light"}', true, 16),
  ('minimal-mint',      'Minimal Mint',      'Clean white page with fresh green.', 'minimal',
   '{"primary":"#059669","accent":"#0ea5e9","font":"sans","radius":"soft","surface":"light","header":"light"}', true, 17),
  ('minimal-sand',      'Minimal Sand',      'Sand and teal with geometric type.', 'minimal',
   '{"primary":"#92400e","accent":"#0f766e","font":"geometric","radius":"soft","surface":"warm","header":"light"}', true, 18),
  ('minimal-sky',       'Minimal Sky',       'Light sky blue, rounded and friendly.', 'minimal',
   '{"primary":"#0284c7","accent":"#f97316","font":"rounded","radius":"round","surface":"cool","header":"light"}', true, 19),
  ('minimal-mono',      'Minimal Mono',      'Black and white with a single red accent.', 'minimal',
   '{"primary":"#000000","accent":"#ef4444","font":"condensed","radius":"sharp","surface":"light","header":"dark"}', true, 20),
  ('magazine-voyage',   'Magazine Voyage',   'Big banner plus destination tiles to inspire.', 'magazine',
   '{"primary":"#1d4ed8","accent":"#f59e0b","font":"serif","radius":"soft","surface":"light","header":"brand"}', true, 21),
  ('magazine-safari',   'Magazine Safari',   'Ochre and olive, adventurous.', 'magazine',
   '{"primary":"#854d0e","accent":"#65a30d","font":"geometric","radius":"soft","surface":"warm","header":"dark"}', true, 22),
  ('magazine-tropic',   'Magazine Tropic',   'Teal and coral, holiday mood.', 'magazine',
   '{"primary":"#0d9488","accent":"#fb7185","font":"rounded","radius":"round","surface":"cool","header":"light"}', true, 23),
  ('magazine-alpine',   'Magazine Alpine',   'Night blue and ice, crisp condensed type.', 'magazine',
   '{"primary":"#0f172a","accent":"#22d3ee","font":"condensed","radius":"sharp","surface":"cool","header":"dark"}', true, 24);

-- Existing brands (and the main website) may use every theme and keep today's look.
insert into public.tenant_theme_access (tenant_id, theme_id)
select t.id, th.id from public.tenants t cross join public.storefront_themes th;
update public.tenant_branding
   set theme_id = (select id from public.storefront_themes where code = 'horizon-classic');
