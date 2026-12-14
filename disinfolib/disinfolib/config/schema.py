"""
Схема конфігурації бібліотеки disinfolib (Pydantic v2).
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings


class DisinfoConfig(BaseSettings):
    """
    Конфігурація бібліотеки disinfolib.

    Значення завантажуються (від нижчого до вищого пріоритету):
    1. Вбудовані defaults
    2. Змінні середовища з префіксом DISINFOLIB_
    3. Явно передані параметри

    Приклад:
        config = DisinfoConfig(threshold=0.40)
        config = DisinfoConfig.from_yaml("disinfolib.yaml")
        config = DisinfoConfig()  # тільки env vars + defaults
    """

    model_config = {
        "env_prefix": "DISINFOLIB_",
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }

    # ------------------------------------------------------------------ #
    # Аналіз                                                               #
    # ------------------------------------------------------------------ #

    threshold: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        description="Поріг score для класифікації як дезінформація (0.0–1.0).",
    )

    languages: List[str] = Field(
        default=["uk", "ru", "en"],
        description="Список мов ISO 639-1, для яких завантажуються патерни.",
    )

    auto_detect_language: bool = Field(
        default=True,
        description="Автоматично визначати мову тексту (langdetect).",
    )

    detectors: List[str] = Field(
        default=["rule_based", "ml", "ai"],
        description=(
            "Список детекторів для ensemble. "
            "Всі три рівноправні з різними вагами: "
            "rule_based (w=1.0), ml (w=1.3), ai (w=1.5). "
            "'ml' потребує pip install disinfolib[ml]; "
            "'ai' потребує ai_api_key — без ключа тихо пропускається."
        ),
    )

    # ------------------------------------------------------------------ #
    # AI провайдер                                                         #
    # ------------------------------------------------------------------ #

    ai_provider: Optional[str] = Field(
        default=None,
        description="AI провайдер: 'gemini', 'openrouter', 'openai'. Потрібен якщо 'ai' в detectors.",
    )

    ai_api_key: Optional[str] = Field(
        default=None,
        description="API ключ для AI провайдера.",
    )

    ai_model: Optional[str] = Field(
        default=None,
        description="Назва AI-моделі (необов'язково, використовується дефолтна для провайдера).",
    )

    ml_model: Optional[str] = Field(
        default=None,
        description=(
            "HuggingFace model ID для MLDetector. "
            "За замовчуванням: MoritzLaurer/mDeBERTa-v3-base-mnli-xnli. "
            "Потребує pip install disinfolib[ml]."
        ),
    )

    # ------------------------------------------------------------------ #
    # Потоковий режим                                                      #
    # ------------------------------------------------------------------ #

    stream_buffer_size: int = Field(
        default=100,
        ge=1,
        description="Розмір буферу черги повідомлень у потоковому режимі.",
    )

    max_workers: int = Field(
        default=4,
        ge=1,
        le=32,
        description="Кількість потоків для паралельного аналізу.",
    )

    batch_size: int = Field(
        default=10,
        ge=1,
        description="Розмір батчу для пакетного аналізу.",
    )

    # ------------------------------------------------------------------ #
    # Шляхи                                                               #
    # ------------------------------------------------------------------ #

    patterns_dir: Optional[Path] = Field(
        default=None,
        description="Шлях до директорії з YAML файлами патернів (якщо None — вбудовані).",
    )

    # ------------------------------------------------------------------ #
    # Логування                                                            #
    # ------------------------------------------------------------------ #

    log_level: str = Field(
        default="WARNING",
        description="Рівень логування: DEBUG, INFO, WARNING, ERROR.",
    )

    # ------------------------------------------------------------------ #
    # Валідатори                                                           #
    # ------------------------------------------------------------------ #

    @field_validator("languages", mode="before")
    @classmethod
    def validate_languages(cls, v):
        if isinstance(v, str):
            return [lang.strip() for lang in v.split(",") if lang.strip()]
        return v

    @field_validator("detectors", mode="before")
    @classmethod
    def validate_detectors(cls, v):
        if isinstance(v, str):
            return [d.strip() for d in v.split(",") if d.strip()]
        return v

    # ------------------------------------------------------------------ #
    # Фабричні методи                                                      #
    # ------------------------------------------------------------------ #

    @classmethod
    def from_yaml(cls, path: str | Path) -> "DisinfoConfig":
        """Завантажує конфігурацію з YAML файлу."""
        import yaml

        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls(**data)

    @classmethod
    def from_dict(cls, data: dict) -> "DisinfoConfig":
        """Створює конфігурацію зі словника."""
        return cls(**data)
