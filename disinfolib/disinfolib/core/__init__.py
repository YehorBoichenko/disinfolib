"""
Ядро бібліотеки disinfolib.

Публічні класи ядра доступні через прямий імпорт з їхніх модулів:
    from disinfolib.core.broker import DisinfoBroker
    from disinfolib.core.event_bus import EventBus
    from disinfolib.core.pipeline import AnalysisPipeline
    from disinfolib.core.stream_engine import StreamEngine

LanguageDetector реекспортується тут бо не має кільцевих залежностей.
"""

from .language_detector import LanguageDetector

__all__ = ["LanguageDetector"]
