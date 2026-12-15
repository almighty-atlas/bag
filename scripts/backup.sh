#!/bin/sh
# Back up a running Bag (ADR-0033): database dump plus storage archive, taken together
# while API and worker are stopped, with row counts and checksums for the restore drill.
#
#   sh scripts/backup.sh /srv/backups/bag
#
# writes /srv/backups/bag/bag-backup-<UTC timestamp>/ with bag.dump, bag-storage.tar,
# counts.json and SHA256SUMS, and restarts API and worker even if a step fails. Nothing is
# ever deleted; prune old backups and copy them off the machine yourself (e.g. restic).
# BAG_COMPOSE overrides the Compose command, default:
#   docker compose --env-file .env -f deploy/compose/compose.yaml
# Run it from the repository root on the server. It prints no secrets.
set -eu

[ $# -eq 1 ] || { echo "usage: $0 <backup-root>"; exit 2; }
ROOT=$(cd "$(dirname "$0")/.." && pwd)
COMPOSE=${BAG_COMPOSE:-docker compose --env-file .env -f $ROOT/deploy/compose/compose.yaml}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
TARGET="$1/bag-backup-$STAMP"
[ ! -e "$TARGET" ] || { echo "$TARGET already exists"; exit 1; }
mkdir -p "$TARGET"
# The backup holds the whole Bag: readable only by its owner.
chmod 700 "$TARGET"

STOPPED=0
restart() {
  status=$?
  if [ "$STOPPED" = 1 ]; then
    $COMPOSE start bag-api bag-worker > /dev/null 2>&1 \
      || echo "WARNING: could not restart bag-api and bag-worker; start them by hand"
  fi
  [ "$status" -eq 0 ] || echo "backup FAILED; $TARGET is incomplete, do not rely on it"
  exit "$status"
}
trap restart EXIT INT TERM

echo "--- stopping API and worker (captures fail with an error until they are back)"
$COMPOSE stop bag-api bag-worker > /dev/null 2>&1
STOPPED=1

echo "--- database dump"
$COMPOSE exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > "$TARGET/bag.dump"
$COMPOSE exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atq' \
  < "$ROOT/scripts/backup-counts.sql" > "$TARGET/counts.json"

echo "--- storage archive"
$COMPOSE run --rm --no-deps -T bag-api tar -C /data/storage -cf - . > "$TARGET/bag-storage.tar"

$COMPOSE start bag-api bag-worker > /dev/null 2>&1
STOPPED=0
echo "--- API and worker started again"

(cd "$TARGET" && sha256sum bag.dump bag-storage.tar counts.json > SHA256SUMS && sync)
echo "backup written: $TARGET"
echo "$TARGET" > "$1/LATEST"
