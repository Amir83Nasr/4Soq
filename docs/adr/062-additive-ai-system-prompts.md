# ADR 062 — Additive AI system prompts over built-in defaults

Date: 2026-12-19

## Status

Accepted. Supersedes the prompt-replacement model of
[ADR 053](053-editable-analysis-system-prompts.md),
[ADR 058](058-editable-assistant-system-prompt.md), and
[ADR 061](061-purchase-report-inventory-analysis.md) for all five AI features
(product analysis, dashboard analysis, sales-report analysis, purchase-report
analysis, and the assistant chat). Field names, storage columns, limits, and
owner-only access stay unchanged.

## Context

Each AI feature had a built-in system prompt in
`apps/api/app/services/analysis_prompts.py` and an editable settings field on
`ai_config` that replaced it. The settings form prefilled each field with the
effective built-in prompt, so saving settings could store a full copy of the
built-in prompt verbatim. That created two competing sources for the same
prompt: later improvements to the built-in prompt did not reach installations
that had saved a copy, and it was unclear which text was actually sent.

The built-in prompts encode the server-built context field names and the
output structure the panel renders. Letting the settings field replace them
entirely also allowed an edit to break that contract, while the prompt itself
could still drift from the data schema shipped in code.

## Decision

1. The built-in system prompt of each feature is always sent. It remains the
   single maintained base for the role, data-field guide, number/date rules,
   output header, and section structure.
2. The five settings fields (`product_system_prompt`,
   `dashboard_system_prompt`, `report_system_prompt`,
   `purchase_report_system_prompt`, `assistant_system_prompt`) now mean
   optional additional instructions. A non-empty stored value is appended to
   the end of the built-in prompt under an explicit guard stating that the
   base data and formatting rules still apply. An empty value adds nothing.
3. `GET /api/v1/ai/settings` and `PUT /api/v1/ai/settings` return and accept
   only the stored additional instructions (empty string when unset), so the
   settings form starts empty instead of echoing the built-in prompt.
4. Stored values that are verbatim copies of a current or legacy built-in
   prompt (normalizing line endings) are treated as unset, preventing the base
   prompt from being duplicated. No schema migration is required; genuine
   custom instructions already stored remain active as additional
   instructions.
5. The settings labels change from «دستور سیستمی …» to «دستورهای تکمیلی …»
   and the form explains that these texts extend, never replace, the built-in
   prompt.

## Alternatives

- **Keep replacement with built-in fallback**: rejected; the two-source
  confusion and hidden drift remain.
- **Move the full prompt into the database with a seeded migration and no
  built-in default**: rejected; prompts encode the context schema and output
  structure, so every data change would need a data migration, older
  installations would drift, and an editor could break the contract with no
  maintained base to reset to.

## Consequences

- Prompt improvements in code take effect immediately for every installation
  without touching the database, while owner/admin tuning is preserved as
  additive instructions.
- The OpenAPI snapshot and settings UI copy describe additional instructions;
  the settings textareas no longer contain the full built-in prompt.
- Legacy built-in prompt copies remain in the database harmlessly; the
  service ignores them on read.
