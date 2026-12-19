# ADR 060 — Dashboard business-intelligence analysis

Date: 2026-12-19

## Status

Accepted. Refines the dashboard analysis of
[ADR 050](050-richer-ai-analysis-contexts.md) and replaces its default dashboard
prompt.

## Context

The dashboard AI analysis acted as a short cash-flow and catalogue summary. The
dashboard needs a decision-making business-intelligence report that connects
sales, purchases, and inventory for the selected window: key indicator changes,
category performance, stock risk groups, product highlights, opportunities and
risks, and prioritized actions.

The previous context had only window totals, category shares, catalogue counts,
stock alerts, and competitor gaps. It lacked invoice counts, item quantities,
distinct product counts, previous-period detail, inventory/sales groups, and
product-level comparisons. The assistant chat also reuses the dashboard context
on every turn, so a heavier detail scan must not run for chat.

## Decision

1. Replace the default dashboard system prompt with a nine-section
   business-intelligence prompt adapted from the product owner's specification:
   role and mission, a map of the server-built JSON fields, equal-length
   comparison rules, integrated analysis instructions, non-fabrication limits,
   and simple Markdown tables for indicators and categories. The owner can still
   override it from `/settings/ai`; clearing the field restores this default.
2. Extend the dashboard context (`context_version` 3) with:
   - `sales` and `purchases`: invoice count, quantity, distinct product count,
     amount, and partial-scan flags from the report service;
   - `comparison.sales` / `comparison.purchases`: previous-period values and
     change percentages, keeping the existing total-change fields;
   - `category_analysis`: current/previous sale and purchase amounts, change
     percentages, sale share, catalogue items, and stock value per section;
   - `inventory_status`: server-computed counts and bounded examples for
     out-of-stock-with-sales, high-stock/low-sales, low-stock/good-sales, and
     no-sales-in-period groups over active catalogue products;
   - `products`: top-selling, top-purchased, declining, rising, and
     purchased-low-sales lists with current catalogue stock;
   - `catalog` clarifications and a `data_quality` flag for detail availability.
3. The current and previous windows use the existing capped report scan
   (200 invoices per direction and window). The scan runs only on explicit
   dashboard analysis; `include_details=False` keeps the assistant chat context
   fast and lightweight.
4. Keep the existing privacy and bounds rules: aggregate-only payloads, bounded
   product examples per list, and no counterparty names, invoice ids, or
   competitor URLs. All money stays integer Toman; dates stay Jalali strings.

## Alternatives

- **Keep the short cash-flow prompt and context**: rejected; it cannot answer
  the product, category, and stock-priority questions the dashboard needs.
- **Run the detail scan on every assistant turn**: rejected; chat would repeat
  up to four invoice-detail scans per message. The assistant keeps the lighter
  aggregate context.
- **Let the model invent inventory groups or previous-period values**: rejected;
  groups and comparisons are server-computed from the same bounded scans.

## Consequences

- Dashboard analysis may make up to four capped invoice-detail scans (sale and
  purchase, current and previous windows) on an explicit request; partial scans
  are reported in `data_quality.notes`.
- The prompt and context stay server-built; the client still sends only the
  selected window.
- Saved dashboard reports keep their existing keys; the next generation uses the
  richer context and prompt.
