# ADR 061 — Purchase-report AI analysis and default prompt

Date: 2026-12-19

## Status

Accepted. Refines the report analysis of
[ADR 059](059-sales-intelligence-report-analysis.md) and replaces its rule that
purchase reports reuse the sales-intelligence prompt. Extends the
per-analysis editable prompt setting of
[ADR 053](053-editable-analysis-system-prompts.md).

## Context

The purchase report answers a different management question from the sales
report: which products must be replenished based on sales and stock, and what
action should reduce excess stock on slow-moving products. The shared report
prompt and context had no per-product sales history, stock cover, or suggested
purchase quantity, so the model could only summarize purchase invoices and
risked inventing inventory advice.

## Decision

1. Give the purchase report its own default system prompt
   (`PURCHASE_REPORT_SYSTEM_PROMPT`) covering two decision tracks:
   urgent/planned replenishment and sales-increase actions for excess stock.
   The sales report keeps `REPORT_SYSTEM_PROMPT`; the route selects the
   default by report kind.
2. Store an owner/admin-editable override in
   `ai_config.purchase_report_system_prompt` (migration
   `0045_purchase_report_prompt`). `report_system_prompt` now applies to sales
   reports only. Expose both effective prompts on `GET`/`PUT /api/v1/ai/settings`
   with the same trimming, 20,000-character limit, and empty-restores-default
   rule; add the purchase textarea to the AI settings form.
3. Add a bounded `purchase_plan` block to purchase-report analysis context:
   - `policy`: target cover 20 days (an explicit analysis assumption because no
     official stock policy or lead time exists), low cover 7 days, excess cover
     45 days, sales-decline threshold 30%, and the list of unavailable inputs
     (lead time, open purchase orders, returns, stock history, competitor
     prices, campaigns).
   - `summary` and `sections`: aggregate counts over every analyzed product and
     per catalog section (لوازم خانگی، کالای دیجیتال، فرش، مبلمان).
   - `products`: at most 45 priority-ordered products (urgent, planned, excess
     stock, purchased, no-need) with backend-computed sales, previous-period
     sales, purchase totals/last date, stock cover days, suggested purchase
     quantity, priority, and excess-stock flag.
4. Compute deterministic values in the backend: `suggested_purchase_quantity =
   max(0, ceil(avg_daily_sales × 20 − stock))` (open purchase orders are not
   subtracted because they are unavailable), `urgent` when stock is zero or
   cover is under 7 days, `planned` otherwise, `none` when no purchase gap
   exists, and `unknown` when sales or stock is missing. Zero sales never
   produce an automatic purchase suggestion; sales aggregates come from the
   current and previous equal-length sale windows capped by the existing
   200-invoice detail scan; stock and buy/sale prices come from the active
   catalog.
5. Keep privacy and bounds rules: aggregate product facts only, no counterparty
   names, invoice ids, or competitor URLs. Missing data is `null` and mirrored
   in `data_quality` notes/flags; the model is told not to fabricate zeros,
   discount percentages, or competitor-price claims.

## Alternatives

- **Keep sharing one report prompt**: rejected; replenishment and
  excess-inventory actions need dedicated rules and output structure.
- **Let the model calculate coverage and suggested quantities**: rejected;
  backend computation keeps the numbers deterministic, testable, and cheaper.
- **Suggest exact discount percentages**: rejected; margin floor, competitor
  prices, and campaign data are unavailable, so the prompt asks for qualitative
  actions only.

## Consequences

- A purchase-report analysis performs two additional capped sale-invoice scans
  (current and previous window) for per-product sales; it stays on-demand and
  bounded, and partial scans are reported in `data_quality`.
- Owners can tune sale and purchase report prompts independently from
  `/settings/ai`; clearing either field restores its maintained default.
- The committed OpenAPI snapshot and AI settings UI gain the new prompt field,
  and migration `0045_purchase_report_prompt` becomes the Alembic head.
