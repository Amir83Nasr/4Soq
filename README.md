# ChaharSooq

Persian, RTL-first admin web application. Monorepo with a Next.js frontend, FastAPI backend, and PostgreSQL.

Three independent environments: **Development** (local), **Staging** (Vercel + FastAPI Cloud + Neon), and **Production** (Docker Compose on `market-linux`).

- Architecture & rules: [AGENTS.md](AGENTS.md)
- Decisions: [docs/adr/](docs/adr/) · Docs index: [docs/README.md](docs/README.md)
- Parsina API contract: [docs/integrations/parsina-api.md](docs/integrations/parsina-api.md)

## Stack

- **Frontend:** Next.js 16, React 19, TypeScript (strict), Tailwind CSS 4, shadcn/ui, pnpm
- **Backend:** FastAPI, SQLAlchemy 2.x, Alembic, Pydantic, uv
- **Database:** PostgreSQL 19 (`postgres:19.0-trixie` in Production)

## Requirements

Node.js 26 + pnpm 12, Python 3.12+ + uv, and Docker (or local PostgreSQL).

## Quick start

```bash
make install
cp apps/api/.env.example apps/api/.env.local
cp apps/web/.env.example apps/web/.env.local
make dev-all      # postgres + migrations, API :8000, web :3000
```

API docs at [http://localhost:8000/docs](http://localhost:8000/docs) (Swagger) and `/redoc`.

## Commands

Run from the repo root. `make help` shows common targets; `make help-all` shows everything.

```bash
# Development
make dev-all / dev-api / dev-web      # processes (dev-all starts everything)
make local-up / local-down            # full Docker dev stack with hot reload

# Database
make db-up / db-down                  # dev postgres (:5433)
make db-migrate                       # apply migrations
make db-seed                          # ensure owner account
make db-seed-parsina / db-seed-demo   # dev catalog / demo competitor data

# Quality
make format / lint / typecheck / test
make check                            # lint + typecheck + tests + openapi + db-validate
make build                            # production web build
make doctor                           # diagnose local setup (or Production host)

# Production
make prod-deploy [SSH_HOST=charsooq] [VERSION=v1.2.3]
make prod-logs / prod-ps / prod-down
```

## Configuration

Each app owns its env file: [apps/api/.env.example](apps/api/.env.example) and [apps/web/.env.example](apps/web/.env.example). Never commit real secrets; every environment keeps its own values.

Key variables:

| Variable                            | Purpose                                                                     |
| ----------------------------------- | --------------------------------------------------------------------------- |
| `APP_ENV`                           | App behavior: `development` / `test` / `production`                         |
| `DEPLOYMENT_ENV`                    | Identity: `development` / `staging` / `production` (required in Production) |
| `DATABASE_URL`                      | Application-role PostgreSQL URL                                             |
| `MIGRATION_DATABASE_URL`            | Migration-role URL (required in Production; falls back in dev/staging)      |
| `SESSION_SECRET`                    | Required in Production (min 32 bytes)                                       |
| `OWNER_USERNAME` / `OWNER_PASSWORD` | Owner login (default `superadmin`; password required in Production)         |
| `PARSINA_*`                         | Parsina API credentials and sync settings (empty = off)                     |
| `CORS_ORIGINS`                      | Backend CORS allowlist                                                      |

Production also uses `SECRETS_DIR` (default `/run/secrets`) for file-backed secret files. Full list and rules: [AGENTS.md](AGENTS.md) and `apps/api/.env.example`.

## Roles

| Role     | Access                                                 |
| -------- | ------------------------------------------------------ |
| `owner`  | Everything, including admin management (from env only) |
| `admin`  | Shop data, settings, sync, and viewer management       |
| `viewer` | Read-only                                              |

Viewers get `403` on writes. `/settings/ai` is owner-only. See [ADR 010](docs/adr/010-owner-role.md).

## Key features

- **Catalog:** mirrors Parsina products locally. Production syncs live from Parsina; Development reads `data/` fixtures; Staging uses bundled fixtures ([ADR 041](docs/adr/041-staging-parsina-fixture-simulation.md)).
- **Competitor prices:** Digikala/Technolife auto-extraction plus manual links, scheduled refresh, and 24h expiry.
- **AI assistant:** owner-configured OpenAI-compatible endpoint with SSE streaming (`/api/v1/ai/stream`). Reports for products, dashboard, and filtered reports are persisted and browsable ([ADR 035](docs/adr/035-ai-provider-foundation.md), [ADR 049](docs/adr/049-persisted-dashboard-and-report-ai-analysis.md)).
- **Backups:** owner page for scheduled dumps, manual dumps, upload/download, and verified data-only restores ([ADR 023](docs/adr/023-in-app-backup-and-data-restore.md)).

## API contract

Base path `/api/v1`. Money from Parsina is converted once from rial to toman at ingestion; the API returns machine values only (integer toman, UTC datetimes, ISO dates). Errors use `{"error": {"code", "message", "details?"}}`.

After any route or schema change, regenerate the snapshot and update the web client (`apps/web/lib/api.ts`, `api-types.ts`):

```bash
uv run --project apps/api python apps/api/scripts/export_openapi.py
```

Full contract rules: [AGENTS.md](AGENTS.md) sections 6 and 11.

## Testing

`make test` runs UI vitest and backend pytest. `make check` adds lint, typecheck, OpenAPI, and migration checks. Playwright e2e: `pnpm --filter web test:e2e`. CI runs all gates plus the production build.

## Deployment

- **Staging:** Vercel + FastAPI Cloud (`make deploy-api`) + Neon; API migrates on boot.
- **Production:** `make prod-deploy` pulls digest-pinned images for the newest GitHub Release, provisions the DB, runs pending migrations, and verifies health. Releases are published by pushing a `v*` tag. Prod is single-slot behind Caddy, with file-backed secrets in `/etc/charsooq/secrets` and separate admin/migration/app database roles.

```bash
make prod-config / prod-pull / prod-up / prod-backup   # low-level Compose steps
make prod-watch-hold / prod-watch-resume               # pause / resume auto-deploy
```

Details: [Deployment & operations](AGENTS.md#3-architecture-boundaries) · [ADR 018](docs/adr/018-simple-production-deploy.md) · [ADR 033](docs/adr/033-automatic-release-polling-deploy.md).
