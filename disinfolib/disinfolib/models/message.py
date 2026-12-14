"""
Модель сирого повідомлення від джерела (до аналізу).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional


@dataclass
class RawMessage:
    """
    Сире повідомлення від джерела даних.

    Створюється колекторами (RSSSource, TelegramSource, ...) і передається
    до пайплайну аналізу.
    """

    # Текстовий зміст (обов'язково)
    text: str

    # Метадані (всі опціональні)
    title: Optional[str] = None
    url: Optional[str] = None
    author: Optional[str] = None
    language_hint: Optional[str] = None       # Підказка від джерела; None = автодетекція

    # Джерело
    source_id: str = ""
    source_type: str = ""                     # "rss" | "telegram" | "kafka" | "custom" | "file"
    source_name: str = ""

    # Часові мітки
    published_at: Optional[datetime] = None
    collected_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    # Унікальний ID повідомлення
    message_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    # Специфічні для джерела поля
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        """Повний текст для аналізу: заголовок + тіло."""
        if self.title:
            return f"{self.title}\n\n{self.text}"
        return self.text

    def is_valid(self) -> bool:
        """Мінімальна валідація: чи є текст достатньо довгим для аналізу."""
        return bool(self.text) and len(self.text.strip()) >= 15

    def __repr__(self) -> str:
        title_short = (self.title or "")[:40]
        return (
            f"RawMessage(src={self.source_name!r}, "
            f"title={title_short!r}, len={len(self.text)})"
        )
