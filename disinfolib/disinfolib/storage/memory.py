"""
InMemoryStorage — зберігає StreamResult у пам'яті.

Призначення: тести, short-lived аналіз, debug.
НЕ зберігає дані між перезапусками.
"""

from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional

from disinfolib.models.result import StreamResult
from disinfolib.storage.base import BaseStorage


class InMemoryStorage(BaseStorage):
    """
    Зберігає результати у список у пам'яті.

    Приклад:
        storage = InMemoryStorage()
        broker.add_storage(storage)

        # Після стрімінгу:
        results = storage.results
        disinformation = storage.disinformation_results
        print(storage.count())
    """

    def __init__(self, max_size: Optional[int] = None) -> None:
        """
        Ініціалізація.

        Args:
            max_size: Максимальна кількість збережених результатів.
                      None = без обмеження. При перевищенні — FIFO.
        """
        super().__init__()
        self.max_size = max_size
        self._results: List[StreamResult] = []
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # BaseStorage API                                                      #
    # ------------------------------------------------------------------ #

    def save(self, result: StreamResult) -> None:
        """Зберігає StreamResult у список."""
        with self._lock:
            self._results.append(result)
            if self.max_size is not None and len(self._results) > self.max_size:
                self._results.pop(0)   # FIFO

    def query(
        self,
        limit: int = 100,
        offset: int = 0,
        only_disinformation: bool = False,
        source_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Повертає збережені записи як список dict."""
        with self._lock:
            items = list(self._results)

        if only_disinformation:
            items = [r for r in items if r.is_disinformation]
        if source_id:
            items = [r for r in items if r.source_id == source_id]

        # Сортування: новіші першими
        items = sorted(items, key=lambda r: r.collected_at, reverse=True)
        items = items[offset: offset + limit]
        return [r.to_dict() for r in items]

    def count(self) -> int:
        with self._lock:
            return len(self._results)

    def clear(self) -> None:
        """Очищає всі збережені результати."""
        with self._lock:
            self._results.clear()

    def close(self) -> None:
        super().close()
        # Результати залишаються в пам'яті — їх можна прочитати після close()

    # ------------------------------------------------------------------ #
    # Додаткові властивості                                                #
    # ------------------------------------------------------------------ #

    @property
    def results(self) -> List[StreamResult]:
        """Всі збережені StreamResult (snapshot)."""
        with self._lock:
            return list(self._results)

    @property
    def disinformation_results(self) -> List[StreamResult]:
        """Тільки виявлена дезінформація (snapshot)."""
        with self._lock:
            return [r for r in self._results if r.is_disinformation]

    @property
    def disinformation_rate(self) -> float:
        """Частка дезінформації (0.0–1.0)."""
        with self._lock:
            total = len(self._results)
            if total == 0:
                return 0.0
            dis = sum(1 for r in self._results if r.is_disinformation)
            return round(dis / total, 4)

    def stats(self) -> Dict[str, Any]:
        """Базова статистика."""
        with self._lock:
            results = list(self._results)

        total = len(results)
        dis_count = sum(1 for r in results if r.is_disinformation)
        avg_score = (
            round(sum(r.score for r in results) / total, 4) if total > 0 else 0.0
        )

        by_source: Dict[str, int] = {}
        by_language: Dict[str, int] = {}
        for r in results:
            by_source[r.source_id] = by_source.get(r.source_id, 0) + 1
            lang = r.result.language if r.result else ""
            by_language[lang] = by_language.get(lang, 0) + 1

        return {
            "total": total,
            "disinformation_count": dis_count,
            "disinformation_rate": round(dis_count / total, 4) if total > 0 else 0.0,
            "avg_score": avg_score,
            "by_source": by_source,
            "by_language": by_language,
        }

    def __repr__(self) -> str:
        return (
            f"InMemoryStorage(count={self.count()}, "
            f"max_size={self.max_size}, closed={self._closed})"
        )
