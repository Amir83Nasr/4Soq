# ADR 058 — Editable assistant chat system prompt

Date: 2026-12-18

## Status

Accepted. Supersedes item 6 of
[ADR 057](057-assistant-chat.md) for the assistant system prompt. Owner-only
access to AI settings stays as decided in
[ADR 052](052-owner-only-ai-settings-and-backend-security-hardening.md).

## Context

ADR 057 shipped the panel chat assistant with a built-in system prompt, while
the product, dashboard, and report analyses already let the owner edit their
system prompts from `/settings/ai` (stored on the `ai_config` row with built-in
defaults). The owner needs the same control for the assistant so its role,
tone, and answer rules can be tuned without a code release.

The chat request is different from the analyses: the server builds a live
panel data snapshot on every turn and appends it behind the shared data-only
guard. A custom prompt must be able to change the instruction block without
removing that server-owned data block.

## Decision

1. Add `ai_config.assistant_system_prompt` (`Text`, not null, default empty)
   through migration `0044_assistant_system_prompt`. An empty stored value falls
   back to the built-in `ASSISTANT_SYSTEM_PROMPT`.
2. Expose the effective prompt as `assistant_system_prompt` on
   `GET`/`PUT /api/v1/ai/settings` with the same owner-only guard, 20,000
   character limit, trimming, and empty-restores-default rule as the three
   analysis prompts.
3. An override replaces only the instruction block. The server still appends
   the data-only guard and the freshly built JSON panel snapshot after it, so
   the client can never control the data context.
4. Add a fourth textarea, «دستور سیستمی دستیار هوشمند», to the AI settings form
   beside the product, dashboard, and report prompts, with a hint explaining
   that panel data is appended automatically.

## Alternatives

- **Reuse one of the analysis prompt fields**: rejected. Each feature keeps its
  own prompt so editing product analysis cannot silently change chat behavior.
- **Let the custom prompt replace the whole system message including data**:
  rejected. The panel snapshot is server-owned context; removing the guard
  would let arbitrary prompt text blur data and instructions.
- **Environment-only default override**: rejected. The owner already edits AI
  behavior from the panel; keeping one configuration path avoids a redeploy.

## Consequences

- The owner can customize the assistant's behavior from `/settings/ai`
  alongside the analysis prompts; clearing the field restores the built-in
  default.
- The chat route reads the effective prompt per request, so edits apply to the
  next message without a restart.
- The committed OpenAPI snapshot and AI settings UI gain the new field.
