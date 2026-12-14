"""
Моделі результатів аналізу дезінформації.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .technique import PropagandaTechnique, get_technique_label


@dataclass
class AnalysisResult:
    """
    Результат аналізу одного тексту.

    Повертається TextAnalyzer.analyze() та кожним Detector.
    """

    # Вхідні дані
    text: str
    language: str                              # ISO 639-1: "uk", "ru", "en"

    # Основний результат
    score: float                               # 0.0 — 1.0
    is_disinformation: bool
    confidence: float                          # Впевненість ensemble (0.0 — 1.0)
    threshold: float                           # Поріг, що використовувався

    # Техніки
    techniques: List[PropagandaTechnique] = field(default_factory=list)

    # Деталі детекторів
    detector_scores: Dict[str, float] = field(default_factory=dict)
    found_markers: List[str] = field(default_factory=list)

    # Пояснення
    explanation: Optional[str] = None

    # Ключові слова (найбільш значущі слова)
    keywords: List[str] = field(default_factory=list)

    # Часова мітка
    processed_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @property
    def technique_names(self) -> List[str]:
        """Короткі коди технік."""
        return [t.value for t in self.techniques]

    @property
    def technique_labels(self) -> List[str]:
        """Людські назви технік українською."""
        return [get_technique_label(t, lang="uk") for t in self.techniques]

    @property
    def priority(self) -> str:
        """Пріоритет для черги обробки (rule_based + ML score до mitigation)."""
        if self.score >= 0.55:
            return "critical"
        if self.score >= 0.35:
            return "high"
        if self.score >= 0.20:
            return "medium"
        return "low"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text[:500] + "..." if len(self.text) > 500 else self.text,
            "language": self.language,
            "score": round(self.score, 4),
            "is_disinformation": self.is_disinformation,
            "confidence": round(self.confidence, 4),
            "threshold": self.threshold,
            "techniques": self.technique_names,
            "technique_labels": self.technique_labels,
            "priority": self.priority,
            "detector_scores": {k: round(v, 4) for k, v in self.detector_scores.items()},
            "found_markers": self.found_markers[:10],
            "explanation": self.explanation,
            "keywords": self.keywords[:10],
            "processed_at": self.processed_at.isoformat(),
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def __repr__(self) -> str:
        flag = "DISINFORMATION" if self.is_disinformation else "clean"
        return (
            f"AnalysisResult({flag}, score={self.score:.3f}, "
            f"lang={self.language}, techniques={self.technique_names})"
        )


@dataclass
class StreamResult:
    """
    Результат події з потоку — повідомлення + аналіз.

    Повертається DisinfoBroker.stream() та broker.astream().
    """

    # Ідентифікація
    message_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    # Метадані джерела
    source_id: str = ""        # "rss_pravda", "telegram_unian"
    source_type: str = ""      # "rss" | "telegram" | "kafka" | "custom" | "file"
    source_name: str = ""      # "Українська правда"

    # Зміст повідомлення
    title: Optional[str] = None
    text: str = ""
    url: Optional[str] = None
    author: Optional[str] = None
    published_at: Optional[datetime] = None
    collected_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    # Результат аналізу (None якщо ще не аналізували)
    result: Optional[AnalysisResult] = None

    # Довільні поля специфічні для джерела
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_disinformation(self) -> bool:
        return self.result.is_disinformation if self.result else False

    @property
    def score(self) -> float:
        return self.result.score if self.result else 0.0

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "message_id": self.message_id,
            "source_id": self.source_id,
            "source_type": self.source_type,
            "source_name": self.source_name,
            "title": self.title,
            "text": self.text[:500] + "..." if len(self.text) > 500 else self.text,
            "url": self.url,
            "author": self.author,
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "collected_at": self.collected_at.isoformat(),
            "extra": self.extra,
        }
        if self.result:
            d["analysis"] = self.result.to_dict()
        return d

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def __repr__(self) -> str:
        flag = "DISINFORMATION" if self.is_disinformation else "clean"
        title_short = (self.title or "")[:40]
        return (
            f"StreamResult({flag}, score={self.score:.3f}, "
            f"src={self.source_name!r}, title={title_short!r})"
        )
