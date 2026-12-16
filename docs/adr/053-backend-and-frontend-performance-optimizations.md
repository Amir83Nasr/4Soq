# ADR 053 — Backend and frontend performance optimizations

Date: 2026-12-16

## Status

Accepted. Extends the performance/security decisions of
[ADR 007](007-sidebar-theme-motion-performance.md) and
[ADR 008](008-perf-security-hardening.md).

## Context

The live Parsina report/cardex/dashboard paths created a new HTTP client and
logged in again for every request, scanned invoice details serially (up to 200
per report or dashboard refresh), and repeated identical detail fetches after
every filter or tab change. Product search had a trigram index for `name`,
`sku`, and `main_group_name` but not `sub_group_name`, which disabled index
usage for the combined OR search. The default product page size was "show all"
(up to 3000 rows). The competitor daily-change query ranked the entire
observation history, and the product dialog pulled Recharts and the PDF report
builder into the initial page bundle.

## Decision

1. Add a process-wide shared `ParsinaClient` (keyed by connection settings)
   for report/cardex/dashboard reads, reusing the HTTP connection pool, auth
   token, and a 30-second GET response cache. Injected transports in tests keep
   using disposable clients. Sync paths keep their own clients.
2. Fetch invoice details concurrently (bounded to 8 workers) through
   `invoice_details_many`, preserving order and the existing partial-result
   behavior, and reuse it in cardex, reports, and dashboard activity.
3. Change the default product page size to 100 (allowed values remain
   0/10/100/500); the frontend store starts at 100 as well.
4. Replace the competitor daily-change window ranking with correlated latest
   and previous-day lookups. Link/size changes delete observations directly by
   listing id instead of loading the whole collection.
5. Add the PostgreSQL trigram index `ix_products_sub_group_trgm` (migration
   `0043_sub_group_search_index`).
6. Skip the catalog scan in dashboard activity when categories are not
   requested, compute the report category lookup once per request, and defer
   the analysis-history `content` column from list queries.
7. Frontend: load Recharts charts, the product cardex chart, and the dashboard
   PDF report builder dynamically; cancel superseded report/cardex/activity
   requests with `AbortController`; fetch dashboard settings, summary, and sync
   statuses in parallel (refetching the summary only when the stored threshold
   differs from the default); use prefix sums for windowed table scrolling; and
   disable font preloading so only used IRANYekanX weights are fetched.

## Consequences

- Repeated report/cardex/dashboard reads within 30 seconds avoid upstream
  Parsina calls; data can be up to 30 seconds old on those read paths.
- Parallel detail fetching reduces wall-clock latency on large windows while
  keeping the upstream request rate bounded.
- The initial products page and dashboard load fewer rows and ship less
  JavaScript; chart chunks load on demand.
- Production needs migration `0043_sub_group_search_index` applied before the
  API starts.
