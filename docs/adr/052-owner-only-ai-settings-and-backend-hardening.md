# ADR 052 — Owner-only AI settings and backend security hardening

Date: 2026-12-16

## Status

Accepted. Supersedes the management-role access to AI settings in
[ADR 040](040-admin-ai-settings-single-model.md) for
`GET/PUT /api/v1/ai/settings`, `POST /api/v1/ai/test`, and the AI settings page.

## Context

ADR 040 let `admin` manage the shared AI connection so routine settings did not
need the owner. Because the stored API key is attached to the configured base
URL, an admin could point the base URL at another server, leave `api_key` empty
(which kept the stored key), and call the connection test: the backend would
send the owner's key as a Bearer token to the new host. The same URL accepted
loopback and private-network targets (SSRF).

Other backend review findings were also open: the login middleware buffered an
unbounded body before applying the rate limit, the in-memory rate-limit bucket
map grew without bound and failed open when Redis was unavailable, unknown
usernames skipped password verification (timing leak), the `SameSite=None`
CSRF guard allowed requests without an `Origin`, AI streams had no output or
duration bounds and kept running after a client disconnected, uploaded backup
archives were marked verified without checking the `products` table, and raw
`pg_restore`/`pg_dump` stderr was logged.

## Decision

1. `GET/PUT /api/v1/ai/settings` and `POST /api/v1/ai/test` use
   `require_owner`. The `/settings/ai` page redirects non-owners, and the
   sidebar entry, settings overview card, and analysis-dialog link are hidden
   from admins. Product, dashboard, and report analysis generation stays
   owner/admin (ADR 040 item 3 unchanged).
2. Changing the AI `base_url` without supplying a non-empty `api_key` clears
   the stored key. Base URLs reject embedded credentials, require HTTPS in
   production-mode environments, reject loopback/private/reserved literals,
   and in production reject hostnames that resolve to non-public addresses
   (checked again before each provider request).
3. The login middleware checks the per-IP rate-limit bucket before reading the
   request body, caps the JSON body at 8 KiB (`413 payload_too_large`), and
   bounds the per-username bucket key. Memory buckets are pruned periodically
   and capped (new keys fail closed at capacity). When Redis fails, the limiter
   falls back to the in-memory window instead of failing open.
4. Login verifies a synthetic Argon2 hash for unknown usernames.
5. With `SESSION_SAMESITE=none`, state-changing requests without an `Origin`
   header are rejected by the allowlist guard.
6. AI streams enforce a 64 KiB line cap, 200k-character output cap, and a
   five-minute total deadline; the SSE bridge uses a bounded queue and closes
   the upstream iterator when the client disconnects.
7. Backup archive verification requires a `products` `TABLE DATA` entry before
   the archive is accepted or marked verified. PostgreSQL tool failures log
   exit codes only, never raw stderr.

## Consequences

- Admins no longer see the AI settings route or API; the owner alone rotates
  the key or changes the provider. The UI explains that the super admin
  configures it.
- Changing the provider host requires re-entering the API key, preventing a
  stored key from being replayed to a new origin.
- Staging browser requests must include the configured frontend origin; curl
  and server-to-server calls to unsafe endpoints are rejected there.
- Existing stored AI configurations that use a non-public or non-HTTPS URL in
  production are refused at request time until corrected by the owner.
