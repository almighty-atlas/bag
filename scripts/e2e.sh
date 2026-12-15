#!/bin/sh
# End-to-end smoke against a disposable Compose stack: API, worker and web proxy.
# Uses its own project name, ports and volumes, and tears everything down on exit.
# With --browser it then runs the Playwright browser tests (apps/web/e2e: Firefox, Chromium
# and WebKit with an iPhone viewport) against the same stack, inside the official Playwright
# image of the version in apps/web/package.json (run `npm ci` in apps/web first).
# With --restart it finally kills the worker mid-job and the API and the database
# mid-capture (SIGKILL), restarts them and proves that every job is resumed through its
# lease, every acknowledged capture survived, retries with the same Idempotency-Key create
# nothing twice and `bag fsck` finds nothing (vision V-08, ADR-0008).
# With --backup it backs the stack up with scripts/backup.sh and restores that backup in a
# second disposable project with scripts/restore-drill.sh (vision V-02, ADR-0033).
# E2E_CA_CERT=/path/to/ca.pem makes the image builds trust an extra CA, for builds behind a
# TLS-intercepting proxy; the results are tagged $PROJECT-api:ca and $PROJECT-web:ca.
# BAG_INSTALL_OCR=false builds the API image without Tesseract (ADR-0040), for builds that
# cannot reach the Debian mirror; nothing in the end-to-end tests depends on OCR.
set -eu

BROWSER=0
RESTART=0
BACKUP=0
for arg in "$@"; do
  case "$arg" in
    --browser) BROWSER=1 ;;
    --restart) RESTART=1 ;;
    --backup) BACKUP=1 ;;
    *) echo "usage: $0 [--browser] [--restart] [--backup]"; exit 2 ;;
  esac
done

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PROJECT=${E2E_PROJECT:-bag-e2e}
ENV_FILE=$(mktemp)
WORK=$(mktemp -d)
API_PORT=${E2E_API_PORT:-18000}
WEB_PORT=${E2E_WEB_PORT:-18080}
PG_PORT=${E2E_PG_PORT:-15432}
WEB="http://127.0.0.1:$WEB_PORT"
COMPOSE="docker compose -p $PROJECT --env-file $ENV_FILE -f $ROOT/deploy/compose/compose.yaml"
PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')
POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "--- e2e failed; recent logs:"
    $COMPOSE logs --no-log-prefix --tail 40 bag-api bag-worker bag-web 2>/dev/null || true
  fi
  if [ "${E2E_KEEP:-0}" = 1 ]; then
    # Leave the stack running for more browser runs; remove it with the printed command.
    echo "--- kept: E2E_BASE_URL=$WEB E2E_USER=e2e E2E_PASSWORD=$PASSWORD"
    echo "--- remove: docker compose -p $PROJECT down -v --remove-orphans"
    rm -rf "$ENV_FILE" "$WORK"
    exit "$status"
  fi
  $COMPOSE down -v --remove-orphans > /dev/null 2>&1 || true
  rm -rf "$ENV_FILE" "$WORK"
  exit "$status"
}
trap cleanup EXIT INT TERM

cat > "$ENV_FILE" <<EOF
POSTGRES_USER=bag
POSTGRES_PASSWORD=$POSTGRES_PASSWORD
POSTGRES_DB=bag
BAG_POSTGRES_PORT=$PG_PORT
BAG_API_PORT=$API_PORT
BAG_WEB_PORT=$WEB_PORT
BAG_COOKIE_SECURE=false
BAG_WORKER_POLL_SECONDS=0.2
BAG_JOB_RETRY_SECONDS=0.5
BAG_FETCH_TIMEOUT_SECONDS=2
BAG_JOB_LEASE_SECONDS=5
EOF

json() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {"d": d}))' "$1"; }
web() { curl --fail-with-body -sS -b "$WORK/jar" -c "$WORK/jar" -H 'X-Bag-Csrf: 1' "$@"; }

