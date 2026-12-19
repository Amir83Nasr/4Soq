# ADR 059 — Sales intelligence report analysis

Date: 2026-12-19

## Status

Accepted. Refines the report analysis of
[ADR 050](050-richer-ai-analysis-contexts.md) and replaces its default report
prompt.

## Context

The report AI analysis produced a generic sales/purchase summary. The panel
needs a commercial sales-intelligence report that helps the buyer identify top
products, declining items, category performance, growth opportunities, current
inventory fit, and prioritized actions. Product, category, and growth/decline
analysis require previous-period product and category detail, and the inventory
section needs current catalog stock; the header-only comparison from ADR 050
provided neither.

## Decision

1. Replace the default report system prompt with a sales-intelligence prompt:
   role and mission, server-built input data map, analysis instructions, data
   rules, a nine-section output structure, and simple Markdown tables for
   rankings and comparisons. Purchase reports reuse the same prompt with
   purchase wording.
2. Scan the equal-length previous window with the same filters and the existing
   200-invoice detail cap instead of header-only totals. This yields
   previous-period quantity, per-product, and per-category comparisons. The
   scan stays bounded, runs only on explicit analysis requests, and keeps the
   header totals call as an availability preflight.
3. Extend the report context (`context_version` 3) with top products by amount
   and by quantity, previous-period fields and change percentages, declining
   and growing product lists, per-category quantity and previous comparison,
   and current catalog stock per product (null when the product is not in the
   catalog). Stock is current catalog stock, never stock during the period.
4. Keep the privacy and bounds rules: aggregate-only payloads, at most ten
   products per ranking list, and no counterparty names, invoice ids, or
   competitor URLs.

## Alternatives

- **Keep the header-only comparison**: rejected; it cannot identify declining
  products or category/product growth.
- **Compute previous-period product comparisons from stored sales**: deferred;
  daily sales are not persisted yet.
- **Let the model infer previous-period values**: rejected; it would risk
  fabricated numbers.

## Consequences

- Report analysis may make a second capped invoice-detail scan for the previous
  window; it remains an on-demand bounded operation, and a partial previous
  scan is reported in `data_quality`.
- Filtered reports (category or search) now have valid previous-period
  comparisons because the previous scan applies the same filters.
- Saved report keys and persistence are unchanged; existing reports regenerate
  on demand.
