"""
AnalysisPipeline — конвертує RawMessage в StreamResult.

Обгортає TextAnalyzer і відповідає за:
- Виклик аналізу (sync та async)
- Перетворення RawMessage → StreamResult
- Обробку помилок аналізу (не роняє весь потік)
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

# Lazy — щоб уникнути кільцевого імпорту (core ← analysis ← core)
if TYPE_CHECKING:
    from disinfolib.analysis.text_analyzer import TextAnalyzer

from disinfolib.config.schema import DisinfoConfig
from disinfolib.models.message import RawMessage
from disinfolib.models.result import AnalysisResult, StreamResult

logger = logging.getLogger(__name__)


class AnalysisPipeline:
    """
    Пайплайн аналізу: RawMessage → StreamResult.

    Приклад:
        pipeline = AnalysisPipeline(analyzer=TextAnalyzer())
        stream_result = pipeline.process(raw_message)
    """

    def __init__(
        self,
        analyzer: Optional["TextAnalyzer"] = None,
        config: Optional[DisinfoConfig] = None,
    ) -> None:
        """
        Ініціалізація пайплайну.

        Args:
            analyzer: Готовий TextAnalyzer. Якщо None — створюється
                      з config (або з defaults).
            config:   DisinfoConfig. Використовується тільки якщо
                      analyzer=None.
        """
        if analyzer is not None:
            self._analyzer = analyzer
        else:
            # Lazy import — щоб уникнути кільцевого імпорту
            from disinfolib.analysis.text_analyzer import TextAnalyzer
            self._analyzer = TextAnalyzer(config=config)

        self._config = config or self._analyzer._config

    # ------------------------------------------------------------------ #
    # Синхронний API                                                       #
    # ------------------------------------------------------------------ #

    def process(self, msg: RawMessage) -> StreamResult:
        """
        Аналізує RawMessage і повертає StreamResult.

        Ніколи не кидає виключень — помилки аналізу логуються,
        StreamResult повертається з result=None (нульовий score).

        Args:
            msg: Сире повідомлення від джерела.

        Returns:
            StreamResult з результатом аналізу.
        """
        analysis: Optional[AnalysisResult] = None

        if msg.is_valid():
            try:
                analysis = self._analyzer.analyze(
                    msg.full_text,
                    language=msg.language_hint,
                )
            except Exception as exc:
                logger.warning(
                    "Pipeline: помилка аналізу повідомлення %s — %s",
                    msg.message_id,
                    exc,
                )
        else:
            logger.debug(
                "Pipeline: пропускаємо занадто короткий текст (id=%s, len=%d)",
                msg.message_id,
                len(msg.text),
            )

        return self._to_stream_result(msg, analysis)

    # ------------------------------------------------------------------ #
    # Асинхронний API                                                      #
    # ------------------------------------------------------------------ #

    async def aprocess(self, msg: RawMessage) -> StreamResult:
        """
        Асинхронний варіант process().

        Запускає синхронний аналіз у thread executor,
        щоб не блокувати event loop.
        """
        import asyncio
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.process, msg)

    # ------------------------------------------------------------------ #
    # Конвертація                                                          #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _to_stream_result(
        msg: RawMessage,
        analysis: Optional[AnalysisResult],
    ) -> StreamResult:
        """Перетворює RawMessage + AnalysisResult на StreamResult."""
        return StreamResult(
            message_id=msg.message_id,
            source_id=msg.source_id,
            source_type=msg.source_type,
            source_name=msg.source_name,
            title=msg.title,
            text=msg.text,
            url=msg.url,
            author=msg.author,
            published_at=msg.published_at,
            collected_at=msg.collected_at,
            result=analysis,
            extra=msg.extra,
        )

    @property
    def analyzer(self) -> "TextAnalyzer":
        """Прямий доступ до TextAnalyzer."""
        return self._analyzer