if [ -n "${E2E_CA_CERT:-}" ]; then
  # Behind a TLS-intercepting proxy (e.g. a cloud sandbox) the builds' uv and npm downloads
  # fail certificate checks. Derive each base image with the extra CA trusted, hand the
  # derived images to the build as replacements for the FROM images (BuildKit named
  # contexts), and tag the results apart from the normal local images. Dockerfiles and
  # other images stay unchanged. FROM lines may pin a digest (name:tag@sha256:...); the
  # named context then carries the full reference and the derived tag replaces ':/@'.
  [ -r "$E2E_CA_CERT" ] || { echo "E2E_CA_CERT is not a readable file: $E2E_CA_CERT"; exit 1; }
  echo "--- trusting the extra CA in $E2E_CA_CERT for the builds"
  mkdir "$WORK/ca"
  cp "$E2E_CA_CERT" "$WORK/ca/extra-ca.pem"
  cat > "$WORK/ca/Dockerfile" <<'EOF'
ARG BASE
FROM $BASE
COPY extra-ca.pem /etc/ssl/e2e-extra-ca.pem
RUN if [ -f /etc/ssl/certs/ca-certificates.crt ]; then \
      cat /etc/ssl/certs/ca-certificates.crt /etc/ssl/e2e-extra-ca.pem > /etc/ssl/e2e-bundle.pem; \
    else cp /etc/ssl/e2e-extra-ca.pem /etc/ssl/e2e-bundle.pem; fi
ENV SSL_CERT_FILE=/etc/ssl/e2e-bundle.pem NODE_EXTRA_CA_CERTS=/etc/ssl/e2e-extra-ca.pem
EOF
  OVERRIDE="$WORK/ca/compose.override.yaml"
  BASES=$(sed -n 's/^FROM \([^ ]*\).*/\1/p' "$ROOT/deploy/compose/Dockerfile" "$ROOT/deploy/compose/Dockerfile.web" | sort -u)
  contexts() {
    echo "      additional_contexts:"
    for base in $BASES; do echo "        $base: docker-image://$PROJECT-ca/$(echo "$base" | tr ':/@' '___')"; done
  }
  for base in $BASES; do
    docker build -q --build-arg "BASE=$base" -t "$PROJECT-ca/$(echo "$base" | tr ':/@' '___')" "$WORK/ca" > /dev/null
  done
  {
    echo "services:"
    for svc in bag-api bag-worker; do
      echo "  $svc:"; echo "    image: $PROJECT-api:ca"; echo "    build:"; contexts
    done
    echo "  bag-web:"; echo "    image: $PROJECT-web:ca"; echo "    build:"; contexts
  } > "$OVERRIDE"
  COMPOSE="$COMPOSE -f $OVERRIDE"
fi

echo "--- build and start"
$COMPOSE build > "$WORK/build.log" 2>&1 || { tail -30 "$WORK/build.log"; exit 1; }
$COMPOSE up -d --wait postgres > /dev/null 2>&1
$COMPOSE run --rm -T bag-api bag migrate > /dev/null 2>&1
TOKEN=$($COMPOSE run --rm -T bag-api bag init 2>/dev/null | sed -n 's/^API token (shown once): //p')
[ -n "$TOKEN" ] || { echo "init printed no token"; exit 1; }
printf '%s\n' "$PASSWORD" | $COMPOSE run --rm -T bag-api bag password set --username e2e --stdin > /dev/null
$COMPOSE up -d --wait bag-api bag-worker bag-web > /dev/null 2>&1
for _ in $(seq 1 30); do
  curl -sf "http://127.0.0.1:$WEB_PORT/health" > /dev/null && break
  sleep 1
done

echo "--- bearer token works against the API port"
curl --fail-with-body -sS "http://127.0.0.1:$API_PORT/api/v1/items" -H "Authorization: Bearer $TOKEN" > /dev/null

echo "--- login through the web proxy"
web -H 'Content-Type: application/json' "$WEB/api/v1/session" \
  --data "{\"username\":\"e2e\",\"password\":\"$PASSWORD\"}" | json 'd["via"]' | grep -qx session
