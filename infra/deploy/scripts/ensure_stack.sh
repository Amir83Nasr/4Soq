#!/usr/bin/env bash
# Keep the Production stack (including Caddy) running across host reboots,
# system updates, or an unexpected container stop. It only brings up the
# already-configured compose services; it never builds, never uses a moving
# tag, and shares deploy.sh's lock so a watchdog tick cannot race a deploy.
set -euo pipefail

log() { printf '[stack] %s\n' "$*"; }
fail() { printf '[stack] ERROR: %s\n' "$*" >&2; exit 1; }

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="${CHARSOOQ_ENV_FILE:-/etc/charsooq/production.env}"
COMPOSE_FILE="${CHARSOOQ_COMPOSE_FILE:-$repo_root/compose.production.yml}"
LOCK_FILE="${CHARSOOQ_DEPLOY_LOCK_FILE:-/run/charsooq-deploy.lock}"

[ -f "$ENV_FILE" ] || fail "env file not found: $ENV_FILE"
[ -f "$COMPOSE_FILE" ] || fail "compose file not found: $COMPOSE_FILE"
# shellcheck disable=SC1090
set -a
. "$ENV_FILE"
set +a

command -v docker >/dev/null 2>&1 || fail "docker is required"
command -v flock >/dev/null 2>&1 || fail "flock is required"
mkdir -p "$(dirname "$LOCK_FILE")" 2>/dev/null || true
{ exec 9>"$LOCK_FILE"; } 2>/dev/null ||
  fail "cannot open deploy lock at $LOCK_FILE; run as root"
flock -n 9 || { log "a deploy is running (lock: $LOCK_FILE); skipping"; exit 0; }

docker info >/dev/null 2>&1 || fail "docker daemon is not reachable"

# compose.production.yml requires digest-pinned image references. deploy.sh
# passes them per deploy; the host env file may not define them, so recover
# the references the stack is already running (or last ran) with.
image_from_container() {
  local service="$1" id
  id="$(docker ps -aq \
    --filter "label=com.docker.compose.project=chaharsooq-production" \
    --filter "label=com.docker.compose.service=$service" 2>/dev/null | head -n 1)"
  [ -n "$id" ] || return 0
  docker inspect --format '{{.Config.Image}}' "$id" 2>/dev/null || true
}
for pair in "CHAHARSOQ_API_IMAGE:api" "CHAHARSOQ_WEB_IMAGE:web"; do
  var="${pair%%:*}"
  service="${pair##*:}"
  if [ -z "${!var:-}" ]; then
    value="$(image_from_container "$service")"
    [ -n "$value" ] || fail "$var is not set and no existing $service container was found"
    printf -v "$var" '%s' "$value"
    export "${var?}"
  fi
done

# Preserve the release version shown in the dashboard header when a missing
# web container is recreated by the watchdog without deploy.sh.
if [ -z "${CHARSOOQ_RELEASE_VERSION:-}" ]; then
  release_version="$(docker image inspect "$CHAHARSOQ_API_IMAGE" \
    --format '{{index .Config.Labels "org.opencontainers.image.version"}}' 2>/dev/null || true)"
  case "$release_version" in
    "" | "<no value>") ;;
    *) export CHARSOOQ_RELEASE_VERSION="$release_version" ;;
  esac
fi

COMPOSE=(docker compose -f "$COMPOSE_FILE")
SERVICES=(db api web caddy)

container_id() {
  local service="$1"
  docker ps -aq \
    --filter "label=com.docker.compose.project=chaharsooq-production" \
    --filter "label=com.docker.compose.service=$service" 2>/dev/null | head -n 1
}

create_services=()
start_services=()
restart_services=()
for service in "${SERVICES[@]}"; do
  id="$(container_id "$service")"
  if [ -z "$id" ]; then
    create_services+=("$service")
    continue
  fi
  status="$(docker inspect --format '{{.State.Status}}' "$id" 2>/dev/null || true)"
  health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$id" 2>/dev/null || true)"
  case "$status:$health" in
    running: | running:healthy | running:starting) ;;
    running:unhealthy)
      restart_services+=("$service")
      ;;
    *)
      start_services+=("$service")
      ;;
  esac
done

changed=0
if [ "${#create_services[@]}" -gt 0 ]; then
  # --no-deps keeps the one-shot provision/migrate services out of the
  # watchdog path; they already ran during deploy.
  log "creating missing service(s): ${create_services[*]}"
  "${COMPOSE[@]}" up -d --no-build --no-deps "${create_services[@]}" ||
    fail "docker compose up failed"
  changed=1
fi
for service in "${start_services[@]}"; do
  id="$(container_id "$service")"
  log "starting stopped service: $service"
  docker start "$id" >/dev/null || fail "docker start $service failed"
  changed=1
done
for service in "${restart_services[@]}"; do
  id="$(container_id "$service")"
  log "restarting unhealthy service: $service"
  docker restart "$id" >/dev/null || fail "docker restart $service failed"
  changed=1
done
if [ "$changed" -eq 1 ]; then
  log "stack ensured"
fi
exit 0
