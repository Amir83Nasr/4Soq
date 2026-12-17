# `infra/deploy/` — Production runtime material

This directory holds files mounted into the Production stack at runtime. It is
**not** copied into container images (`.dockerignore` excludes `infra/deploy/`) and it
must never contain secret values, private keys, or certificates.

## Contents

- `caddy/` — committed Caddy configuration: the main `Caddyfile`, the shared
  `site.caddy` (which holds the single static `reverse_proxy web:3000`
  upstream), and the three TLS-mode snippets. Mounted read-only into the
  `caddy` container. No upstream-switching file and no reload-driven traffic
  selection remain.
- `tls/validate_certificate.py` — offline validator for a certificate/key pair
  (PEM structure, key match, chain, expiry, SAN, permissions). Prints no key
  material and performs no network access or issuance.
- `tls/activate_certificate.py` — stages a validated pair under
  `versions/<stamp>/` and switches the single `current` symlink atomically for
  rollback-safe activation.
- `../../apps/api/scripts/backup_cli.py` — one-shot worker CLI (`plan`, `queue-backup`, `run-once`,
  `prune`, `requests`) for hosts that prefer an external tick over the API's background thread. It
  uses the application role, refuses Staging, and never reads an admin or migration credential. The
  API container already runs the same worker; the CLI is not required by the default stack (see
  [ADR 023](../../docs/adr/023-in-app-backup-and-data-restore.md)).
- `production.env.example` — template for the non-secret deployment variables
  required by `compose.production.yml` (`CHARSOOQ_*`), including the GitHub
  repository used for release discovery, the image repositories, the single
  edge network/web address, and configuration-driven protocol/TLS (HTTP-only or
  HTTPS). Copy it **outside** the repository, fill the approved values, and
  source it in the operator shell. Do not guess or auto-generate network/TLS
  values.
- `scripts/deploy.sh` — the one Production deploy entry point, run on the host
  (or over SSH via `make prod-deploy SSH_HOST=...`). With no argument it reads the
  newest published GitHub Release, resolves its version tag to two image
  digests, verifies the tag resolves to that digest, checks that both images
  report that release version and commit, then pulls by version tag,
  provisions, checks migrations (applying only when pending), starts the
  single `api`/`web` pair, and verifies container and external health. It first
  compares the configured database image major with the on-disk `PG_VERSION`
  before **and** immediately after release discovery, refuses to start if they
  differ, and prints the ADR 028 cutover commands when a major bump is pending. A
  specific version tag or two explicit digests are also accepted. It prints
  numbered progress and a final health/status summary, is fail-closed, and never
  reads a secret value or removes a volume or database. After the health gate it
  keeps only the current `${repo}:${version}` image reference and removes older
  local references and untagged images of the same repository
  ([ADR 043](../../docs/adr/043-host-image-tagging-and-retention.md),
  [ADR 056](../../docs/adr/056-version-tag-images.md)). Registry tags are
  untouched, so rollback pulls the previous verified digest by its version tag.
- `scripts/pg_upgrade_drill.sh` — rehearses the 18 → 19 logical upgrade against
  throwaway containers and volumes only, using a full administrative-role dump
  supplied by the operator. It compares version, data directory, migration
  revision and row counts, and removes only its own scratch resources (see
  [ADR 028](../../docs/adr/028-postgresql-19-upgrade-readiness.md)).