grep -q bag_session "$WORK/jar"

echo "--- capture text and wait for processing"
ITEM=$(web -H 'Content-Type: application/json' "$WEB/api/v1/capture/text" \
  --data '{"content":"Die Taschen sind voll und wir haben noch nicht alle Bücher aus dem Keller geholt.","user_note":"E2E"}' | json 'd["id"]')
for _ in $(seq 1 60); do
  STATUS=$(web "$WEB/api/v1/items/$ITEM" | json 'd["processing_status"]')
  [ "$STATUS" = ready ] && break
  sleep 0.5
done
[ "$STATUS" = ready ] || { echo "item stuck in $STATUS"; web "$WEB/api/v1/items/$ITEM/processing"; exit 1; }
web "$WEB/api/v1/items/$ITEM" | json 'd["language"]' | grep -qx de
web -G "$WEB/api/v1/search" --data-urlencode 'q=Tasche' | json '[r["id"] for r in d["results"]]' | grep -q "$ITEM"

echo "--- private URLs are skipped, never fetched"
URL=$(web -H 'Content-Type: application/json' "$WEB/api/v1/capture/url" \
  --data '{"url":"http://127.0.0.1:9/private"}' | json 'd["id"]')
for _ in $(seq 1 60); do
  [ "$(web "$WEB/api/v1/items/$URL" | json 'd["processing_status"]')" = ready ] && break
  sleep 0.5
done
web "$WEB/api/v1/items/$URL/processing" | json '[r["status"] for r in d if r["processor"]=="url_fetch"][0]' | grep -qx skipped

echo "--- upload, download and compare a file"
head -c 200000 /dev/urandom > "$WORK/original.bin"
FILE=$(web "$WEB/api/v1/capture/file" -F "file=@$WORK/original.bin" -F 'metadata={"user_note":"binary"}' | json 'd["id"]')
web "$WEB/api/v1/items/$FILE/content" --output "$WORK/downloaded.bin"
cmp "$WORK/original.bin" "$WORK/downloaded.bin"

echo "--- edit, trash, restore"
web -X PATCH -H 'Content-Type: application/json' "$WEB/api/v1/items/$FILE" \
  --data '{"title":"Zufall","tags":["e2e"]}' | json 'd["tags"]' | grep -q e2e
web -X DELETE "$WEB/api/v1/items/$FILE" > /dev/null
web "$WEB/api/v1/items?trashed=true" | json '[r["id"] for r in d["items"]]' | grep -q "$FILE"
web -X POST "$WEB/api/v1/items/$FILE/restore" | json 'd["title"]' | grep -qx Zufall

echo "--- session-only token management and logout"
web "$WEB/api/v1/tokens" | json 'len(d)' | grep -qx 1
curl -sS -o /dev/null -w '%{http_code}' "$WEB/api/v1/tokens" -H "Authorization: Bearer $TOKEN" | grep -qx 403
web -X DELETE "$WEB/api/v1/session" > /dev/null
curl -sS -o /dev/null -w '%{http_code}' -b "$WORK/jar" "$WEB/api/v1/session" | grep -qx 401

echo "--- export round trip inside the container"
$COMPOSE run --rm -T bag-api bag export /tmp/e2e-export | json 'd["items"]' | grep -qx 3

echo "--- bagc, the command-line client, against the running stack"
BAGC_TOKEN=$($COMPOSE run --rm -T bag-api bag token create --name e2e-bagc --scope capture --scope read | json 'd["token"]')
bagc() { BAG_URL="$WEB" BAG_TOKEN="$BAGC_TOKEN" PYTHONPATH="$ROOT/clients/cli/src" python3 -m bagc "$@"; }
bagc whoami | grep -qx 'Scopes: capture, read'
WORD="bagcwort$(date +%s)"
NOTE_ID=$(echo "Notiz $WORD aus dem Terminal" | bagc add --json | json 'd[0]["id"]')
head -c 5000 /dev/urandom > "$WORK/bagc.bin"
BIN_ID=$(bagc add "$WORK/bagc.bin" --note "$WORD" --json | json 'd[0]["id"]')
for _ in $(seq 1 60); do
  bagc find "$WORD" --json | json '" ".join(r["id"] for r in d)' | grep -q "$NOTE_ID" && break
  sleep 0.5
