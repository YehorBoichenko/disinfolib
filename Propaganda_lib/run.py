#!/usr/bin/env python3
import asyncio
import os
import sys
from pathlib import Path

# Disable PyTorch JIT — causes segfault on Windows with DeBERTa:
# 1. @torch.jit.script at modeling_deberta_v2.py:587 crashes on import
# 2. DebertaV2Model.__init__ at line 1252 crashes during model construction
os.environ.setdefault("PYTORCH_JIT", "0")
# Use cached model files — avoids SSL/network segfault inside requests/urllib3
# when running synchronous HuggingFace downloads from within async uvicorn loop
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")

sys.path.insert(0, str(Path(__file__).parent))

# Monkeypatch torch.jit.script to identity — must run before any transformers
# model import (deberta_v2 applies @torch.jit.script at module load time)
try:
    import torch
    torch.jit.script = lambda fn=None, *a, **kw: (fn if fn is not None else lambda f: f)
except ImportError:
    pass

from src.utils.config_loader import config
from src.utils.logger import get_logger

logger = get_logger(__name__)


def _warmup_ml_model():
    """Load the ML model synchronously before the event loop starts.

    _load_pipeline uses @lru_cache — loading here means the async event loop
    only ever gets the cached pipeline, never triggers native model I/O inside
    a Windows asyncio callback (which segfaults with both ProactorEventLoop and
    SelectorEventLoop).
    """
    try:
        from disinfolib.analysis.detectors.ml_detector import (
            _load_pipeline,
            _DEFAULT_MODEL,
        )
        logger.info("Завантаження ML моделі (попередній прогрів)...")
        _load_pipeline(_DEFAULT_MODEL)
        logger.info("ML модель готова")
    except Exception as e:
        logger.warning(f"ML модель недоступна: {e} — буде використано лише rule-based")


def main():
    logger.info("=" * 70)
    logger.info("СИСТЕМА ВИЯВЛЕННЯ ПРОПАГАНДИ ТА ДЕЗІНФОРМАЦІЇ v3.0.0")
    logger.info("=" * 70)

    _warmup_ml_model()

    import uvicorn

    host = config.get("api.host", "0.0.0.0")
    port = config.get("api.port", 8000)

    logger.info(f"Сервер: http://{host}:{port}")
    logger.info(f"Документація: http://{host}:{port}/docs")

    uvicorn.run(
        "src.api.main:app",
        host=host,
        port=port,
        log_level="warning",
        lifespan="on",
    )


if __name__ == "__main__":
    main()
