#!/usr/bin/env bash
# Outbound-only auto-deploy agent: poll the published GitHub Release and deploy
# a new version through the existing deploy.sh. No inbound access, no runner,
# no new deployment logic on the host (ADR 033).
#
# Designed to run under the charsooq-release-watch systemd timer every 5 minutes.
# It is safe to run manually at any time. A lock prevents overlapping deploys.
set -euo pipefail

log() { printf '[watch] %s\n' "$*"; }
fail() { printf '[watch] ERROR: %s\n' "$*" >&2; exit 1; }

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
ENV_FILE="${CHARSOOQ_ENV_FILE:-/etc/charsooq/production.env}"
STATE_FILE="${CHARSOOQ_WATCH_STATE_FILE:-/var/lib/charsooq/last-deployed-release}"
LOCK_FILE="${CHARSOOQ_WATCH_LOCK_FILE:-/run/charsooq-release-watch.lock}"
HOLD_FILE="${CHARSOOQ_WATCH_HOLD_FILE:-/var/lib/charsooq/deploy-hold}"
REPO="${CHARSOOQ_RELEASE_REPO:-Amir83Nasr/ChaharSooq}"
DEPLOY_SCRIPT="${CHARSOOQ_WATCH_DEPLOY_SCRIPT:-$repo_root/infra/deploy/scripts/deploy.sh}"

[ -f "$ENV_FILE" ] || fail "env file not found: $ENV_FILE"
# shellcheck disable=SC1090
set -a
. "$ENV_FILE"
set +a
[ -f "$DEPLOY_SCRIPT" ] || fail "deploy script not found: $DEPLOY_SCRIPT"
command -v docker >/dev/null 2>&1 || fail "docker is required"
command -v curl >/dev/null 2>&1 || fail "curl is required to read the GitHub Release"
command -v jq >/dev/null 2>&1 || fail "jq is required to read the GitHub Release"
command -v flock >/dev/null 2>&1 || fail "flock is required to serialize deploys"

for name in CHARSOOQ_PROXY_BIND_IP CHARSOOQ_SITE_HOST CHARSOOQ_EDGE_SUBNET \
  CHARSOOQ_WEB_EDGE_IP CHARSOOQ_PUBLIC_SCHEME; do
  [ -n "${!name:-}" ] || fail "$name is not set in $ENV_FILE"
done

mkdir -p "$(dirname "$LOCK_FILE")" "$(dirname "$STATE_FILE")"

exec 9>"$LOCK_FILE"
flock -n 9 || { log "another deploy is still running; skipping this tick"; exit 0; }

read_release() {
  local endpoint="$1" url json
  url="https://api.github.com/repos/${REPO}/${endpoint}"
  local -a options=(
    -fsS --retry 2 --retry-delay 1 --connect-timeout 5 --max-time 20
    -H 'Accept: application/vnd.github+json'
    -H 'X-GitHub-Api-Version: 2022-11-28'
  )
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    local header_file
    header_file="$(mktemp "${TMPDIR:-/tmp}/charsooq-watch.XXXXXX")"
    chmod 600 "$header_file"
    printf 'Authorization: Bearer %s\n' "$GITHUB_TOKEN" > "$header_file"
    options+=("-H" "@$header_file")
    json="$(curl "${options[@]}" "$url")" || { rm -f "$header_file"; return 1; }
    rm -f "$header_file"
    printf '%s' "$json"
    return 0
  fi
  curl "${options[@]}" "$url"
}

log "checking the newest published release of $REPO"
release_json="$(read_release 'releases/latest')" ||
  fail "cannot read the GitHub release; will retry on the next tick"

[ "$(printf '%s' "$release_json" | jq -r '.draft // false')" = "false" ] ||
  { log "newest release is a draft; skipping"; exit 0; }
[ "$(printf '%s' "$release_json" | jq -r '.prerelease // false')" = "false" ] ||
  { log "newest release is a prerelease; skipping"; exit 0; }

release_tag="$(printf '%s' "$release_json" | jq -er '.tag_name // empty')" ||
  fail "the GitHub response has no release tag"
[[ "$release_tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] ||
  fail "unexpected release tag '$release_tag'; expected vMAJOR.MINOR.PATCH"

last_tag=""
[ -f "$STATE_FILE" ] && last_tag="$(tr -d '[:space:]' < "$STATE_FILE")"
if [ "$release_tag" = "$last_tag" ]; then
  log "release $release_tag is already deployed; nothing to do"
  exit 0
fi

# A deliberate rollback (or an incident) can pause the timer without
# uninstalling it. The hold file is created by `make prod-watch-hold`.
if [ -f "$HOLD_FILE" ]; then
  log "deploy hold is set ($HOLD_FILE); skipping this tick"
  exit 0
fi
log "new release $release_tag found (last deployed: ${last_tag:-none})"

# The host runs deploy.sh and compose.production.yml from this checkout. A
# release can change either while the images alone cannot carry those files.
# Warn (do not fail) when the local tag already exists and HEAD is elsewhere.
if command -v git >/dev/null 2>&1; then
  release_commit="$(git -C "$repo_root" rev-parse --verify --quiet "${release_tag}^{commit}" 2>/dev/null || true)"
  head_commit="$(git -C "$repo_root" rev-parse --verify --quiet HEAD 2>/dev/null || true)"
  if [ -n "$release_commit" ] && [ -n "$head_commit" ] && [ "$release_commit" != "$head_commit" ]; then
    log "WARNING: host checkout is at $head_commit but release $release_tag is $release_commit; compose and infra files may be stale"
  fi
fi

# The body of a verified release carries the two digest-pinned images. Pass
# them explicitly so deploy.sh never needs discovery variables or values in
# the env file: the release body is the only source of the deployment identity.
release_body="$(printf '%s' "$release_json" | jq -r '.body // empty')"
api_ref="$(printf '%s\n' "$release_body" |
  sed -n "s/.*CHAHARSOQ_API_IMAGE=[\"']\([^\"']*\)[\"'].*/\1/p" | head -n 1)"
web_ref="$(printf '%s\n' "$release_body" |
  sed -n "s/.*CHAHARSOQ_WEB_IMAGE=[\"']\([^\"']*\)[\"'].*/\1/p" | head -n 1)"
case "$api_ref" in
  *@sha256:*) ;;
  *) fail "release $release_tag has no CHAHARSOQ_API_IMAGE digest; will retry" ;;
esac
case "$web_ref" in
  *@sha256:*) ;;
  *) fail "release $release_tag has no CHAHARSOQ_WEB_IMAGE digest; will retry" ;;
esac

# deploy.sh runs all health gates; on any failure it exits non-zero and the
# state file is left untouched, so the next tick retries.
log "calling deploy.sh with the release digests"
if "$DEPLOY_SCRIPT" "$api_ref" "$web_ref"; then
  printf '%s\n' "$release_tag" > "$STATE_FILE"
  chmod 0600 "$STATE_FILE"
  log "deployed $release_tag and recorded it in $STATE_FILE"
else
  fail "deploy of $release_tag failed; state file was not updated, will retry"
fi