done
bagc find "$WORD" --json | json '" ".join(r["id"] for r in d)' | grep -q "$NOTE_ID"
bagc get "$BIN_ID" -o "$WORK/bagc-copy.bin" 2> /dev/null
cmp "$WORK/bagc.bin" "$WORK/bagc-copy.bin"
bagc get "$NOTE_ID" | grep -qx "Notiz $WORD aus dem Terminal"
# The token may read but not change anything.
curl -sS -o /dev/null -w '%{http_code}' -X DELETE "$WEB/api/v1/items/$NOTE_ID" \
  -H "Authorization: Bearer $BAGC_TOKEN" | grep -qx 403

if [ "$BACKUP" = 1 ]; then
  echo "--- backup of the running stack, then a restore drill in a second project"
  BAG_COMPOSE="$COMPOSE" sh "$ROOT/scripts/backup.sh" "$WORK/backups"
  IMAGE=bag-api:local
  [ -n "${E2E_CA_CERT:-}" ] && IMAGE=$PROJECT-api:ca
  DRILL_API_IMAGE=$IMAGE DRILL_PROJECT=$PROJECT-drill \
    DRILL_API_PORT=${E2E_DRILL_API_PORT:-18100} DRILL_PG_PORT=${E2E_DRILL_PG_PORT:-15532} \
    sh "$ROOT/scripts/restore-drill.sh" "$(cat "$WORK/backups/LATEST")"
  $COMPOSE up -d --wait bag-api bag-worker bag-web > /dev/null 2>&1
fi

if [ "$BROWSER" = 1 ]; then
  echo "--- browser tests (Firefox, Chromium, WebKit as iPhone)"
  VERSION=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["devDependencies"]["@playwright/test"])' "$ROOT/apps/web/package.json")
  # The browser extension is tested in Chromium when it was built (apps/extension: npm run build).
  EXTENSION=""
  if [ -f "$ROOT/apps/extension/dist/manifest.json" ]; then
    EXTENSION="-v $ROOT/apps/extension/dist:/extension:ro -e E2E_EXTENSION=/extension"
  else
    echo "--- (apps/extension/dist missing: extension test skipped)"
  fi
  # shellcheck disable=SC2086
  docker run --rm --network host --ipc host --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e E2E_BASE_URL="$WEB" -e E2E_USER=e2e -e E2E_PASSWORD="$PASSWORD" $EXTENSION \
    -v "$ROOT/apps/web:/work" -w /work "mcr.microsoft.com/playwright:v$VERSION-noble" \
    npx playwright test
