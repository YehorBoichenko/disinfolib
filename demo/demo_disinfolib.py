# -*- coding: utf-8 -*-
"""
Демонстраційний скрипт і pytest-тести для disinfolib (захист практики).

СТАТУС: адаптовано під фактичний API 2026-10-21 (див. demo/FACTS.md, пункти a–b).
    EnsembleAnalyzer(detectors, threshold=0.35).analyze(text, language) -> AnalysisResult
    RuleBasedDetector(patterns_dir=None)
    MLDetector(model_name=..., technique_threshold=0.68, max_chars=2000, min_chars=150)
    AIDetector(provider="gemini", api_key="", model=None, timeout=30.0, max_chars=4000)
    BaseDetector (атрибути name, weight; метод detect(text, language) -> DetectorResult)
    TextAnalyzer(detectors=[...]).analyze(text, language=None) -> AnalysisResult  (автовизначення мови)
Логіку бібліотеки скрипт не змінює.

Запуск (з теки D:\\DIPLOM, інтерпретатор — venv застосунку):
    python demo/demo_disinfolib.py demo/demo_test_data.jsonl --lib12
    python demo/demo_disinfolib.py demo/demo_test_data.jsonl --rules-only
    python demo/demo_disinfolib.py demo/demo_test_data.jsonl                       # rule_based + ML
    python demo/demo_disinfolib.py demo/demo_test_data.jsonl --ai-key-env GEMINI_API_KEY
    python demo/demo_disinfolib.py demo/demo_test_data.jsonl --auto-lang --ids DT-01,DT-02,DT-03,DT-04,DT-05,DT-06,DT-11
    python demo/demo_disinfolib.py demo/demo_test_data.jsonl --all --out demo/runs/results.csv
Тести:
    pytest -q demo/demo_disinfolib.py
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

# --- середовище для ML на Windows (як у Propaganda_lib/run.py) -----------------------
# Не змінює логіку бібліотеки: лише вимикає TorchScript JIT, який падає на Windows
# з mDeBERTa, і забороняє мережеві запити до HuggingFace (модель уже в кеші).
os.environ.setdefault("PYTORCH_JIT", "0")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
try:
    import torch
    torch.jit.script = lambda fn=None, *a, **kw: (fn if fn is not None else lambda f: f)
except ImportError:
    pass

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


class _RedactingStream:
    """Маскує API-ключі у виводі. AIDetector (Gemini) передає ключ у URL (?key=...),
    і при HTTP-помилці бібліотека логує цей URL повністю (demo/FACTS.md, «Безпека»)."""

    _KEY_RE = __import__("re").compile(r"([?&]key=)[A-Za-z0-9._\-]+")

    def __init__(self, stream):
        self._stream = stream

    def write(self, s):
        return self._stream.write(self._KEY_RE.sub(r"\1***REDACTED***", s))

    def __getattr__(self, name):
        return getattr(self._stream, name)


# До імпорту disinfolib — щоб обробники логів бібліотеки писали вже у фільтровані потоки
sys.stdout = _RedactingStream(sys.stdout)
sys.stderr = _RedactingStream(sys.stderr)

# --- імпорти (перевірено: demo/FACTS.md, пункт a) -----------------------------------
from disinfolib.analysis.detectors.base import BaseDetector, DetectorResult
from disinfolib.analysis.detectors.rule_based import RuleBasedDetector
from disinfolib.analysis.ensemble import EnsembleAnalyzer

APP_ENV = Path(__file__).resolve().parents[1] / "Propaganda_lib" / ".env"


# --- тестові детектори для LIB-12 -------------------------------------------------
def make_fixed_detector(det_name: str, fixed_score: float, det_weight: float = 1.0):
    """Детектор, що завжди повертає задану оцінку (для перевірки формул 3.1–3.3)."""

    class FixedDetector(BaseDetector):
        name = det_name
        weight = det_weight

        def detect(self, text: str, language: str) -> DetectorResult:
            return DetectorResult(score=fixed_score)

    return FixedDetector()


LIB12_CASES = [
    # (сценарій, оцінки детекторів, очікуваний score, is_disinformation, confidence)
    ("A", [0.6, 0.4], 0.58, True, 0.96),
    ("B", [0.6, 0.2], 0.40, True, 0.84),
    ("C", [0.3, 0.0], 0.30, False, 0.30),
    ("D", [0.6, 0.5, 0.2], 0.4333, True, 0.8844),   # бонусу немає: не всі активні >= порогу
    ("E", [0.68, 0.0], 0.68, True, 0.65),            # одне спрацювання ML уже дає позначку
]


def run_lib12() -> None:
    print("LIB-12: формули ансамблю (поріг 0.35)")
    for case, scores, exp_score, exp_flag, exp_conf in LIB12_CASES:
        dets = [make_fixed_detector(f"stub_{i}", s) for i, s in enumerate(scores)]
        r = EnsembleAnalyzer(dets, threshold=0.35).analyze("демо", "uk")
        ok = (abs(r.score - exp_score) < 1e-4 and r.is_disinformation is exp_flag
              and abs(r.confidence - exp_conf) < 1e-4)
        print(f"  {case}: оцінки={scores} -> score={r.score} (очік. {exp_score}), "
              f"is_disinformation={r.is_disinformation} (очік. {exp_flag}), "
              f"confidence={r.confidence} (очік. {exp_conf})  {'OK' if ok else 'РОЗБІЖНІСТЬ'}")


# --- аналіз текстів ----------------------------------------------------------------
def read_key(env_name: str) -> str:
    """Ключ зі змінної середовища або з Propaganda_lib/.env. Значення ніде не друкується."""
    value = os.getenv(env_name, "")
    if not value and APP_ENV.exists():
        for line in APP_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{env_name}="):
                value = line.split("=", 1)[1].strip()
                break
    return value


def build_analyzer(rules_only: bool, ai_key: str | None, ai_provider: str) -> EnsembleAnalyzer:
    detectors = [RuleBasedDetector()]
    if not rules_only:
        from disinfolib.analysis.detectors.ml_detector import MLDetector
        if MLDetector.is_available():
            detectors.append(MLDetector())
        else:
            print("MLDetector недоступний (немає transformers/torch) — працюємо без нього")
        if ai_key is not None:
            from disinfolib.analysis.detectors.ai_detector import AIDetector
            detectors.append(AIDetector(provider=ai_provider, api_key=ai_key))
    print(f"Детектори: {[d.name for d in detectors]}")
    return EnsembleAnalyzer(detectors, threshold=0.35)


_TEXT_ANALYZER = None


def analyze_auto(text: str, rules_only: bool = False):
    """Варіант з автовизначенням мови: TextAnalyzer.analyze(text) без параметра language.

    Відмінності від EnsembleAnalyzer (demo/FACTS.md, пункт b): текст очищується clean_text,
    тексти < 40 символів дають порожній результат без запуску детекторів.
    AI тут не підключається (у TextAnalyzer потрібен DISINFOLIB_AI_API_KEY).
    """
    global _TEXT_ANALYZER
    if _TEXT_ANALYZER is None:
        from disinfolib import TextAnalyzer
        _TEXT_ANALYZER = TextAnalyzer(detectors=["rule_based"] if rules_only else ["rule_based", "ml"])
        print(f"TextAnalyzer: детектори={_TEXT_ANALYZER.detector_names}")
    return _TEXT_ANALYZER.analyze(text)


AUTO_LANG = False


def input_language(rec: dict) -> str:
    # Мову передано ЯВНО з розмітки: цей режим не перевіряє визначення мови.
    return rec["language"] if rec["language"] in ("uk", "ru", "en") else "uk"


def show(rec: dict, r) -> None:
    techniques = [getattr(t, "value", str(t)) for t in r.techniques]
    if AUTO_LANG:
        lang_label = f"lang(у розмітці)={rec['language']} lang(визначено)={r.language}"
    else:
        lang_label = f"lang(передано на вхід)={r.language}"
    print(f"\n[{rec['id']}] {lang_label} score={r.score} "
          f"is_disinformation={r.is_disinformation} confidence={r.confidence}")
    print(f"  detector_scores={r.detector_scores}")
    print(f"  techniques={techniques}")
    print(f"  found_markers={r.found_markers[:8]}")
    print(f"  анотація сценарію (не прогноз): {rec['expected_manipulation_cues']}")


CSV_HEADER_NOTE = (
    "МАТРИЦЯ СПРАЦЮВАНЬ ДЛЯ ДЕМО — НЕ МЕТРИКИ ЯКОСТІ. 19 вигаданих прототипних текстів; "
    "expected_manipulation_cues — авторська анотація сценарію, а не розмітка для оцінки точності."
)


def run_all(recs: list, analyzer, auto_lang: bool, rules_only: bool, out: str) -> None:
    print(CSV_HEADER_NOTE)
    det_names: list = []
    rows = []
    for rec in recs:
        if auto_lang:
            r = analyze_auto(rec["text"], rules_only)
        else:
            r = analyzer.analyze(rec["text"], input_language(rec))
        for name in r.detector_scores:
            if name not in det_names:
                det_names.append(name)
        rows.append((rec, r))
        show(rec, r)

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([f"# {CSV_HEADER_NOTE}"])
        w.writerow(["id", "language_input", "language_detected", "score", "is_disinformation",
                    "confidence", *[f"score_{d}" for d in det_names], "techniques",
                    "found_markers_top5", "expected_manipulation_cues"])
        for rec, r in rows:
            w.writerow([
                rec["id"],
                rec["language"],
                r.language if auto_lang else "",  # без --auto-lang мова не визначалась
                r.score,
                r.is_disinformation,
                r.confidence,
                *[r.detector_scores.get(d, "") for d in det_names],
                "; ".join(getattr(t, "value", str(t)) for t in r.techniques),
                " | ".join(r.found_markers[:5]),
                rec["expected_manipulation_cues"],
            ])
    print(f"\nЗбережено: {out} ({len(rows)} рядків)")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("jsonl")
    p.add_argument("--ids", default="DT-01,DT-02,DT-03,DT-04")
    p.add_argument("--all", action="store_true", help="усі записи JSONL (ігнорує --ids)")
    p.add_argument("--out", default=None, help="CSV для --all")
    p.add_argument("--rules-only", action="store_true", help="лише RuleBasedDetector (офлайн)")
    p.add_argument("--ai-key", default=None, help="ключ LLM-провайдера (краще --ai-key-env)")
    p.add_argument("--ai-key-env", default=None,
                   help="ім'я змінної з ключем (env або Propaganda_lib/.env), напр. GEMINI_API_KEY")
    p.add_argument("--ai-provider", default="gemini", help="gemini | openrouter | openai")
    p.add_argument("--auto-lang", action="store_true", help="TextAnalyzer з автовизначенням мови")
    p.add_argument("--lib12", action="store_true")
    a = p.parse_args()

    global AUTO_LANG
    AUTO_LANG = a.auto_lang
    if a.lib12:
        run_lib12()
        return

    ai_key = a.ai_key
    if a.ai_key_env:
        ai_key = read_key(a.ai_key_env)
        print(f"AI: провайдер={a.ai_provider}, ключ {a.ai_key_env} "
              f"{'знайдено' if ai_key else 'НЕ знайдено — AI утримається (score 0.0)'}")

    recs = [json.loads(l) for l in open(a.jsonl, encoding="utf-8") if l.strip()]
    analyzer = None if a.auto_lang else build_analyzer(a.rules_only, ai_key, a.ai_provider)

    if a.all:
        run_all(recs, analyzer, a.auto_lang, a.rules_only, a.out or "demo/runs/results.csv")
        return

    wanted = set(a.ids.split(","))
    for rec in recs:
        if rec["id"] not in wanted:
            continue
        if a.auto_lang:
            r = analyze_auto(rec["text"], a.rules_only)
        else:
            r = analyzer.analyze(rec["text"], input_language(rec))
        show(rec, r)


# --- pytest -------------------------------------------------------------------------
def test_lib12_formulas():
    for case, scores, exp_score, exp_flag, exp_conf in LIB12_CASES:
        dets = [make_fixed_detector(f"stub_{i}", s) for i, s in enumerate(scores)]
        r = EnsembleAnalyzer(dets, threshold=0.35).analyze("демо", "uk")
        assert abs(r.score - exp_score) < 1e-4, case
        assert r.is_disinformation is exp_flag, case
        assert abs(r.confidence - exp_conf) < 1e-4, case


def test_lib11_result_fields():
    r = EnsembleAnalyzer([RuleBasedDetector()]).analyze(
        "Усі вже давно зрозуміли правду, і тільки наївні досі вірять офіційним заявам.", "uk")
    for field in ("text", "language", "score", "is_disinformation", "confidence", "threshold",
                  "techniques", "detector_scores", "found_markers", "explanation", "keywords"):
        assert hasattr(r, field), field
    assert 0.0 <= r.score <= 1.0
    assert "rule_based" in r.detector_scores


def test_lib07_empty_text_does_not_crash():
    r = EnsembleAnalyzer([RuleBasedDetector()]).analyze("", "uk")
    assert r.score == 0.0 and r.is_disinformation is False


def test_lib10_ai_without_key_abstains():
    from disinfolib.analysis.detectors.ai_detector import AIDetector
    r = EnsembleAnalyzer([RuleBasedDetector(), AIDetector(api_key="")]).analyze(
        "Усі вже давно зрозуміли правду, і тільки наївні досі вірять офіційним заявам.", "uk")
    assert r.detector_scores.get("ai") == 0.0


if __name__ == "__main__":
    sys.exit(main())
