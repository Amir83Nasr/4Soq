# ADR 055 — Keep the Production stack and timers running across reboots

Date: 2026-12-17 · Status: accepted

## Context

Production is a single-slot compose stack started by `deploy.sh` and an
outbound-only release-polling timer ([ADR 033](033-automatic-release-polling-deploy.md)).
Two availability gaps were observed on `market-linux`:

- Caddy is the only public entry point. Its `restart: unless-stopped` policy
  restarts a crashed process, but it does not bring the stack back after a host
  reboot/update where the container was stopped, nor detect a container that is
  running but no longer listening.
- The release-polling timer used `OnBootSec` + `OnUnitActiveSec`. On the host
  its monotonic next-elapse drifted into the future after long uptime / manual
  starts, so new releases were no longer checked.

## Decision

- Add a `charsooq-stack.service` oneshot unit (`WantedBy=multi-user.target`)
  that runs `ensure_stack.sh` at boot after `network-online.target` and
  `docker.service`. It runs `docker compose up -d --no-build --remove-orphans`
  only for services that are missing or not running.
- Add a `charsooq-stack-watch.timer` (+ `.service`) that runs the same script
  every 2 minutes (`OnCalendar=*:0/2`, `Persistent=true`). It restarts services
  whose healthcheck reports `unhealthy`. `ensure_stack.sh` takes the same lock
  as `deploy.sh`, so a watchdog tick never races a deploy.
- Give the Caddy service a TCP healthcheck on its listening port (80 for HTTP,
  443 for HTTPS) so the watchdog can detect a non-listening proxy; `deploy.sh`
  now requires Caddy to be `healthy` like every other service.
- Switch `charsooq-release-watch.timer` to a wall-clock schedule
  (`OnCalendar=*:0/5`, `Persistent=true`, keeping `OnBootSec=2min`) and make
  `make prod-watch-install` restart the timer after installing the unit so the
  new schedule takes effect immediately.
- Installation stays explicit: `make prod-stack-install` (and the updated
  `make prod-watch-install`) run on the host.

## Consequences

- A host reboot, Docker restart/update, or unexpected container stop heals
  within one watchdog tick (2 minutes), with the same startup ordering
  (db → provision → migrate → api → web) enforced by `depends_on`.
- Caddy's up/healthy state is now part of the deploy health gate.
- The watchdog never pulls by tag or builds; it only starts already-configured
  digest-pinned services.
