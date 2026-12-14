import asyncio
import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse

import aiohttp
import feedparser
from bs4 import BeautifulSoup
from disinfolib import TextAnalyzer

from ..alerts.telegram_alerts import maybe_alert
from ..analysis.kimi_analyzer import get_kimi_analyzer
from ..storage.database import get_db, save_message, message_exists, update_message_ai
from ..utils.config_loader import config
from ..utils.logger import get_logger

try:
    from trafilatura import extract as _trafilatura_extract
    _TRAFILATURA_OK = True
except ImportError:
    _TRAFILATURA_OK = False

logger = get_logger(__name__)

_analyzer = TextAnalyzer()

# ML-аналіз (rule-based + mDeBERTa) — синхронний і важкий (секунди на текст).
# Виконується в окремому потоці, щоб не блокувати event loop: інакше під час
# збору сайт не відповідає, а RSS/Telegram-запити падають з таймаутом.
# Модель не викликається паралельно (_ml_lock), але кожне джерело має власну чергу
# («смугу»): пакет постів з багатьох Telegram-каналів не стоїть перед RSS і навпаки —
# смуги чергуються за доступ до моделі.
_ml_lock = threading.Lock()
_ml_executors = {
    lane: ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"ml-{lane}")
    for lane in ("rss", "telegram")
}


def _adjusted_priority(score: float) -> str:
    if score >= 0.55: return "critical"
    if score >= 0.35: return "high"
    if score >= 0.20: return "medium"
    return "low"


def score_text(text: str) -> tuple:
    """Rule-based + ML аналіз тексту. Спільний для всіх колекторів (RSS, Telegram).

    Повертає (result, поля аналізу для save_message).
    """
    with _ml_lock:
        result = _analyzer.analyze(text)

    det =result.detector_scores or {}
    rule_score = float(det.get("rule_based", 0.0))
    ml_score = float(det.get("ml", 0.0))

    if rule_score == 0.0 and ml_score > 0.0:
        adjusted = ml_score * 0.35
    else:
        adjusted = result.score

    rb_fires = rule_score > 0.0
    ml_fires = ml_score > 0.35
    is_propaganda_prelim = sum([rb_fires, ml_fires]) >= 2

    # Priority завжди від скоригованого score, а не від disinfolib
    # (disinfolib рахує priority за raw ML без нашої mitigation)
    priority = _adjusted_priority(adjusted)

    fields = {
        "is_propaganda": is_propaganda_prelim,
        "ensemble_score": round(adjusted, 4),
        "confidence": result.confidence,
        "language": result.language,
        "detected_techniques": [t.value for t in result.techniques],
        "technique_labels": result.technique_labels or [],
        "detector_scores": result.detector_scores or {},
        "found_markers": result.found_markers or [],
        "priority": priority,
        "explanation": result.explanation or "",
        "ai_score": 0.0,
        "ai_techniques": [],
        "ai_markers": [],
        "ai_explanation": "",
    }
    return result, fields


async def score_text_async(text: str, lane: str = "rss") -> tuple:
    """score_text в ML-потоці — для виклику з async-коду колекторів.

    lane — смуга черги ("rss" | "telegram"), щоб одне джерело не блокувало інше.
    """
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_ml_executors.get(lane, _ml_executors["rss"]), score_text, text)


async def _fetch_full_text(url: str, fallback: str) -> str:
    """Завантажує повний текст статті через trafilatura. Fallback — RSS-опис."""
    if not url or not _TRAFILATURA_OK:
        return fallback
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1)"},
                timeout=aiohttp.ClientTimeout(total=15),
                allow_redirects=True,
                ssl=False,
            ) as r:
                if r.status != 200:
                    return fallback
                html = await r.text(errors="replace")
        loop = asyncio.get_event_loop()
        full = await loop.run_in_executor(
            None, lambda: _trafilatura_extract(html, include_comments=False, no_fallback=False)
        )
        if full and len(full) > len(fallback):
            logger.debug(f"Trafilatura: {len(full)} chars from {url[:50]}")
            return full[:6000]
    except Exception:
        pass
    return fallback


async def _analyze_ai_background(uid: str, text: str, url: str, language: str, lane: str = "rss") -> None:
    """Викликається як asyncio task — не блокує collect(). lane — окремий ліміт AI-запитів."""
    try:
        kimi = get_kimi_analyzer()
        if not kimi:
            return
        full_text = await _fetch_full_text(url, text)
        ai_data = await kimi.analyze(full_text, language=language, lane=lane)
        update_message_ai(uid, ai_data)
        logger.debug(f"AI bg update {uid[:16]}: score={ai_data['ai_score']:.2f}")
    except Exception as e:
        logger.error(f"Background AI {uid[:16]}: {e}")
    finally:
        # Алерт після AI-оцінки (щоб містив пояснення); без ключа Kimi — за базовою оцінкою
        await maybe_alert(uid)


