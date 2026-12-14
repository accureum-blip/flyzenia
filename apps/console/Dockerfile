# The console (CRM) web app, Next.js standalone, served under /crm. Build from the repository root (pnpm workspace):
#   docker build -f apps/console/Dockerfile --build-arg NEXT_PUBLIC_SUPABASE_URL=... \
#     --build-arg NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=... .
# The NEXT_PUBLIC_* values are compiled into the browser bundle, so an image belongs to one environment.
FROM node:22-alpine AS base
RUN corepack enable && corepack prepare pnpm@9.15.9 --activate
WORKDIR /repo

FROM base AS build
ARG NEXT_PUBLIC_SUPABASE_URL
ARG NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY
ENV NEXT_PUBLIC_SUPABASE_URL=$NEXT_PUBLIC_SUPABASE_URL \
    NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=$NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY \
    NEXT_TELEMETRY_DISABLED=1
COPY pnpm-lock.yaml pnpm-workspace.yaml package.json ./
COPY packages ./packages
COPY apps/console ./apps/console
RUN pnpm install --frozen-lockfile --filter @flyzenia/console...
RUN pnpm --filter @flyzenia/console build && mkdir -p apps/console/public

FROM node:22-alpine AS run
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN addgroup -S app && adduser -S app -G app
COPY --from=build --chown=app:app /repo/apps/console/.next/standalone ./
COPY --from=build --chown=app:app /repo/apps/console/.next/static ./apps/console/.next/static
COPY --from=build --chown=app:app /repo/apps/console/public ./apps/console/public
USER app
EXPOSE 3000
CMD ["node", "apps/console/server.js"]
