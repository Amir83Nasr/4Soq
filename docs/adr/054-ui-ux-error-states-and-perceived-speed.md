# ADR 054 — UI error states, delete confirmations, and perceived speed

Date: 2026-12-16

## Status

Accepted. Extends the UI/accessibility rules in [AGENTS.md](../../AGENTS.md)
and the motion decisions of [ADR 007](007-sidebar-theme-motion-performance.md).

## Context

A UI review found several places where a failed load rendered an editable
empty/default form or a misleading empty list, allowing a save to overwrite
real settings or hiding an existing competitor link. Destructive actions
(delete report, delete competitor link, delete history entry) ran without
confirmation, and delete/restore/logout dialogs focused the destructive button
by default. Several pages gave no feedback while refreshing, route transitions
jumped through generic skeletons, and a few Persian labels missed their ZWNJ or
used raw Toman text in the PDF export. The drawer primitive also kept a
permanent `will-change` and animated layout properties.

## Decision

1. Settings forms render a shared `SettingsLoadError` with retry on load
   failure and never show a savable default form. The backup list and
   competitor-price panel render an error state with retry instead of an empty
   list. Table-columns settings no longer fall back to defaults on failure.
2. Delete actions for AI reports, competitor links, and analysis history use
   inline confirmation plus busy/pending state. Delete, restore, and logout
   dialogs focus the cancel action by default.
3. Perceived-speed feedback: the products page shows a refreshing indicator
   from the store status; the dashboard activity section and mobile report
   filters show an updating indicator; dashboard/report/cardex error banners and
   the dashboard activity error include retry; route-level skeletons are added
   for users, sales plans, backup, settings, and reports.
4. Product detail tabs stay mounted across switches so cardex, links, and
   bounds state survives tab changes. Changing product filters/page resets the
   scroll container to the top; clearing filters uses an outline button.
5. Accessibility: table rows have visible focus rings, dialog tab lists have
   labels, dialog/sheet close controls and sidebar labels use Persian text,
   the search placeholder uses Persian ZWNJ, and low-contrast placeholders are
   raised.
6. Copy/formatting: raw Toman in the dashboard PDF uses `<TomanGlyph />`, the
   cancelled-invoice count uses Persian digits, and missing ZWNJ / the
   `پارسینا` spelling are corrected in UI copy.
7. Motion: the drawer no longer has permanent `will-change` or animates layout
   props, the sheet animates only transform/opacity, and sidebar menu buttons
   only transition colour properties.

## Consequences

- Failed settings reads can no longer silently overwrite stored values.
- Destructive actions require an explicit second press; accidental Enter on a
  dialog no longer confirms.
- Refreshes and route transitions show local feedback instead of stale or
  blank content.
- Filter state still lives in the module store/local state rather than URL
  query parameters; shareable/reloadable filters remain a follow-up.
