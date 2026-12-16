# Per-analysis server system prompts

## Context

One admin-managed shared system prompt in the AI settings was prepended to
every completion. Product, dashboard, and filtered report analyses have
different data and decision needs, so one shared prompt could not serve all
three well, and the settings page invited admins to write prompt text.

## Decision

- Remove the `system_prompt` field from AI settings (UI, API schema, and the
  `ai_config` table via migration `0041_drop_ai_system_prompt`). The settings
  page now only holds the base URL, model id, and write-only API key.
- Each analysis builds its own server-side system prompt in
  `app/services/analysis_prompts.py`, containing the role, output sections, and
  style rules. The user message carries only the bounded JSON data block.
- `AIService.complete` and `AIService.stream` accept an explicit
  `system_prompt` argument; generic test/connection calls send no system
  prompt.
- Output rules ask for concise, separated sections: one heading per line,
  at most three short single-line bullets per section, short lines, and no
  markdown, tables, or filler.

## Consequences

- Admins can no longer change AI behavior from the UI; prompt changes ship
  with code and are reviewed/tested with it.
- Saved analyses render consistently across all three contexts.
- Migration `0041_drop_ai_system_prompt` is the new Alembic head.
