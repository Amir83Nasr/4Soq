# ADR 063 — Persisted per-user assistant conversations

Date: 2026-12-21

## Status

Accepted. Supersedes item 4 of [ADR 057](057-assistant-chat.md) for conversation
persistence. Access remains management-only (`owner`/`admin`).

## Context

ADR 057 kept panel assistant chats strictly in browser tab memory so the first
version avoided per-account tables, access rules, and deletion endpoints. In
practice, operators run long analytical conversations and need to save a chat
under a custom title, revisit it later from a history view, rename or delete it,
and continue asking follow-up questions from where the conversation ended.

Unlike [ADR 051](051-named-analysis-history.md)'s shared analysis snapshots,
assistant chats are personal working threads for each management account.

## Decision

1. Add two normalized tables via migration `0047_assistant_conversations`:
   - `assistant_conversations`: `id`, `admin_id` (`FK admins.id ON DELETE CASCADE`,
     not null), `title` (`String(200)`), `model_id` (nullable), `message_count`,
     `created_at`, and `updated_at`, indexed by `(admin_id, updated_at)`.
   - `assistant_messages`: `id`, `conversation_id`
     (`FK assistant_conversations.id ON DELETE CASCADE`), `role`
     (`user`/`assistant`), `content` (`Text`), `status` (`done`/`stopped`),
     `model_id` (nullable), and `created_at`.
2. Exclude `assistant_conversations` and `assistant_messages` from backup data
   dumps alongside `admin_sessions`, because they are bound to environment-local
   `admins` rows that are not part of shop-data restore.
3. Expose per-user CRUD endpoints under `/api/v1/ai/assistant/conversations`
   guarded by `require_admin`:
   - `GET /api/v1/ai/assistant/conversations` (optional `q` title filter,
     metadata only, newest `updated_at` first, scoped to the current admin);
   - `GET /api/v1/ai/assistant/conversations/{id}` (full message list, `404` if
     missing or owned by another account);
   - `POST /api/v1/ai/assistant/conversations` (manual save of the current
     conversation with an optional title derived from the first user message);
   - `PATCH /api/v1/ai/assistant/conversations/{id}` (rename title);
   - `DELETE /api/v1/ai/assistant/conversations/{id}` (idempotent `204`, only
     deletes the caller's own row).
4. Extend `POST /api/v1/ai/chat` with an optional `conversation_id`. New chats
   stay transient until explicitly saved. Once saved or reopened from history,
   each follow-up turn persists the new user message (avoiding duplicates on
   retry) and persists the completed assistant reply via the existing
   `_stream_events(..., on_complete=...)` write-session pattern. Failed turns
   are never saved; provider requests continue to receive only the bounded
   recent window (last 24 messages) built against a fresh live panel snapshot.
5. In `/assistant`, keep the full chat width and add «ذخیره گفتگو» and
   «تاریخچه» controls to the page header. «تاریخچه» opens a `Sheet` listing
   the caller's saved conversations with search, inline rename, inline delete
   confirmation, and one-click resume into the active chat view.

## Alternatives

- **Shared history across all admins**: rejected. Operators asked for personal
  ownership so each account sees and manages only its own threads.
- **Auto-save every chat on the first message**: rejected. Manual save keeps
  quick throwaway questions out of history, while saved chats automatically
  persist subsequent follow-up turns.
- **Store messages as a single JSON column**: rejected. Normalized rows keep
  list queries lightweight and make appending new turns simple and atomic.
- **Persistent left sidebar inside `/assistant`**: rejected. A `Sheet` preserves
  the chat card width for wide Markdown tables on desktop and matches mobile RTL
  navigation patterns.

## Consequences

- Each `owner`/`admin` can save, search, reopen, continue, rename, and delete
  their own conversations across page reloads and sessions.
- Deleting an admin account cascades and removes that account's saved chats.
- One admin cannot read, rename, continue, or delete another admin's thread.
- Stored chats do not persist the transient live panel JSON snapshot; resuming
  an old conversation answers against current panel data.
- The OpenAPI snapshot gains the `/api/v1/ai/assistant/conversations` routes and
  the optional `conversation_id` field on `POST /api/v1/ai/chat`.
