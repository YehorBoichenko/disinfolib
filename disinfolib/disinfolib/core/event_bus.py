"""
EventBus — потокобезпечна система підписок на події.

Використовується DisinfoBroker для сповіщення про виявлення
дезінформації, помилки, старт/стоп потоку тощо.

Підтримувані події (стандартні):
    "start"       — потік запущено
    "stop"        — потік зупинено
    "message"     — отримано RawMessage (до аналізу)
    "result"      — є StreamResult (після аналізу)
    "detection"   — виявлено дезінформацію (is_disinformation=True)
    "error"       — помилка в джерелі або аналізаторі

Розробник може підписуватись на будь-яку власну подію.
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


class EventBus:
    """
    Потокобезпечний pub/sub диспетчер подій.

    Приклади:
        bus = EventBus()

        # Підписка через метод
        bus.on("detection", lambda event: print(event.title))

        # Підписка через декоратор
        @bus.on("detection")
        def handler(event):
            print(event.title)

        # Відписка
        bus.off("detection", handler)

        # Публікація
        bus.emit("detection", stream_result)
    """

    def __init__(self) -> None:
        self._handlers: Dict[str, List[Callable]] = defaultdict(list)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # Підписка                                                             #
    # ------------------------------------------------------------------ #

    def on(
        self,
        event: str,
        handler: Optional[Callable] = None,
    ) -> Callable:
        """
        Підписатись на подію.

        Може використовуватись як звичайний метод або як декоратор:

            bus.on("detection", my_handler)

            @bus.on("detection")
            def my_handler(event): ...

        Args:
            event:   Назва події.
            handler: Функція-обробник. Якщо None — повертає декоратор.

        Returns:
            handler (або декоратор якщо handler=None).
        """
        if handler is None:
            # Використовується як декоратор
            def decorator(fn: Callable) -> Callable:
                self._register(event, fn)
                return fn
            return decorator

        self._register(event, handler)
        return handler

    def _register(self, event: str, handler: Callable) -> None:
        with self._lock:
            if handler not in self._handlers[event]:
                self._handlers[event].append(handler)
                logger.debug("EventBus: підписка на '%s' (%s)", event, handler.__name__ if hasattr(handler, '__name__') else repr(handler))

    # ------------------------------------------------------------------ #
    # Відписка                                                             #
    # ------------------------------------------------------------------ #

    def off(self, event: str, handler: Optional[Callable] = None) -> None:
        """
        Відписатись від події.

        Args:
            event:   Назва події.
            handler: Обробник для видалення. Якщо None — видаляються всі
                     обробники для цієї події.
        """
        with self._lock:
            if handler is None:
                self._handlers.pop(event, None)
                logger.debug("EventBus: видалено всі обробники '%s'", event)
            else:
                handlers = self._handlers.get(event, [])
                self._handlers[event] = [h for h in handlers if h is not handler]
                logger.debug("EventBus: відписано від '%s'", event)

    # ------------------------------------------------------------------ #
    # Публікація                                                           #
    # ------------------------------------------------------------------ #

    def emit(self, event: str, *args: Any, **kwargs: Any) -> None:
        """
        Публікує подію — викликає всі зареєстровані обробники.

        Обробники викликаються синхронно в поточному потоці.
        Виключення в обробнику логуються але не зупиняють решту.

        Args:
            event: Назва події.
            *args, **kwargs: Аргументи для обробників.
        """
        with self._lock:
            handlers = list(self._handlers.get(event, []))

        for handler in handlers:
            try:
                handler(*args, **kwargs)
            except Exception as exc:
                logger.warning(
                    "EventBus: помилка в обробнику '%s' → %s: %s",
                    event,
                    handler.__name__ if hasattr(handler, '__name__') else repr(handler),
                    exc,
                )

    # ------------------------------------------------------------------ #
    # Інтроспекція                                                         #
    # ------------------------------------------------------------------ #

    def listeners(self, event: str) -> List[Callable]:
        """Повертає список обробників для події."""
        with self._lock:
            return list(self._handlers.get(event, []))

    def events(self) -> List[str]:
        """Повертає список подій, на які є підписки."""
        with self._lock:
            return [e for e, h in self._handlers.items() if h]

    def clear(self) -> None:
        """Видаляє всі підписки."""
        with self._lock:
            self._handlers.clear()

    def __repr__(self) -> str:
        with self._lock:
            counts = {e: len(h) for e, h in self._handlers.items() if h}
        return f"EventBus(events={counts})"