fi
if [ "$RESTART" = 1 ]; then
  RW="$WORK/restart"
  mkdir "$RW"
  API="http://127.0.0.1:$API_PORT/api/v1"
  sql() { $COMPOSE exec -T postgres psql -U bag -d bag -Atqc "$1"; }
  keys() { python3 -c 'import sys, uuid; [print(uuid.uuid4()) for _ in range(int(sys.argv[1]))]' "$1"; }
  # One capture with a fixed key; appends "key http_code id" to $RW/$1. Never fails itself.
  send() {
    log=$1 key=$2
    shift 2
    code=$(curl -sS -o "$RW/body" -w '%{http_code}' --max-time 15 -H "Authorization: Bearer $TOKEN" \
      -H "Idempotency-Key: $key" "$@" 2>/dev/null) || code=000
    id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id", "-"))' "$RW/body" 2>/dev/null || echo -)
    echo "$key $code $id" >> "$RW/$log"
  }
  send_text() { send "$1" "$2" -H 'Content-Type: application/json' "$API/capture/text" --data "{\"content\":\"restart $1 $2\"}"; }
  expect() {
    got=$(sql "$2")
    [ "$got" = "$3" ] || { echo "$1: expected $3, got $got"; exit 1; }
  }
  wait_ready() {
    for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:$API_PORT/ready" > /dev/null && return 0; sleep 1; done
    echo "API did not become ready"; return 1
  }
  # Every key: one item. Every key the first pass acknowledged (200/201): that same item.
  check_keys() {
    log=$1 count=$2
    while read -r key code id; do
      case "$code" in 200|201) echo "$key $id" ;; esac
    done < "$RW/$log.first" | sort -u > "$RW/$log.acked"
    : > "$RW/$log.final"
    for key in $(cut -d' ' -f1 "$RW/$log.first" | sort -u); do
      [ "$(sql "SELECT count(*) FROM item WHERE client_capture_id = '$key'")" = 1 ] \
        || { echo "key $key: not exactly one item"; return 1; }
      echo "$key $(sql "SELECT id FROM item WHERE client_capture_id = '$key'")" >> "$RW/$log.final"
    done
    [ "$(wc -l < "$RW/$log.final")" -eq "$count" ] || { echo "$log: expected $count items"; return 1; }
    while read -r key id; do
      grep -qx "$key $id" "$RW/$log.final" || { echo "acknowledged $key ($id) was lost"; return 1; }
    done < "$RW/$log.acked"
    echo "    $count keys, $(wc -l < "$RW/$log.acked") acknowledged before the restart, none lost or doubled"
  }

  echo "--- restart: 20 images and PDFs wait while the worker is down"
  python3 - "$RW" <<'PY'
import struct, sys, zlib
out = sys.argv[1]
def png(path, width, height, shade):
    rows = b"".join(b"\0" + bytes(((shade + y) % 256, 60, (255 - y) % 256)) * width for y in range(height))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))
def pdf(path, text):
    stream = f"BT /F1 12 Tf 10 50 Td (Neustart {text}) Tj ET".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    body, offsets = b"%PDF-1.4\n", []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    body += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    open(path, "wb").write(body)
for i in range(10):
    png(f"{out}/image-{i}.png", 2400, 1600, i * 20)
    pdf(f"{out}/doc-{i}.pdf", f"Dokument{i}")
