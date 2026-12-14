"""
Модуль завантаження конфігурації
"""

import os
from pathlib import Path
from typing import Any, Dict

import yaml
from dotenv import load_dotenv


class ConfigLoader:
    """Клас для завантаження та управління конфігурацією системи"""

    def __init__(self, config_path: str = "config/config.yaml"):
        self.config_path = Path(config_path)
        self.config: Dict[str, Any] = {}
        self._load_env()
        self._load_config()

    def _load_env(self) -> None:
        """Завантажує змінні середовища з .env файлу"""
        env_path = Path(".env")
        if env_path.exists():
            load_dotenv(env_path)

    def _load_config(self) -> None:
        """Завантажує конфігурацію з YAML файлу"""
        if not self.config_path.exists():
            raise FileNotFoundError(f"Файл конфігурації не знайдено: {self.config_path}")

        with open(self.config_path, "r", encoding="utf-8") as f:
            self.config = yaml.safe_load(f)

    def get(self, key: str, default: Any = None) -> Any:
        """
        Отримує значення конфігурації за ключем

        Args:
            key: Ключ конфігурації (підтримує вкладені ключі через крапку)
            default: Значення за замовчуванням

        Returns:
            Значення конфігурації або default
        """
        keys = key.split(".")
        value = self.config

        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
                if value is None:
                    return default
            else:
                return default

        return value

    def get_env(self, env_key: str, default: str = "") -> str:
        """
        Отримує значення зі змінних середовища

        Args:
            env_key: Назва змінної середовища
            default: Значення за замовчуванням

        Returns:
            Значення змінної середовища або default
        """
        return os.getenv(env_key, default)

    def get_from_config_or_env(self, config_key: str, env_key: str, default: Any = None) -> Any:
        """
        Отримує значення спочатку з конфігурації, потім зі змінних середовища

        Args:
            config_key: Ключ конфігурації
            env_key: Назва змінної середовища
            default: Значення за замовчуванням

        Returns:
            Знайдене значення або default
        """
        value = self.get(config_key)
        if value is None:
            value = self.get_env(env_key, str(default) if default is not None else "")
        return value

    def resolve_env_value(self, value: Any) -> Any:
        """
        Розв'язує значення, яке може бути посиланням на змінну середовища

        Args:
            value: Значення з конфігурації

        Returns:
            Розв'язане значення
        """
        if isinstance(value, str) and value.endswith("_env"):
            env_var = self.get(value.replace(".", "_"))
            if env_var:
                return self.get_env(env_var)
        return value


config = ConfigLoader()
