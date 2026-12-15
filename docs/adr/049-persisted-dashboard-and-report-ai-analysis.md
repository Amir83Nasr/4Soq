# ADR 049 — Persisted dashboard and report AI analyses

Date: 2026-12-16

## Status

Accepted. Extends [ADR 039](039-ai-report-persistence-and-fast-model.md) from
product analysis to the dashboard and filtered-report analyses.

## Context

The dashboard and report AI dialogs streamed a fresh model reply every time the
modal opened. Closing the modal kept the text only in component state, so a
reload or another navigation discarded it and the next open spent provider
tokens again. The owner asked for the completed analysis to be saved, shown with
its creation date and time the next time the button is clicked, and replaced
only when the user chooses «تولید مجدد».

## Decision

1. Store the **last complete** report per analysis context in
   `analysis_reports` with a composite primary key `(scope, context_key)`.
   `scope` is `dashboard` or `report:<kind>` (`sale` / `purchase`);
   `context_key` is a SHA-256 digest of the normalized inputs that shape the
   server-built context: the selected dashboard window for the dashboard, and
   period, dates for a custom range, sale type for sales, top group, and
   trimmed query for reports. The page view is excluded because the report
   analysis always reads invoice lines.
2. Stream completion persists through a short write session before the terminal
   `done` event, exactly like product reports. Partial or failed streams are
   never saved. The `done` frame carries `generated_at` when a save succeeds.
3. Expose `GET /api/v1/ai/dashboard/analysis/report` and
   `GET /api/v1/ai/reports/{kind}/analysis/report` with `require_user`; they
   return the saved report or `404`. The streaming `POST` routes stay
   `require_admin`, so viewers remain read-only.
4. The shared analysis dialog loads the saved report when it first opens for a
   context. When one exists it shows the text with its creation date and time
   instead of calling the model; when none exists it starts generation as
   before. «تولید مجدد» starts a new stream and replaces the saved report.
5. Include `analysis_reports` in the backup restore load/delete order.
   Migration `0039_analysis_reports` adds the table.

## Alternatives

- **Browser storage**: rejected for the same reasons as ADR 039 — it is
  per-browser, bypasses server truth, and does not travel in backups.
- **Report history**: rejected. The UI and the owner flow need only the latest
  complete report per context; regenerating replaces it.
- **Keying reports by view or by page route**: rejected. View does not change
  the analysis, and a route key would not distinguish filters.

## Consequences

- Each distinct filter combination can keep one saved report row; the table
  grows with used filter sets rather than with generations.
- The saved report stays associated with its filter key even when a preset
  window later resolves to newer dates; the creation timestamp makes its age
  explicit and regeneration refreshes it.
- Each selected dashboard window keeps its own saved report; the default
  window is the last seven days.