async def ai_catchup_loop(interval: int = 3, batch: int = 30) -> None:
    """Дообробляє AI-аналізом повідомлення без AI-пояснення (старі, пропущені при збої API).

    Малими порціями у фоні, без алертів — це не нові повідомлення. Кожен запис
    пробується один раз за запуск, щоб збійний запит не повторювався нескінченно.
    """
    kimi = get_kimi_analyzer()
    if not kimi:
        return
    tried: set = set()
    while True:
        try:
            with get_db() as conn:
                rows = conn.execute(
                    "SELECT id, title, content, url, language, source_type FROM messages "
                    "WHERE ai_explanation IS NULL OR ai_explanation = '' "
                    "ORDER BY collected_at DESC LIMIT 500"
                ).fetchall()
            todo = [r for r in rows if r["id"] not in tried][:batch]
            if not todo:
                await asyncio.sleep(max(interval, 300))
                continue

            async def one(row):
                tried.add(row["id"])
                base = f"{row['title'] or ''} {row['content'] or ''}".strip()
                url = None if row["source_type"] == "telegram" else row["url"]
                text = await _fetch_full_text(url, base)
                data = await kimi.analyze(text, language=row["language"] or "uk", lane="catchup")
                update_message_ai(row["id"], data)

            results = await asyncio.gather(*[one(r) for r in todo], return_exceptions=True)
            for r in results:
                if isinstance(r, Exception):
                    logger.error(f"AI-догін: {r}")
            logger.info(f"AI-догін: оброблено {len(todo)}")
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"AI-догін, помилка циклу: {e}")
            await asyncio.sleep(interval)


class GoogleNewsCollector:
    """Збирач RSS з кількох джерел."""

    def __init__(self, on_message: Optional[Callable] = None):
        self._sources: List[Dict] = config.get(
            "data_sources.rss_sources",
            [{"name": "Google News",
              "url": "https://news.google.com/rss/search?q=ukraine&hl=uk&gl=UA&ceid=UA:uk"}],
        )
        self._poll_interval = config.get("data_sources.poll_interval_seconds", 300)
        self._max_per_source = config.get("data_sources.max_articles_per_source", 30)
        self._running = False
        self._on_message = on_message
        logger.info(f"Колектор: {len(self._sources)} джерел")

    async def collect(self) -> List[dict]:
        tasks = [self._collect_source(src) for src in self._sources]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        all_messages = []
        for i, r in enumerate(results):
            if isinstance(r, Exception):
                logger.error(f"Джерело {self._sources[i]['name']}: {r}")
            else:
                all_messages.extend(r)
        if all_messages:
            logger.info(f"Всього зібрано: {len(all_messages)} нових повідомлень")
        return all_messages

    _HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }

    async def _collect_source(self, source: Dict) -> List[dict]:
        name = source["name"]
        url = source["url"]
        try:
            connector = aiohttp.TCPConnector(ssl=False)
            async with aiohttp.ClientSession(
                connector=connector,
                headers=self._HEADERS,
            ) as session:
                async with session.get(
                    url,
                    timeout=aiohttp.ClientTimeout(total=60),
                    allow_redirects=True,
                ) as resp:
                    if resp.status != 200:
                        logger.error(f"{name}: HTTP {resp.status}")
                        return []
                    content = await resp.text(errors="replace")
        except Exception as e:
            logger.error(f"{name}: не вдалось отримати RSS: {type(e).__name__}: {e}")
            return []

        feed = feedparser.parse(content)
        new_messages = []

        for entry in feed.entries[: self._max_per_source]:
            try:
                uid = self._make_id(entry, name)
                if message_exists(uid):
                    continue

                published_at = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    published_at = datetime(*entry.published_parsed[:6]).isoformat()

                title = entry.get("title", "")
                description = self._strip_html(entry.get("summary", ""))
                source_name = self._source_name(entry, name)

                text = f"{title} {description}".strip()
                result, analysis = await score_text_async(text)

                msg = {
                    "id": uid,
                    "source_type": self._source_type(name),
                    "source_name": source_name,
                    "title": title,
                    "content": description,
                    "url": entry.get("link"),
                    "published_at": published_at,
                    **analysis,
                }

                save_message(msg)
                new_messages.append(msg)

                asyncio.create_task(_analyze_ai_background(uid, text, entry.get("link", ""), result.language))

                if self._on_message:
                    await self._on_message(msg)

            except Exception as e:
                logger.error(f"{name}: помилка обробки запису: {e}")

        if new_messages:
            logger.info(f"{name}: зібрано {len(new_messages)} нових")
        return new_messages

    def _make_id(self, entry, source_name: str) -> str:
        unique = entry.get("link", "") + entry.get("title", "") + source_name
        return hashlib.sha256(unique.encode()).hexdigest()[:16]

    def _strip_html(self, html: str) -> str:
        if not html:
            return ""
        return BeautifulSoup(html, "lxml").get_text(separator=" ", strip=True)

    def _source_name(self, entry, fallback: str) -> str:
        if "source" in entry and hasattr(entry.source, "title"):
            return entry.source.title
        if "link" in entry:
            return urlparse(entry.link).netloc
        return fallback

    def _source_type(self, name: str) -> str:
        mapping = {
            "Google News": "google_news",
            "Укрправда": "pravda_ua",
            "УНІАН": "unian",
            "НВ": "nv_ua",
        }
        return mapping.get(name, "rss")

    async def start(self) -> None:
        self._running = True
        logger.info(f"RSS збирач запущено (інтервал: {self._poll_interval}с, джерел: {len(self._sources)})")
        while self._running:
            try:
                await self.collect()
                await asyncio.sleep(self._poll_interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Помилка в циклі збору: {e}")
                await asyncio.sleep(self._poll_interval)

    async def stop(self) -> None:
        self._running = False
        logger.info("RSS збирач зупинено")
