# ADR 051 — Named AI analysis history for dashboard and reports

Date: 2026-12-16

## Status

Accepted. Extends [ADR 049](049-persisted-dashboard-and-report-ai-analysis.md).

## Context

ADR 049 keeps one replaceable latest report per analysis context. The owner
also needs to keep selected analyses as named snapshots: the admin saves the
visible analysis under a chosen name (defaulting to the active period label),
and a history tab lists those saved reports so any of them can be reopened and
copied later.

## Decision

1. Add an append-only `analysis_history` table with `id`, `scope`, `name`,
   `content`, `model_id`, `generated_at` (when the AI output was produced), and
   `created_at` (when the admin saved it). `scope` is `dashboard`,
   `report:sale`, or `report:purchase`, so each analysis section has its own
   history and the latest-per-context cache in `analysis_reports` stays
   unchanged.
2. Expose `GET /api/v1/ai/analysis/history?scope=…` (metadata only, newest
   first), `GET /api/v1/ai/analysis/history/{id}` (full text), `POST
   /api/v1/ai/analysis/history` (owner/admin save), and `DELETE
   /api/v1/ai/analysis/history/{id}` (owner/admin, idempotent). Reads require
   `require_user`; writes require `require_admin`.
3. The shared analysis dialog gains tabs: the current analysis and history.
   The current tab has a «ذخیره در تاریخچه» action with an editable name field
   prefilled from the active period label (custom ranges use the Jalali range),
   disabled while a stream is running or when no complete output exists. The
   history tab lists saved snapshots with their creation date/time; opening one
   shows the full text with a copy action.
4. Include `analysis_history` in the backup restore load/delete order.
   Migration `0040_analysis_history` adds the table and its scope index.

## Alternatives

- **Reuse `analysis_reports` with a nullable name**: rejected. That table is a
  replaceable per-context cache; named snapshots are append-only and scoped to
  a whole section rather than one filter combination.
- **Save only in browser storage**: rejected for the same reasons as ADR 049.
- **Store filters for every snapshot**: rejected for now; snapshots only need
  the name, creation time, model, and text to be readable and copyable.

## Consequences

- History grows with explicit admin saves, not with regenerations; a snapshot
  keeps its original creation timestamp even if the context is later refreshed.
- A viewer can read history entries through the API but the dialog itself
  remains visible only to management accounts.
