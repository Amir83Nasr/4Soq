# ADR 050 — Richer AI analysis contexts and per-feature prompts

Date: 2026-12-16

## Status

Accepted. Refines item 5 of [ADR 037](037-ai-product-analysis.md) for the
previous-period comparison and builds on
[ADR 049](049-persisted-dashboard-and-report-ai-analysis.md).

## Context

The first analysis contexts were deliberately minimal. Product analysis
reported the previous 30-day comparison and daily trend as unavailable, report
analysis sent only totals, sale types, and ten products, and dashboard analysis
always covered the last seven days while ignoring the dashboard window picker.
Each route also carried its own short prompt, so output sections varied and the
model was rarely told to compare periods, prioritize recommendations, or state
missing data precisely.

## Decision

1. Move the server-built prompts into `app/services/analysis_prompts.py`. Shared
   rules require Persian plain-text output, Persian digits and `٬` grouping,
   Jalali dates with `٫`, no markdown/JSON/tables, explicit handling of missing
   data, and numeric prioritized recommendations; each builder adds its
   decision sections. Routes still send one JSON context and accept no prompt.
2. Product analysis fetches a 60-day custom cardex (the existing 90-day cap
   still applies) and splits it into the current and previous 30 days. The
   payload now includes previous-period totals and change percentages, a
   zero-filled daily series, purchase history with last purchase unit cost, and
   richer market facts (cheapest/priciest competitor, stock counts, average
   price change, margin at the competitor average). Category-average sales stay
   unavailable because sales history is still not stored.
3. Report analysis adds a previous-period comparison, a bounded trend (daily
   for windows up to 31 days, weekly beyond), category and model breakdowns
   from the report breakdown, and product concentration. The comparison uses a
   new `ReportService.header_totals` call: one invoice-list request with no
   detail scan, filtered by sale type, and explicitly unavailable when
   `top_group` or `q` filters make a header-only comparison meaningless.
4. Dashboard analysis accepts the dashboard window (`period`, `from_date`,
   `to_date`) and requires no prompt or data from the client. It adds an
   equal-length previous-window comparison using header-only calls
   (`DashboardActivityService.get(..., include_categories=False)` skips the
   invoice-detail scan), catalog section totals, low-stock and out-of-stock
   product lists, and net cash for the window. The dashboard UI moves the
   analysis action next to the period picker and keys the saved report by the
   selected window.
5. Privacy rules and formatting stay unchanged: aggregate-only payloads, no
   counterparty names, invoice ids, or competitor URLs, integer Toman, and
   pre-formatted Jalali dates.

## Alternatives

- **Call the full report service for the previous period**: rejected; it would
  repeat the capped invoice-detail scan and could double the analysis latency.
- **Derive previous-period totals from stored sales**: deferred until daily
  sales are persisted; that is a larger schema and scheduler change.
- **Pass the dashboard prompt's output sections from the client**: rejected;
  the client remains unable to influence prompts or context.
- **Use markdown rendering in the UI**: rejected for now; plain-text headings
  keep the existing dialog rendering unchanged and avoid a new dependency.

## Consequences

- Product analysis makes roughly twice the Parsina cardex calls of the original
  30-day fetch; report comparison adds one invoice-list call unless filtered by
  category or search; dashboard comparison adds two invoice-list calls and no
  extra detail requests.
- Output stays structured plain text; changing sections remains a change in the
  prompt builder and/or context builder, not a migration.
- The saved-report keys from ADR 049 still identify the dashboard window and
  report filters; richer contexts replace earlier reports on regeneration.
