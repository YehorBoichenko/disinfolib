"""
Приклад: REST API сервер поверх disinfolib.

Цей приклад показує як обернути бібліотеку у FastAPI додаток —
повторити підхід класичного backend_ml.py, але з disinfolib як ядром.

Встановлення залежностей:
    pip install "disinfolib[rss]" fastapi uvicorn

Запуск:
    uvicorn examples.rest_api_server:app --reload --port 4000

Доступні ендпоінти:
    POST /analyze          — аналіз одного тексту
    GET  /stream/stats     — статистика потоку
    GET  /metrics          — Prometheus /metrics
    GET  /results          — останні результати
    GET  /health           — стан сервісу
"""

from __future__ import annotations

import asyncio
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    from fastapi import FastAPI, HTTPException, Query
    from fastapi.responses import PlainTextResponse, JSONResponse
    from pydantic import BaseModel as FastAPIModel
except ImportError:
    raise ImportError(
        "FastAPI не встановлено. Виконайте: pip install fastapi uvicorn"
    )

from disinfolib import (
    DisinfoConfig,
    DisinfoMetrics,
    DisinfoBroker,
    InMemoryStorage,
    SQLiteStorage,
    StatsTracker,
    TextAnalyzer,
)

# ======================================================================
# Конфігурація
# ======================================================================

DB_PATH = os.environ.get("DISINFOLIB_DB", "disinfolib_api.db")
THRESHOLD = float(os.environ.get("DISINFOLIB_THRESHOLD", "0.35"))
RSS_URLS = os.environ.get("DISINFOLIB_RSS_URLS", "").split(",")
RSS_URLS = [u.strip() for u in RSS_URLS if u.strip()]

config = DisinfoConfig(threshold=THRESHOLD)

# ======================================================================
# Синглтон-компоненти
# ======================================================================

analyzer = TextAnalyzer(config=config)
storage = SQLiteStorage(DB_PATH)
memory = InMemoryStorage(max_size=500)
tracker = StatsTracker()
metrics = DisinfoMetrics()

broker = DisinfoBroker(config=config)
if RSS_URLS:
    broker.add_source("rss", urls=RSS_URLS, poll_interval=300)
broker.add_storage(storage)
broker.add_storage(memory)
broker.add_monitor(tracker)
broker.add_monitor(metrics)

_stream_thread: Optional[threading.Thread] = None


def _run_broker() -> None:
    """Запускає broker у фоновому потоці."""
    try:
        for _ in broker.stream():
            pass
    except Exception:
        pass


# ======================================================================
# FastAPI app
# ======================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Запуск/зупинка broker разом із сервером."""
    global _stream_thread
    if RSS_URLS:
        _stream_thread = threading.Thread(target=_run_broker, daemon=True)
        _stream_thread.start()
    yield
    broker.stop()


app = FastAPI(
    title="disinfolib API",
    description="REST API для виявлення дезінформації на базі disinfolib",
    version="1.0.0",
    lifespan=lifespan,
)


# ======================================================================
# Схеми запитів/відповідей
# ======================================================================

class AnalyzeRequest(FastAPIModel):
    text: str
    language: Optional[str] = None


class AnalyzeResponse(FastAPIModel):
    text: str
    language: str
    score: float
    is_disinformation: bool
    techniques: List[str]
    found_markers: List[str]
    confidence: float
    processed_at: datetime


# ======================================================================
# Ендпоінти
# ======================================================================

@app.post("/analyze", response_model=AnalyzeResponse)
def analyze(req: AnalyzeRequest) -> AnalyzeResponse:
    """
    Аналіз одного тексту на дезінформацію.

    Приклад запиту:
        curl -X POST http://localhost:4000/analyze \\
             -H "Content-Type: application/json" \\
             -d '{"text": "Вороги знищать усіх! Небезпека для кожного!"}'
    """
    if not req.text.strip():
        raise HTTPException(status_code=422, detail="Текст не може бути порожнім")

    result = analyzer.analyze(req.text, language=req.language)
    return AnalyzeResponse(
        text=result.text[:200],
        language=result.language,
        score=result.score,
        is_disinformation=result.is_disinformation,
        techniques=result.technique_names,
        found_markers=result.found_markers[:20],
        confidence=result.confidence,
        processed_at=result.processed_at,
    )


@app.get("/stream/stats")
def stream_stats() -> Dict[str, Any]:
    """Статистика потоку (total, rate, by_source тощо)."""
    stats = tracker.get_stats()
    return {
        "total_processed": stats.total_processed,
        "disinformation_count": stats.disinformation_count,
        "disinformation_rate": stats.disinformation_rate,
        "avg_score": stats.avg_score,
        "rate_last_100": stats.rate_last_100,
        "by_source": stats.by_source,
        "by_language": stats.by_language,
        "by_technique": stats.by_technique,
        "top_markers": stats.top_markers[:10],
    }


@app.get("/results")
def get_results(
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    only_disinformation: bool = Query(default=False),
    source_id: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """
    Список збережених результатів.

    Параметри:
        limit               — кількість записів (1-200)
        offset              — зміщення (для пагінації)
        only_disinformation — тільки виявлена дезінформація
        source_id           — фільтр по джерелу
    """
    rows = storage.query(
        limit=limit,
        offset=offset,
        only_disinformation=only_disinformation,
        source_id=source_id,
    )
    total = storage.count()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "results": rows,
    }


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics() -> str:
    """Метрики у форматі Prometheus text/plain."""
    return metrics.to_prometheus_text()


@app.get("/health")
def health() -> Dict[str, Any]:
    """Перевірка стану сервісу."""
    stats = tracker.get_stats()
    return {
        "status": "ok",
        "total_processed": stats.total_processed,
        "storage_count": storage.count(),
        "rss_sources": len(RSS_URLS),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ======================================================================
# Запуск безпосередньо
# ======================================================================

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "examples.rest_api_server:app",
        host="0.0.0.0",
        port=4000,
        reload=False,
    )
