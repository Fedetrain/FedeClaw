from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal


@dataclass(slots=True)
class IncomingAttachment:
    attachment_type: Literal["image", "file"]
    telegram_file_id: str
    telegram_file_unique_id: str
    file_name: str
    mime_type: str | None = None
    file_size: int | None = None
    local_path: str | None = None


@dataclass(slots=True)
class IncomingMessage:
    chat_id: int
    user_id: int
    username: str | None
    text: str
    telegram_message_id: int
    attachments: list[IncomingAttachment]
    received_at: datetime

    @classmethod
    def now(
        cls,
        *,
        chat_id: int,
        user_id: int,
        username: str | None,
        text: str,
        telegram_message_id: int,
        attachments: list[IncomingAttachment] | None = None,
    ) -> "IncomingMessage":
        return cls(
            chat_id=chat_id,
            user_id=user_id,
            username=username,
            text=text,
            telegram_message_id=telegram_message_id,
            attachments=attachments or [],
            received_at=datetime.now(timezone.utc),
        )
