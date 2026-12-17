# ADR 057 — Panel chat assistant

Date: 2026-12-18

## Status

Accepted.

## Context

The panel already ships streamed AI analyses for one product, a dashboard
window, and a filtered report, each with a fixed server-built context. Operators
also need a free-form chat where they can ask about the catalog, sales,
inventory, competitors, sale plans, and settings in one place, with tasks
living in the sidebar and the header breadcrumb staying Persian.

The client must not be able to inject prompt text, arbitrary data, credentials,
or secrets into the model. The provider is the owner-managed OpenAI-compatible
endpoint from [ADR 035](035-ai-provider-foundation.md); the archived prompts and
stored reports stay untouched.

## Decision

1. Add a **«دستیار هوشمند»** sidebar entry in the اصلی group at `/assistant`
   for management accounts (`owner`/`admin`). Viewers never see the entry and
   the page redirects them to the dashboard. The route is added to the existing
   breadcrumb label map so the header breadcrumb reads «دستیار هوشمند».
2. Add `POST /api/v1/ai/chat` (`require_admin`) returning the existing SSE
   `delta`/`done`/`error` stream. The request carries only a bounded
   `messages` list (`user`/`assistant`, at most 40 messages, 8,000 characters
   each, 32,000 total, last message from the user). No prompt, system message,
   or data is accepted from the client.
3. The server builds one bounded, privacy-safe JSON panel snapshot on each
   request and places it in the system prompt behind the same data-only guard
   used by the analyses:
   - 30-day dashboard activity, previous-period comparison, catalog overview,
     stock alerts, and the largest fresh competitor price gaps (reusing
     `DashboardAnalysisService`);
   - per-section group/brand breakdowns, current settings, sale plans, and
     categories;
   - active products matching keywords normalized from the latest user message
     (name or SKU, up to 12) with price, stock, VAT, pricing mode, and fresh
     competitor prices converted to Toman.
     No AI credentials, user accounts, backup data, invoice counterparties, or
     competitor URLs leave the backend.
4. The provider receives at most the last 24 conversation messages. Replies are
   not persisted: the conversation lives in the page state and «گفتگوی جدید»
   clears it. Closing the page or stopping generation aborts the stream.
5. The chat UI uses the shadcn chat primitives added to `packages/ui`
   (`message`, `bubble`, `message-scroller`, `input-group`) with the shared
   Markdown renderer for assistant replies, suggestions for empty state,
   copy/retry/stop controls, and RTL layout. The `@shadcn/react` dependency
   backs the message scroller.
6. The assistant system prompt is built in; the owner-only AI settings keep
   the three analysis prompts and the model/connection fields unchanged.

## Alternatives

- **Client-supplied system prompts or page data**: rejected. It would let any
  admin inject instructions or sensitive data into the model call and diverge
  from the server-built context rule of the other AI features.
- **Persisting chat conversations**: deferred. It needs a table, per-account
  access rules, retention, and delete endpoints; the first version keeps the
  conversation in the browser tab.
- **Tool calling for ad-hoc queries**: deferred. The OpenAI-compatible gateway
  has no single tool-calling contract across providers, while a bounded
  snapshot plus keyword product matching answers the supported questions with
  predictable latency and tests.
- **Public to viewers as read-only**: rejected. Generating a reply spends
  billable model tokens, matching the analysis-generation role split in
  [ADR 040](040-admin-ai-settings-single-model.md).

## Consequences

- Management accounts can ask natural-language questions about live panel data
  from the sidebar; viewers get 401/403 from the API and no route access.
- Each chat turn builds a fresh panel snapshot, including the same live invoice
  activity source as the dashboard analysis, so answers reflect current data but
  the request starts after the context is assembled.
- Product questions are covered when the message contains searchable name/SKU
  keywords; answers for products outside the matched set fall back to asking
  for a clearer name or code instead of guessing.
- The committed OpenAPI snapshot gains `POST /api/v1/ai/chat` and its request
  schemas.
