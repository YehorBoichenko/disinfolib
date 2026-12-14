"""
Завантаження YAML файлів патернів пропаганди.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from ...utils.logger import get_logger

logger = get_logger(__name__)

# Вбудована директорія патернів
_BUNDLED_PATTERNS_DIR = Path(__file__).parent


@lru_cache(maxsize=16)
def _load_yaml(path: Path) -> dict:
    """Завантажує YAML файл з кешем."""
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class TechniquePatterns:
    """
    Патерни однієї техніки для однієї мови.

    Attributes:
        name: Код техніки (напр. "loaded_language")
        label: Людська назва
        weight: Вага у підрахунку score
        score_per_match: Скор за одне спрацювання
        max_score: Максимальний score для цієї техніки
        markers: Прості рядки (пошук підрядка)
        phrases: Фрази (пошук підрядка)
        regex_patterns: Скомпільовані regex
    """

    def __init__(
        self,
        name: str,
        label: str,
        weight: float,
        score_per_match: float,
        max_score: float,
        markers: List[str],
        phrases: List[str],
        regex_patterns: List[re.Pattern],
    ):
        self.name = name
        self.label = label
        self.weight = weight
        self.score_per_match = score_per_match
        self.max_score = max_score
        self.markers = [m.lower() for m in markers]
        self.phrases = [p.lower() for p in phrases]
        self.regex_patterns = regex_patterns

    def match(self, text_lower: str) -> tuple[float, List[str]]:
        """
        Шукає патерни у тексті.

        Args:
            text_lower: Текст у нижньому регістрі.

        Returns:
            (score, found_markers)
        """
        found: List[str] = []
        total_matches = 0

        # Прості маркери (окремі слова)
        for marker in self.markers:
            if marker in text_lower:
                count = text_lower.count(marker)
                total_matches += count
                if marker not in found:
                    found.append(marker)

        # Фрази (підрядки)
        for phrase in self.phrases:
            if phrase in text_lower:
                count = text_lower.count(phrase)
                total_matches += count
                if phrase not in found:
                    found.append(phrase)

        # Regex
        for pattern in self.regex_patterns:
            matches = pattern.findall(text_lower)
            if matches:
                total_matches += len(matches)
                # Додаємо перший match як приклад
                if str(pattern.pattern)[:30] not in found:
                    found.append(matches[0] if isinstance(matches[0], str) else str(pattern.pattern)[:30])

        if total_matches == 0:
            return 0.0, []

        score = min(self.max_score, total_matches * self.score_per_match)
        return score, found[:5]  # Максимум 5 прикладів


class LanguagePatterns:
    """
    Всі патерни для однієї мови.
    """

    def __init__(self, language: str, techniques: Dict[str, TechniquePatterns]):
        self.language = language
        self.techniques = techniques

    def analyze(self, text: str) -> Dict[str, tuple[float, List[str]]]:
        """
        Аналізує текст за всіма техніками.

        Returns:
            Dict {technique_name: (score, found_markers)}
        """
        text_lower = text.lower()
        # Довжина тексту для нормалізації (короткі тексти отримують вищий multiplier)
        length_factor = min(1.0, 500 / max(len(text_lower.split()), 1))

        results: Dict[str, tuple[float, List[str]]] = {}
        for name, tech in self.techniques.items():
            score, found = tech.match(text_lower)
            if score > 0:
                # Нормалізуємо по довжині тексту
                adjusted_score = min(tech.max_score, score * length_factor)
                results[name] = (adjusted_score, found)

        # Пунктуація як окремі метрики
        excl_ratio = text.count("!") / max(1, len(text) / 100)
        if excl_ratio > 2:
            results["emotional_punctuation"] = (
                min(0.20, excl_ratio * 0.05),
                [f"! x{int(excl_ratio)}"],
            )

        from ...utils.text_utils import uppercase_ratio
        caps = uppercase_ratio(text)
        if caps > 0.30:
            results["caps_abuse"] = (
                min(0.15, caps * 0.3),
                [f"CAPS {caps:.0%}"],
            )

        return results


def _compile_regex(pattern_str: str) -> Optional[re.Pattern]:
    """Компілює рядок у regex. Повертає None при помилці."""
    try:
        return re.compile(pattern_str, re.IGNORECASE | re.UNICODE)
    except re.error as e:
        logger.warning(f"Невалідний regex '{pattern_str}': {e}")
        return None


def _parse_technique(name: str, data: dict) -> TechniquePatterns:
    """Розбирає один блок техніки з YAML."""
    regex_strings = data.get("regex", [])
    compiled_regex = [p for r in regex_strings if (p := _compile_regex(r)) is not None]

    return TechniquePatterns(
        name=name,
        label=data.get("label", name),
        weight=float(data.get("weight", 1.0)),
        score_per_match=float(data.get("score_per_match", 0.10)),
        max_score=float(data.get("max_score", 0.40)),
        markers=data.get("markers", []),
        phrases=data.get("phrases", []),
        regex_patterns=compiled_regex,
    )


class PatternLoader:
    """
    Завантажує та кешує патерни для кількох мов.

    Args:
        patterns_dir: Директорія з YAML файлами. Якщо None — вбудовані.
    """

    def __init__(self, patterns_dir: Optional[Path] = None):
        self._dir = Path(patterns_dir) if patterns_dir else _BUNDLED_PATTERNS_DIR
        self._cache: Dict[str, LanguagePatterns] = {}

    def get(self, language: str) -> LanguagePatterns:
        """
        Повертає патерни для мови. Завантажує якщо ще не в кеші.

        Якщо файл для мови не знайдено — повертає порожній LanguagePatterns.
        """
        if language not in self._cache:
            self._cache[language] = self._load(language)
        return self._cache[language]

    def _load(self, language: str) -> LanguagePatterns:
        yaml_path = self._dir / f"{language}.yaml"
        if not yaml_path.exists():
            logger.warning(f"Файл патернів для мови '{language}' не знайдено: {yaml_path}")
            return LanguagePatterns(language=language, techniques={})

        try:
            data = _load_yaml(yaml_path)
        except Exception as e:
            logger.error(f"Помилка читання {yaml_path}: {e}")
            return LanguagePatterns(language=language, techniques={})

        techniques: Dict[str, TechniquePatterns] = {}

        for tech_name, tech_data in data.get("techniques", {}).items():
            techniques[tech_name] = _parse_technique(tech_name, tech_data)

        # Окремий блок manipulative_patterns (якщо є)
        if "manipulative_patterns" in data:
            mp = data["manipulative_patterns"]
            techniques["manipulative_pattern"] = _parse_technique("manipulative_pattern", mp)

        logger.info(f"Завантажено патерни для мови '{language}': {len(techniques)} технік з {yaml_path}")
        return LanguagePatterns(language=language, techniques=techniques)

    def available_languages(self) -> List[str]:
        """Перелік мов, для яких є YAML файли."""
        return [p.stem for p in self._dir.glob("*.yaml")]
