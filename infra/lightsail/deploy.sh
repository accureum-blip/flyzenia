#!/usr/bin/env bash
# Runs on the server (the pipeline calls it over SSH): bash deploy.sh <git-sha> <image-owner>
# Pulls that version's images, restarts what changed, waits for the API to be ready and goes back to the
# previous version if it is not.
set -euo pipefail

TAG=${1:?usage: deploy.sh <tag> <image-owner>}
IMAGE_OWNER=${2:?usage: deploy.sh <tag> <image-owner>}
cd /opt/flyzenia

for f in env/api.env env/web.env env/edge.env; do
  [ -f "$f" ] || { echo "Missing $f: run bootstrap.sh first" >&2; exit 1; }
done
# Template placeholders look like <domain>; a filled address such as <bookings@example.com> is fine.
PLACEHOLDER='^[A-Z_]+=.*<[^<>@]+>'
if grep -qE "$PLACEHOLDER" env/*.env; then
  echo "Fill these values first:" >&2
  grep -E "$PLACEHOLDER" env/*.env | cut -d= -f1 >&2
  exit 1
fi

PREVIOUS=$(cat .deployed-tag 2>/dev/null || true)
PROFILES=""
grep -q '^DOCUMENT_SCANNER=clamd' env/api.env && PROFILES="--profile scanner"

up() {
  export TAG="$1" IMAGE_OWNER
  docker compose $PROFILES pull --quiet
  docker compose $PROFILES up -d --remove-orphans
}

healthy() {
  for _ in $(seq 1 40); do
    if [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q api)" 2>/dev/null)" = healthy ]; then
      return 0
    fi
    sleep 5
  done
  return 1
}

up "$TAG"
if healthy; then
  echo "$TAG" > .deployed-tag
  docker image prune -af --filter "until=168h" >/dev/null || true
  echo "Deployed $TAG"
else
  echo "API not ready on $TAG" >&2
  docker compose logs --tail 80 api >&2 || true
  if [ -n "$PREVIOUS" ]; then
    echo "Going back to $PREVIOUS" >&2
    up "$PREVIOUS"
  fi
  exit 1
fi
