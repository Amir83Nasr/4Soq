# Editable per-analysis system prompts

## Context

ADR 052 moved product, dashboard, and report analysis instructions into three
hardcoded server-side system prompts. Changing their wording required a code
release, so the owner could not tune tone or structure from the panel.

## Decision

- Store one optional system prompt per analysis on the `ai_config` singleton
  row: `product_system_prompt`, `dashboard_system_prompt`, and
  `report_system_prompt` (migration `0042_editable_analysis_prompts`).
- `GET /ai/settings` returns the effective prompt for each analysis: the stored
  value when set, otherwise the built-in default from
  `app/services/analysis_prompts.py`. `PUT /ai/settings` accepts partial updates;
  an empty or whitespace-only value clears the override and restores the default.
- The AI settings page shows three textareas so a management account can edit
  and save each prompt. The connection fields (base URL, model id, write-only
  API key) are unchanged.
- The report prompt is shared by sale and purchase reports; the report kind and
  label come from the JSON data block (`report.kind`, `report.label`).
- The user message remains the bounded JSON data block only; the client never
  supplies arbitrary prompt text on analysis routes.
- Each analysis route resolves its effective prompt server-side and passes it to
  `AIService.stream`.

## Consequences

- Prompt wording can be changed without a deploy; clearing a field returns to
  the maintained default.
- The built-in prompts remain the safe baseline and are covered by tests.
- Migration `0042_editable_analysis_prompts` is the new Alembic head.
