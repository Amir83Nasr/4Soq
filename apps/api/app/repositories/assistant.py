"""Assistant conversation repository — direct per-admin DB queries."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.assistant import (
    ASSISTANT_ROLE_ASSISTANT,
    ASSISTANT_STATUS_DONE,
    AssistantConversation,
    AssistantMessage,
)


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AssistantConversationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_for_admin(
        self,
        admin_id: int,
        *,
        query: str = "",
        limit: int = 100,
    ) -> list[AssistantConversation]:
        stmt = select(AssistantConversation).where(AssistantConversation.admin_id == admin_id)
        term = query.strip()
        if term:
            stmt = stmt.where(
                AssistantConversation.title.ilike(f"%{_escape_like(term)}%", escape="\\")
            )
        stmt = stmt.order_by(
            AssistantConversation.updated_at.desc(),
            AssistantConversation.id.desc(),
        ).limit(max(limit, 1))
        return list(self._session.execute(stmt).scalars())

    def get_for_admin(
        self,
        conversation_id: int,
        admin_id: int,
    ) -> AssistantConversation | None:
        return self._session.execute(
            select(AssistantConversation).where(
                AssistantConversation.id == conversation_id,
                AssistantConversation.admin_id == admin_id,
            )
        ).scalar_one_or_none()

    def list_messages(self, conversation_id: int) -> list[AssistantMessage]:
        return list(
            self._session.execute(
                select(AssistantMessage)
                .where(AssistantMessage.conversation_id == conversation_id)
                .order_by(AssistantMessage.id.asc())
            ).scalars()
        )

    def get_last_message(self, conversation_id: int) -> AssistantMessage | None:
        return self._session.execute(
            select(AssistantMessage)
            .where(AssistantMessage.conversation_id == conversation_id)
            .order_by(AssistantMessage.id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def create(
        self,
        *,
        admin_id: int,
        title: str,
        model_id: str | None,
        messages: Sequence[tuple[str, str, str, str | None]],
        now: datetime,
    ) -> tuple[AssistantConversation, list[AssistantMessage]]:
        conversation = AssistantConversation(
            admin_id=admin_id,
            title=title,
            model_id=model_id,
            message_count=len(messages),
            created_at=now,
            updated_at=now,
        )
        self._session.add(conversation)
        self._session.flush()

        saved_messages: list[AssistantMessage] = []
        for role, content, status, msg_model in messages:
            row = AssistantMessage(
                conversation_id=conversation.id,
                role=role,
                content=content,
                status=status,
                model_id=msg_model,
                created_at=now,
            )
            self._session.add(row)
            saved_messages.append(row)
        self._session.flush()
        return conversation, saved_messages

    def append_message(
        self,
        *,
        conversation_id: int,
        admin_id: int,
        role: str,
        content: str,
        status: str = ASSISTANT_STATUS_DONE,
        model_id: str | None = None,
        now: datetime,
    ) -> AssistantMessage | None:
        conversation = self.get_for_admin(conversation_id, admin_id)
        if conversation is None:
            return None
        row = AssistantMessage(
            conversation_id=conversation.id,
            role=role,
            content=content,
            status=status,
            model_id=model_id if role == ASSISTANT_ROLE_ASSISTANT else None,
            created_at=now,
        )
        self._session.add(row)
        conversation.message_count += 1
        conversation.updated_at = now
        if role == ASSISTANT_ROLE_ASSISTANT and model_id:
            conversation.model_id = model_id
        self._session.flush()
        return row

    def update_title(
        self,
        conversation_id: int,
        admin_id: int,
        *,
        title: str,
        now: datetime,
    ) -> AssistantConversation | None:
        conversation = self.get_for_admin(conversation_id, admin_id)
        if conversation is None:
            return None
        conversation.title = title
        conversation.updated_at = now
        self._session.flush()
        return conversation

    def delete_for_admin(self, conversation_id: int, admin_id: int) -> bool:
        conversation = self.get_for_admin(conversation_id, admin_id)
        if conversation is None:
            return False
        self._session.delete(conversation)
        self._session.flush()
        return True

    def delete_all_for_admin(self, admin_id: int) -> None:
        conversation_ids = select(AssistantConversation.id).where(
            AssistantConversation.admin_id == admin_id
        )
        self._session.execute(
            delete(AssistantMessage).where(AssistantMessage.conversation_id.in_(conversation_ids))
        )
        self._session.execute(
            delete(AssistantConversation).where(AssistantConversation.admin_id == admin_id)
        )
        self._session.flush()
