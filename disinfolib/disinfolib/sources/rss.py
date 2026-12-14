"""
RSSSource — джерело даних з RSS/Atom фідів.

Підтримує:
- Один або кілька URL RSS/Atom фідів
- Дедублікацію за хешем (link або title)
- Очищення HTML із вмісту
- Налаштовуваний інтервал опитування
- Підказку мови для кожного фіду
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from datetime import datetime, timezone
from typing import Dict, Iterator, List, Optional, Union

from disinfolib.models.message import RawMessage
from disinfolib.sources.base import BaseSource

logger = logging.getLogger(__name__)


class RSSSource(BaseSource):
    """
    Джерело новин з RSS/Atom фідів.

    Приклад:
        source = RSSSource(
            urls=["https://www.pravda.com.ua/rss/"],
            poll_interval=300,
        )
        for msg in source:
            print(msg.title)

    Для одноразового збору (без нескінченного циклу) — встановити
    poll_interval=0 або one_shot=True.
    """

    source_type = "rss"

    def __init__(
        self,
        urls: Union[str, List[str]],
        *,
        source_id: str = "",
        source_name: str = "",
        poll_interval: int = 300,
        max_articles_per_feed: int = 50,
        language_hint: Optional[str] = None,
        one_shot: bool = False,
        request_timeout: int = 30,
        user_agent: str = "disinfolib/1.0 (+https://github.com/disinfolib)",
    ) -> None:
        """
        Ініціалізація RSSSource.

        Args:
            urls:                  URL або список URL RSS/Atom фідів.
            source_id:             Ідентифікатор джерела (за замовчуванням
                                   генерується з першого URL).
            source_name:           Людська назва джерела.
            poll_interval:         Інтервал між опитуваннями в секундах.
                                   0 або one_shot=True = один прохід.
            max_articles_per_feed: Максимум статей на один фід за одне
                                   опитування.
            language_hint:         Підказка мови ISO 639-1 ("uk", "en").
                                   Якщо None — мова буде визначена автоматично.
            one_shot:              True = повернути статті й зупинитись.
            request_timeout:       Таймаут HTTP-запиту в секундах.
            user_agent:            User-Agent заголовок.
        """
        if isinstance(urls, str):
            urls = [urls]
        self.urls: List[str] = urls

        _sid = source_id or _url_to_id(urls[0])
        _sname = source_name or _sid
        super().__init__(source_id=_sid, source_name=_sname)

        self.poll_interval = poll_interval
        self.max_articles_per_feed = max_articles_per_feed
        self.language_hint = language_hint
        self.one_shot = one_shot or (poll_interval == 0)
        self.request_timeout = request_timeout
        self.user_agent = user_agent

        self._seen_hashes: set[str] = set()

    # ------------------------------------------------------------------ #
    # Ітератор                                                             #
    # ------------------------------------------------------------------ #

    def __iter__(self) -> Iterator[RawMessage]:
        """
        Ітератор повідомлень.

        В one_shot режимі: один прохід по всіх URL, потім зупиняється.
        В постійному режимі: нескінченний цикл з паузами poll_interval.
        """
        try:
            import feedparser
        except ImportError as e:
            raise ImportError(
                "feedparser не встановлено. Виконайте: pip install feedparser"
            ) from e

        while not self._closed:
            for url in self.urls:
                try:
                    yield from self._fetch_feed(url, feedparser)
                except Exception as exc:
                    self.logger.error("RSS %s: помилка збору — %s", url, exc)

            if self.one_shot:
                break

            # Чекаємо до наступного опитування
            deadline = time.monotonic() + self.poll_interval
            while time.monotonic() < deadline:
                if self._closed:
                    return
                time.sleep(1)

    # ------------------------------------------------------------------ #
    # Внутрішні методи                                                     #
    # ------------------------------------------------------------------ #

    def _fetch_feed(self, url: str, feedparser) -> Iterator[RawMessage]:
        """Завантажує і парсить один RSS фід."""
        self.logger.debug("RSS: завантажую %s", url)

        try:
            feed = feedparser.parse(
                url,
                request_headers={"User-Agent": self.user_agent},
                # feedparser не підтримує timeout напряму — fallback через socket
            )
        except Exception as exc:
            self.logger.warning("RSS %s: помилка парсингу — %s", url, exc)
            return

        if feed.bozo and not feed.entries:
            self.logger.warning(
                "RSS %s: некоректний або недоступний фід (bozo=%s)",
                url,
                feed.bozo_exception,
            )
            return

        self.logger.debug("RSS %s: отримано %d записів", url, len(feed.entries))

        for entry in feed.entries[: self.max_articles_per_feed]:
            message = self._parse_entry(entry, url)
            if message is None:
                continue

            h = self._entry_hash(entry)
            if h in self._seen_hashes:
                continue
            self._seen_hashes.add(h)

            yield message

    def _parse_entry(self, entry, feed_url: str) -> Optional[RawMessage]:
        """Перетворює feedparser entry в RawMessage."""
        title = (entry.get("title") or "").strip()
        summary = entry.get("summary") or entry.get("description") or ""
        content_list = entry.get("content", [])
        if content_list:
            summary = content_list[0].get("value", summary)

        text = _clean_html(summary).strip()

        # Потрібен хоч якийсь текст
        if not title and not text:
            return None

        # Дата публікації (feedparser надає як атрибут, а не через get)
        published_at: Optional[datetime] = None
        pp = (
            getattr(entry, "published_parsed", None)
            or getattr(entry, "updated_parsed", None)
            or entry.get("published_parsed")
            or entry.get("updated_parsed")
        )
        if pp:
            try:
                published_at = datetime(*pp[:6], tzinfo=timezone.utc)
            except Exception:
                pass

        link = entry.get("link", "").strip() or feed_url
        author = (entry.get("author") or "").strip() or None

        # Теги
        tags = [
            t.get("term", "")
            for t in entry.get("tags", [])
            if isinstance(t, dict) and t.get("term")
        ]

        return self._make_message(
            text=text or title,
            title=title or None,
            url=link,
            author=author,
            language_hint=self.language_hint,
            published_at=published_at,
            extra={
                "feed_url": feed_url,
                "tags": tags,
            },
        )

    def _entry_hash(self, entry) -> str:
        """SHA-256 хеш запису для дедублікації."""
        key = entry.get("link") or entry.get("id") or entry.get("title") or ""
        return hashlib.sha256(key.encode("utf-8", errors="ignore")).hexdigest()[:24]


# ------------------------------------------------------------------ #
# Утиліти                                                              #
# ------------------------------------------------------------------ #


def _url_to_id(url: str) -> str:
    """Генерує коротки ідентифікатор з URL."""
    try:
        from urllib.parse import urlparse
        host = urlparse(url).netloc.replace("www.", "").replace(".", "_")
        return f"rss_{host[:30]}"
    except Exception:
        return "rss_source"


def _clean_html(html: str) -> str:
    """Видаляє HTML-теги з тексту."""
    if not html:
        return ""
    try:
        from html.parser import HTMLParser

        class _Stripper(HTMLParser):
            def __init__(self):
                super().__init__()
                self._parts: list[str] = []

            def handle_data(self, data: str) -> None:
                self._parts.append(data)

            def get_text(self) -> str:
                return " ".join(self._parts)

        stripper = _Stripper()
        stripper.feed(html)
        text = stripper.get_text()
    except Exception:
        text = re.sub(r"<[^>]+>", " ", html)

    # Нормалізуємо пробіли
    text = re.sub(r"\s+", " ", text).strip()
    return text
