"""Persisted per-user assistant conversations service."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from app.models.assistant import (
    ASSISTANT_ROLE_ASSISTANT,
    ASSISTANT_ROLE_USER,
    ASSISTANT_STATUS_DONE,
)
from app.models.base import utcnow
from app.repositories import AssistantConversationRepository
from app.schemas import (
    AssistantConversationCreateIn,
    AssistantConversationItemOut,
    AssistantConversationOut,
    AssistantConversationUpdateIn,
    AssistantMessageOut,
    AssistantSavedMessageIn,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

DEFAULT_CONVERSATION_TITLE = "گفتگوی ذخیره‌شده"
AUTO_TITLE_MAX_CHARS = 80
_WHITESPACE_RE = re.compile(r"\s+")


def derive_conversation_title(messages: Sequence[AssistantSavedMessageIn]) -> str:
    """Build a short default title from the first user message."""
    source = next(
        (message.content for message in messages if message.role == ASSISTANT_ROLE_USER),
        messages[0].content if messages else "",
    )
    collapsed = _WHITESPACE_RE.sub(" ", source).strip()
    if not collapsed:
        return DEFAULT_CONVERSATION_TITLE
    if len(collapsed) <= AUTO_TITLE_MAX_CHARS:
        return collapsed
    return f"{collapsed[: AUTO_TITLE_MAX_CHARS - 1].rstrip()}…"


class AssistantConversationService:
    """Per-admin CRUD and message appending for saved assistant chats.

    The caller owns the transaction: request handlers commit through their
    dependency, and streaming callbacks commit their own short write session.
    """

    def __init__(self, session: Session) -> None:
        self._repo = AssistantConversationRepository(session)

    def list(
        self,
        admin_id: int,
        *,
        query: str = "",
        limit: int = 100,
    ) -> list[AssistantConversationItemOut]:
        rows = self._repo.list_for_admin(admin_id, query=query, limit=limit)
        return [AssistantConversationItemOut.model_validate(row) for row in rows]

    def exists_for_admin(self, conversation_id: int, admin_id: int) -> bool:
        return self._repo.get_for_admin(conversation_id, admin_id) is not None

    def get(self, conversation_id: int, admin_id: int) -> AssistantConversationOut | None:
        conversation = self._repo.get_for_admin(conversation_id, admin_id)
        if conversation is None:
            return None
        messages = self._repo.list_messages(conversation.id)
        return AssistantConversationOut(
            id=conversation.id,
            title=conversation.title,
            model_id=conversation.model_id,
            message_count=conversation.message_count,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            messages=[AssistantMessageOut.model_validate(msg) for msg in messages],
        )

    def create(
        self,
        admin_id: int,
        payload: AssistantConversationCreateIn,
    ) -> AssistantConversationOut:
        now = utcnow()
        title = payload.title or derive_conversation_title(payload.messages)
        prepared: list[tuple[str, str, str, str | None]] = []
        last_model: str | None = None
        for message in payload.messages:
            if message.role == ASSISTANT_ROLE_USER:
                prepared.append((ASSISTANT_ROLE_USER, message.content, ASSISTANT_STATUS_DONE, None))
            else:
                prepared.append(
                    (ASSISTANT_ROLE_ASSISTANT, message.content, message.status, message.model_id)
                )
                if message.model_id:
                    last_model = message.model_id

        conversation, saved_messages = self._repo.create(
            admin_id=admin_id,
            title=title,
            model_id=last_model,
            messages=prepared,
            now=now,
        )
        return AssistantConversationOut(
            id=conversation.id,
            title=conversation.title,
            model_id=conversation.model_id,
            message_count=conversation.message_count,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            messages=[AssistantMessageOut.model_validate(msg) for msg in saved_messages],
        )

    def rename(
        self,
        conversation_id: int,
        admin_id: int,
        payload: AssistantConversationUpdateIn,
    ) -> AssistantConversationItemOut | None:
        conversation = self._repo.update_title(
            conversation_id,
            admin_id,
            title=payload.title,
            now=utcnow(),
        )
        return (
            AssistantConversationItemOut.model_validate(conversation)
            if conversation is not None
            else None
        )

    def delete(self, conversation_id: int, admin_id: int) -> None:
        self._repo.delete_for_admin(conversation_id, admin_id)

    def append_user_turn(
        self,
        conversation_id: int,
        admin_id: int,
        content: str,
    ) -> bool:
        """Append the latest user message unless retrying the exact same turn."""
        if self._repo.get_for_admin(conversation_id, admin_id) is None:
            return False
        last = self._repo.get_last_message(conversation_id)
        if last is not None and last.role == ASSISTANT_ROLE_USER and last.content == content:
            return True
        return (
            self._repo.append_message(
                conversation_id=conversation_id,
                admin_id=admin_id,
                role=ASSISTANT_ROLE_USER,
                content=content,
                status=ASSISTANT_STATUS_DONE,
                model_id=None,
                now=utcnow(),
            )
            is not None
        )

    def append_assistant_reply(
        self,
        conversation_id: int,
        admin_id: int,
        *,
        content: str,
        model_id: str,
    ) -> datetime | None:
        row = self._repo.append_message(
            conversation_id=conversation_id,
            admin_id=admin_id,
            role=ASSISTANT_ROLE_ASSISTANT,
            content=content,
            status=ASSISTANT_STATUS_DONE,
            model_id=model_id,
            now=utcnow(),
        )
        return row.created_at if row is not None else None
