"""Persistence for web-app conversations and agent run logs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, select

from database.models import ChatMessage, Conversation
from database.session import session_factory


def _now() -> datetime:
    return datetime.now(timezone.utc)


def list_conversations(client_id: str, limit: int = 50) -> list[dict[str, Any]]:
    with session_factory() as session:
        rows = session.scalars(
            select(Conversation)
            .where(Conversation.client_id == client_id)
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        ).all()
        return [
            {"id": row.id, "title": row.title, "updated_at": row.updated_at.isoformat()}
            for row in rows
        ]


def get_conversation(conversation_id: str, client_id: str) -> Conversation | None:
    with session_factory() as session:
        row = session.get(Conversation, conversation_id)
        return row if row is not None and row.client_id == client_id else None


def create_conversation(client_id: str, title: str) -> Conversation:
    with session_factory() as session:
        row = Conversation(id=str(uuid4()), client_id=client_id, title=title[:160] or "New chat")
        session.add(row)
        session.commit()
        return row


def add_message(conversation_id: str, role: str, content: str, payload: dict[str, Any] | None = None) -> int:
    with session_factory() as session:
        message = ChatMessage(
            conversation_id=conversation_id,
            role=role,
            content=content,
            payload_json=json.dumps(payload or {}, default=str),
        )
        session.add(message)
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.updated_at = _now()
        session.commit()
        return message.id


def messages(conversation_id: str) -> list[dict[str, Any]]:
    with session_factory() as session:
        rows = session.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.id)
        ).all()
        return [
            {
                "id": row.id,
                "role": row.role,
                "content": row.content,
                "payload": json.loads(row.payload_json or "{}"),
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]


def recent_turns(conversation_id: str, limit: int = 6) -> list[dict[str, str]]:
    with session_factory() as session:
        rows = session.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.id.desc())
            .limit(limit)
        ).all()
        return [{"role": row.role, "content": row.content} for row in reversed(rows)]


def delete_conversation(conversation_id: str, client_id: str) -> bool:
    with session_factory() as session:
        row = session.get(Conversation, conversation_id)
        if row is None or row.client_id != client_id:
            return False
        session.execute(delete(ChatMessage).where(ChatMessage.conversation_id == conversation_id))
        session.delete(row)
        session.commit()
        return True


def stats() -> dict[str, int]:
    from sqlalchemy import func

    with session_factory() as session:
        return {
            "conversations": session.scalar(select(func.count()).select_from(Conversation)) or 0,
            "messages": session.scalar(select(func.count()).select_from(ChatMessage)) or 0,
        }