PY
  $COMPOSE kill -s KILL bag-worker > /dev/null 2>&1
  keys 20 > "$RW/file.keys"
  n=0
  for key in $(cat "$RW/file.keys"); do
    if [ "$n" -lt 10 ]; then f="$RW/image-$n.png"; else f="$RW/doc-$((n - 10)).pdf"; fi
    send file.first "$key" -F "file=@$f" "$API/capture/file"
    n=$((n + 1))
  done
  [ "$(grep -c ' 201 ' "$RW/file.first")" = 20 ] || { cat "$RW/file.first"; exit 1; }

  echo "--- restart: a worker that died mid-job left five running jobs with leases"
  sql "WITH g AS (SELECT id FROM job WHERE status = 'queued' ORDER BY id LIMIT 5 FOR UPDATE)
       UPDATE job SET status = 'running', attempts = job.attempts + 1, worker_id = 'e2e-ghost',
         lease_expires_at = now() + interval '5 seconds', updated_at = now()
       FROM g WHERE job.id = g.id;
       UPDATE processing_run r SET status = 'running', attempts = j.attempts, started_at = now()
       FROM job j WHERE j.worker_id = 'e2e-ghost' AND r.owner_id = j.owner_id
         AND r.item_id = j.item_id AND r.processor = j.processor"
  expect "ghost leases" "SELECT count(*) FROM job WHERE worker_id = 'e2e-ghost' AND status = 'running'" 5

  echo "--- restart: the worker is killed again while it holds a job"
  $COMPOSE up -d bag-worker > /dev/null 2>&1
  KILLED=0
  for _ in $(seq 1 200); do
    if [ "$(sql "SELECT count(*) FROM job WHERE status = 'running' AND worker_id <> 'e2e-ghost'")" != 0 ]; then
      $COMPOSE kill -s KILL bag-worker > /dev/null 2>&1
      KILLED=1
      break
    fi
  done
  if [ "$KILLED" = 1 ]; then
    echo "    killed with $(sql "SELECT count(*) FROM job WHERE status = 'running'") running jobs"
  else
    echo "    the worker never held a job while polled; the five leases above still prove resumption"
  fi

  echo "--- restart: the API is killed in the middle of 30 captures"
  keys 30 > "$RW/api.keys"
  ( for key in $(cat "$RW/api.keys"); do send_text api.first "$key"; done ) &
  LOOP=$!
  sleep 0.3
  $COMPOSE kill -s KILL bag-api > /dev/null 2>&1
  wait "$LOOP"
  echo "    answered before the kill: $(grep -c ' 201 ' "$RW/api.first" || true) of 30"
  $COMPOSE up -d bag-api > /dev/null 2>&1
  wait_ready
  for key in $(cat "$RW/api.keys"); do send_text api.retry "$key"; done
  if grep -qv ' 20[01] ' "$RW/api.retry"; then cat "$RW/api.retry"; exit 1; fi
  check_keys api 30

  echo "--- restart: the database is killed in the middle of 30 captures"
  keys 30 > "$RW/db.keys"
  ( for key in $(cat "$RW/db.keys"); do send_text db.first "$key"; done ) &
  LOOP=$!
  sleep 0.3
  $COMPOSE kill -s KILL postgres > /dev/null 2>&1
  wait "$LOOP"
  echo "    answered before the kill: $(grep -c ' 201 ' "$RW/db.first" || true) of 30"
  $COMPOSE up -d --wait postgres > /dev/null 2>&1
  wait_ready
  for key in $(cat "$RW/db.keys"); do send_text db.retry "$key"; done
  if grep -qv ' 20[01] ' "$RW/db.retry"; then cat "$RW/db.retry"; exit 1; fi
  check_keys db 30
  check_keys file 20

  echo "--- restart: everything resumes; no job lost, nothing done twice"
  $COMPOSE up -d --wait bag-api bag-worker > /dev/null 2>&1
  for _ in $(seq 1 180); do
    [ "$(sql "SELECT count(*) FROM job WHERE status IN ('queued', 'running')")" = 0 ] && break
    sleep 1
  done
  [ "$(sql "SELECT count(*) FROM job WHERE status IN ('queued', 'running')")" = 0 ] \
    || { sql "SELECT processor, status, worker_id FROM job WHERE status IN ('queued', 'running')"; exit 1; }
  expect "ghost leases taken over" "SELECT count(*) FROM job WHERE worker_id = 'e2e-ghost'" 0
  expect "unfinished runs" "SELECT count(*) FROM processing_run WHERE status IN ('pending', 'running')" 0
  expect "items still processing" \
    "SELECT count(*) FROM item WHERE processing_status IN ('queued', 'processing')" 0
  expect "items with two thumbnails" "SELECT count(*) FROM (SELECT item_id FROM blob
    WHERE role = 'thumbnail' GROUP BY item_id HAVING count(*) > 1) d" 0
  FILE_KEYS=$(sed "s/.*/'&'/" "$RW/file.keys" | paste -sd, -)
  expect "thumbnails of the ten images" "SELECT count(*) FROM blob b JOIN item i ON i.id = b.item_id
    WHERE b.role = 'thumbnail' AND i.client_capture_id IN ($FILE_KEYS)" 10
  expect "text of the ten PDFs" "SELECT count(*) FROM item WHERE client_capture_id IN ($FILE_KEYS)
    AND extracted_text LIKE 'Neustart Dokument%'" 10
  $COMPOSE run --rm -T bag-api bag fsck > "$RW/fsck.txt" || { cat "$RW/fsck.txt"; exit 1; }
  cat "$RW/fsck.txt"
fi
echo "e2e passed"