- `scripts/pg19_cutover.sh` — performs the real 18 → 19 data cutover on the server
  against the `pgdata` volume, after the rehearsal passed and the stack is
  stopped. It moves the 18 datadir to `/var/lib/postgresql/rollback/18` on the
  **same volume** (required: the 18+ image refuses to start when it sees an old
  datadir at `/var/lib/postgresql/*/docker`), restores the verified dump into a
  fresh 19 cluster, checks the migration revision and row counts, and never
  deletes a datadir or volume. Re-running it after a successful cutover is a
  no-op. See the cutover runbook in
  [ADR 028](../../docs/adr/028-postgresql-19-upgrade-readiness.md#upgrade-runbook-production-real-data).
- The operator checklist for the Production 18 → 19 upgrade (preflight, full dump,
  rehearsal, stop writes, cutover, config, deploy, verification, fresh backup and
  rollback) is the “Upgrade runbook” section of
  [ADR 028](../../docs/adr/028-postgresql-19-upgrade-readiness.md#upgrade-runbook-production-real-data).
- `scripts/release_watch.sh` + `systemd/charsooq-release-watch.{service,timer}` —
  an optional outbound-only auto-deploy agent. Every 5 minutes it reads the newest
  published GitHub Release, compares it with the last deployed tag in
  `/var/lib/charsooq/last-deployed-release`, and calls `deploy.sh` only for a new
  published, non-draft, non-prerelease tag. State is written only after a
  successful deploy, so failures retry on the next tick. Install with
  `make prod-watch-install` on the host ([ADR 033](../../docs/adr/033-automatic-release-polling-deploy.md)).
- `scripts/ensure_stack.sh` + `systemd/charsooq-stack.service` and
  `systemd/charsooq-stack-watch.{service,timer}` — boot-time ensure and a
  2-minute watchdog that brings the stack (including Caddy) back up when a
  service is down or unhealthy. It shares `deploy.sh`'s lock. Install with
  `make prod-stack-install` on the host ([ADR 055](../../docs/adr/055-keep-production-stack-and-timers-running.md)).

## Production compose layout

`compose.production.yml` (repository root) is the deployable stack. It is
pull-only: `deploy.sh` and the `make prod-*` run targets never build on the
host.

| Concern           | Where it lives                                                                                                      |
| ----------------- | ------------------------------------------------------------------------------------------------------------------- |
| Released images   | `CHAHARSOQ_API_IMAGE` / `CHAHARSOQ_WEB_IMAGE`, digest-pinned, no default                                            |
| Secrets           | `secrets:` bind mounts from `CHARSOOQ_SECRETS_DIR` (default `/etc/charsooq/secrets`), never in the file or an image |
| Deployment values | required `CHARSOOQ_*` variables with no default (see `production.env.example`)                                      |
| Networks          | `proxy` (Caddy ↔ web), `edge` (web ↔ api, operator-supplied CIDR), `backend` (internal, database only)              |
| Startup order     | `db` healthy → `provision` → `migrate` → `api` → `web` → `caddy`                                                    |
| Protocol/TLS      | Caddy environment knobs; HTTP-only and HTTPS share the same file                                                    |
| Logs/resources    | bounded `json-file` logs and per-service CPU/memory limits                                                          |

The one-shot `provision` and `migrate` services publish no ports, receive only
the credential they need, and must complete before the API starts. Network and
image values have no defaults, so a partial configuration fails closed instead of
publishing a guessed address.

`deploy.sh` holds an exclusive lock (`CHARSOOQ_DEPLOY_LOCK_FILE`, default
`/run/charsooq-deploy.lock`) for the whole run, so the five-minute auto-deploy
timer and a manual `make prod-deploy` can never pull, migrate, and recreate the
single slot at the same time. `CHARSOOQ_SESSION_COOKIE_SECURE` must match
`CHARSOOQ_PUBLIC_SCHEME`; the script refuses a mismatch before changing anything.

Secret files must be `0400` (or `0440` for `postgres_password`); a broader mode
fails the deploy. When `migrate --check` reports pending revisions, `deploy.sh`
queues and verifies an archive through `backup_cli.py` before running the
migration, and refuses to continue if it cannot complete
(`CHARSOOQ_ALLOW_UNBACKED_MIGRATION=1` is the documented emergency override).
After a deliberate rollback, run `make prod-watch-hold` before the next timer
tick; `make prod-watch-resume` re-enables automatic deploys.

### Build fallback

`compose.production.build.yml` is a separate overlay used only by
`make prod-build`, the recorded host-build fallback
([ADR 015](../../docs/adr/015-container-image-release-and-publishing.md)):

```sh
docker compose -f compose.production.yml -f compose.production.build.yml build
```

Keeping `build:` out of the base file means the deploy path cannot rebuild an
image by accident. `make prod-config` validates both files.

## What must stay outside this directory/repository

- Secret files (`postgres_password`, `database_url`, `migration_database_url`,
  `session_secret`, `owner_password`, `parsina_password`) — host path
  `CHARSOOQ_SECRETS_DIR`, default `/etc/charsooq/secrets`.
- TLS certificate/key material and CA files — host path `CHARSOOQ_TLS_DIR`,
  default `/etc/charsooq/tls`.
- Filled `production.env` files with real environment values.

## One-command deploy without GitHub access

If the host cannot reach the GitHub API, leave `CHARSOOQ_GITHUB_REPO` empty and
copy the two `repo@sha256:<digest>` references from the GitHub Release body into
`CHAHARSOQ_API_IMAGE` / `CHAHARSOQ_WEB_IMAGE` in `production.env`. `deploy.sh`
then uses those digest-pinned references and skips discovery, so `make
prod-deploy` stays a single command. For remote deploys over SSH, set
`SSH_HOST=... PROD_REMOTE_DIR=<checkout-path>` (the remote path defaults to
`/opt/charsooq`).

See [AGENTS.md](../../AGENTS.md) for the rules, [README.md](../../README.md) for the
production stack, and [ADR 018](../../docs/adr/018-simple-production-deploy.md)
for why deployment is a single-slot script.
