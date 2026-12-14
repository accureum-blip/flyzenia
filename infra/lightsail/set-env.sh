#!/usr/bin/env bash
# Sets one value in the server's env files without showing it on screen or keeping it in shell history.
#   ssh -t ubuntu@<ip> bash /opt/flyzenia/set-env.sh SUPABASE_SECRET_KEY
# The value is asked for (hidden) and written to every env/*.env file that has that key.
# DATABASE_URL may be pasted as Supabase shows it (postgresql://...); the asyncpg driver is added.
set -euo pipefail
KEY=${1:?usage: set-env.sh KEY}
cd /opt/flyzenia/env
files=$(grep -l "^${KEY}=" ./*.env || true)
[ -n "$files" ] || { echo "No $KEY in env/*.env" >&2; exit 1; }
read -rsp "$KEY: " VALUE; echo
[ -n "$VALUE" ] || { echo "Nothing entered; unchanged." >&2; exit 1; }
if [ "$KEY" = DATABASE_URL ]; then
  VALUE=${VALUE/#postgresql:\/\//postgresql+asyncpg:\/\/}
  VALUE=${VALUE/#postgres:\/\//postgresql+asyncpg:\/\/}
  case "$VALUE" in *"[YOUR-PASSWORD]"*) echo "Replace [YOUR-PASSWORD] with the database password." >&2; exit 1;; esac
  case "$VALUE" in postgresql+asyncpg://*@*) ;; *)
    echo "That is not a database connection string. In Supabase: Connect > Session pooler," >&2
    echo "it starts with postgresql://postgres.<project-ref>:..." >&2; exit 1;; esac
fi
for f in $files; do
  KEY="$KEY" VALUE="$VALUE" awk 'BEGIN{k=ENVIRON["KEY"]"="} index($0,k)==1{print k ENVIRON["VALUE"]; next} {print}' "$f" > "$f.new"
  chmod 600 "$f.new"
  mv "$f.new" "$f"
  echo "Set $KEY in env/${f#./}"
done
