"""
Налаштоване логування для disinfolib.
"""

import logging
import sys
from typing import Optional


_LIBRARY_LOGGER = "disinfolib"


def get_logger(name: str) -> logging.Logger:
    """
    Повертає логер з ієрархією disinfolib.xxx.

    Якщо name вже починається з 'disinfolib', повертає його без змін.
    Інакше приєднує до кореневого логера бібліотеки.
    """
    if not name.startswith(_LIBRARY_LOGGER):
        name = f"{_LIBRARY_LOGGER}.{name}"
    return logging.getLogger(name)


def configure_logging(level: str = "WARNING", handler: Optional[logging.Handler] = None) -> None:
    """
    Налаштовує кореневий логер бібліотеки.

    Викликається автоматично при ініціалізації DisinfoBroker або TextAnalyzer
    з параметром log_level з конфігурації.

    Args:
        level: Рядок рівня: "DEBUG", "INFO", "WARNING", "ERROR".
        handler: Власний handler (якщо None — StreamHandler до stderr).
    """
    root_logger = logging.getLogger(_LIBRARY_LOGGER)

    # Не дублюємо handlers при повторному виклику
    if root_logger.handlers:
        root_logger.setLevel(getattr(logging, level.upper(), logging.WARNING))
        return

    numeric_level = getattr(logging, level.upper(), logging.WARNING)
    root_logger.setLevel(numeric_level)

    if handler is None:
        handler = logging.StreamHandler(sys.stderr)
        handler.setLevel(numeric_level)
        fmt = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        )
        handler.setFormatter(fmt)

    root_logger.addHandler(handler)

    # Не пропускаємо до кореневого логера Python
    root_logger.propagate = False
