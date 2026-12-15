#!/bin/sh
# Restore drill (ADR-0033): prove that a backup from scripts/backup.sh can be restored.
#
#   sh scripts/restore-drill.sh /srv/backups/bag/bag-backup-20261215T020000Z
#
# Checks the checksums, restores dump and storage archive into a disposable Compose
# project (own name, ports and volumes; the real Bag is never touched), runs `bag migrate`
# and a full `bag fsck`, compares the row counts with counts.json and downloads three
# random originals through the API, comparing their SHA-256. Everything is removed at the
# end. Exit 0 means the backup is usable.
# DRILL_API_IMAGE: image for API and CLI (default bag-api:local, as built by Compose).
# DRILL_PROJECT, DRILL_API_PORT, DRILL_PG_PORT: names and loopback ports of the drill.
set -eu

[ $# -eq 1 ] || { echo "usage: $0 <backup-directory>"; exit 2; }
BACKUP=$(cd "$1" && pwd)
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PROJECT=${DRILL_PROJECT:-bag-restore-drill}
IMAGE=${DRILL_API_IMAGE:-bag-api:local}
API_PORT=${DRILL_API_PORT:-28000}
PG_PORT=${DRILL_PG_PORT:-25432}
WORK=$(mktemp -d)
ENV_FILE="$WORK/drill.env"
OVERRIDE="$WORK/drill.override.yaml"
COMPOSE="docker compose -p $PROJECT --env-file $ENV_FILE -f $ROOT/deploy/compose/compose.yaml -f $OVERRIDE"

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "--- restore drill FAILED; recent API logs:"
    $COMPOSE logs --no-log-prefix --tail 20 bag-api 2>/dev/null || true
  fi
  $COMPOSE down -v --remove-orphans > /dev/null 2>&1 || true
  rm -rf "$WORK"
  exit "$status"
}
trap cleanup EXIT INT TERM

for file in bag.dump bag-storage.tar counts.json SHA256SUMS; do
  [ -f "$BACKUP/$file" ] || { echo "$BACKUP/$file is missing"; exit 1; }
done
echo "--- checksums"
(cd "$BACKUP" && sha256sum --quiet -c SHA256SUMS)
docker image inspect "$IMAGE" > /dev/null 2>&1 \
  || { echo "image $IMAGE not found; build it first or set DRILL_API_IMAGE"; exit 1; }

cat > "$ENV_FILE" <<EOF
POSTGRES_USER=bag
POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')
POSTGRES_DB=bag
BAG_POSTGRES_PORT=$PG_PORT
BAG_API_PORT=$API_PORT
BAG_COOKIE_SECURE=false
BAG_FETCH_URLS=false
BAG_MAINTENANCE_INTERVAL_HOURS=0
EOF
cat > "$OVERRIDE" <<EOF
services:
  bag-api:
    image: $IMAGE
    pull_policy: never
  bag-worker:
    image: $IMAGE
    pull_policy: never
EOF
sql() { $COMPOSE exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atq "$@"' psql "$@"; }

echo "--- restore database and storage into the disposable project $PROJECT"
$COMPOSE up -d --wait postgres > /dev/null 2>&1
$COMPOSE exec -T postgres sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --exit-on-error' \
  < "$BACKUP/bag.dump"
$COMPOSE run --rm --no-deps -T bag-api tar -C /data/storage -xf - < "$BACKUP/bag-storage.tar"
$COMPOSE run --rm -T bag-api bag migrate > /dev/null

echo "--- row counts"
sql < "$ROOT/scripts/backup-counts.sql" > "$WORK/counts.json"
python3 - "$BACKUP/counts.json" "$WORK/counts.json" <<'PY'
import json, sys
before, after = (json.load(open(path)) for path in sys.argv[1:3])
schema = before.pop("schema"), after.pop("schema")
differ = {k: (before.get(k), after.get(k)) for k in before.keys() | after.keys()
          if before.get(k) != after.get(k)}
if differ:
    sys.exit(f"counts differ (backup, restored): {differ}")
print(f"    {before['item']} items, {before['objects']} objects, schema {schema[0]} -> {schema[1]}")
PY

echo "--- full integrity check"
set +e
$COMPOSE run --rm -T bag-api bag fsck --sample 1 > "$WORK/fsck.txt" 2>&1
FSCK=$?
set -e
sed 's/^/    /' "$WORK/fsck.txt"
# Warnings (old unreferenced objects, stuck runs) do not make a backup unusable.
[ "$FSCK" -le 1 ] || { echo "fsck exit code $FSCK"; exit 1; }

echo "--- download three random originals through the API"
SAMPLE=$(sql -c "SELECT b.item_id || ' ' || b.sha256 || ' ' || i.owner_id FROM blob b
  JOIN item i ON (i.owner_id = b.owner_id AND i.id = b.item_id)
  WHERE b.role = 'original' AND i.deleted_at IS NULL ORDER BY random() LIMIT 3")
if [ -z "$SAMPLE" ]; then
  echo "    no stored originals in this backup; skipped"
else
  $COMPOSE up -d --wait bag-api > /dev/null 2>&1
  echo "$SAMPLE" | while read -r item digest owner; do
    token=$($COMPOSE run --rm -T bag-api bag token create --name restore-drill --owner "$owner" \
      | python3 -c 'import json, sys; print(json.load(sys.stdin)["token"])')
    curl --fail -sS "http://127.0.0.1:$API_PORT/api/v1/items/$item/content" \
      -H "Authorization: Bearer $token" -o "$WORK/original"
    [ "$(sha256sum < "$WORK/original" | cut -d' ' -f1)" = "$digest" ] \
      || { echo "original of $item does not match its SHA-256"; exit 1; }
    echo "    $item ok"
  done
fi
echo "restore drill passed: $BACKUP"
