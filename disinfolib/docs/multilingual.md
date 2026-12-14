# Багатомовність

## Підтримувані мови

| Код | Мова | Rule-based | ML (zero-shot) | Лематизація |
|-----|------|-----------|----------------|-------------|
| `uk` | Українська | Так (330+ маркерів) | Так | pymorphy3 |
| `ru` | Російська | Так (330+ маркерів) | Так | pymorphy3 |
| `en` | Англійська | Так | Так | NLTK WordNet |
| інші | — | Частково (multilingual) | Так (mDeBERTa) | — |

---

## Автодетекція мови

Бібліотека автоматично визначає мову через `langdetect`:

```python
from disinfolib import TextAnalyzer

analyzer = TextAnalyzer()
result = analyzer.analyze("This is a neutral text in English")
print(result.language)  # "en"
```

Щоб вказати мову явно:

```python
result = analyzer.analyze(text, language="uk")
```

**Мінімальна довжина для надійної детекції:** 30+ символів.
Короткі тексти (<20 символів) повертають `language="unknown"`.

---

## Структура патернів

Кожна мова має окремий YAML-файл:

```
disinfolib/analysis/patterns/
├── uk.yaml          # Українська
├── ru.yaml          # Російська
└── en.yaml          # Англійська
```

### Формат YAML-файлу

```yaml
version: "1.0"
language: "uk"

techniques:
  appeal_to_fear:
    weight: 1.2
    markers:            # Окремі слова (пошук у будь-якій позиції)
      - "загроза"
      - "небезпека"
    phrases:            # Фрази (пошук точного збігу)
      - "небезпека для кожного"
      - "знищать усіх"
    regex:              # Регулярні вирази (опціонально)
      - "\\bзаг[ао](?:за|рожу)\\w*"
```

---

## Додавання власної мови

### Крок 1: Створіть YAML-файл

```yaml
# my_patterns/pl.yaml
version: "1.0"
language: "pl"

techniques:
  appeal_to_fear:
    weight: 1.2
    markers:
      - "zagrożenie"
      - "niebezpieczeństwo"
      - "katastrofa"
  loaded_language:
    weight: 1.0
    markers:
      - "straszny"
      - "koszmarny"
```

### Крок 2: Завантажте кастомні патерни

```python
from pathlib import Path
from disinfolib import DisinfoConfig, TextAnalyzer

config = DisinfoConfig(
    patterns_dir=Path("my_patterns"),  # де шукати *.yaml файли
    languages=["pl"],
)

analyzer = TextAnalyzer(config=config)
result = analyzer.analyze("To jest tekst z zagrożeniem!", language="pl")
```

---

## NLP Лематизація

Лематизація зменшує слово до кореневої форми перед порівнянням із патернами:
- `небезпечний`, `небезпечного`, `небезпечним` → `небезпечний`

```python
# Автоматично використовується для uk/ru (потрібен pymorphy3)
# pip install pymorphy3

# Для EN використовується NLTK
# pip install nltk
# python -m nltk.downloader wordnet
```

Якщо залежності не встановлені — бібліотека працює без лематизації (менш точний результат).
