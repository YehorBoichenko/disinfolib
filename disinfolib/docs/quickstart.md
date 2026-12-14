# Швидкий старт

## Що таке disinfolib?

**disinfolib** — Python-бібліотека для виявлення дезінформації та пропаганди у текстових потоках.
Вона дозволяє:

- аналізувати окремі тексти та отримувати score від 0.0 до 1.0
- моніторити потоки даних (RSS, Telegram, Kafka, файли)
- виявляти конкретні техніки пропаганди (апеляція до страху, демонізація та ін.)
- зберігати результати у SQLite або CSV
- отримувати Prometheus-метрики

## Встановлення

### Мінімальне встановлення (тільки rule-based детектор, без ML)

```bash
pip install disinfolib
```

### З підтримкою RSS

```bash
pip install "disinfolib[rss]"
```

### З ML-детектором (потрібен PyTorch ~2–3 ГБ)

```bash
pip install "disinfolib[ml]"
```

### Повне встановлення

```bash
pip install "disinfolib[all]"
```

---

## Аналіз одного тексту

```python
from disinfolib import TextAnalyzer

analyzer = TextAnalyzer()
result = analyzer.analyze("Вороги знищать усіх! Небезпека для кожного!")

print(result.score)              # 0.72
print(result.is_disinformation)  # True
print(result.language)           # "uk"
print(result.technique_names)    # ["appeal_to_fear", "loaded_language"]
```

## Потоковий моніторинг

```python
from disinfolib import DisinfoBroker

broker = DisinfoBroker()
broker.add_source("rss", urls=["https://www.pravda.com.ua/rss/"])

for event in broker.stream():
    if event.is_disinformation:
        print(f"[{event.score:.2f}] {event.title}")
```

## Збереження результатів

```python
from disinfolib import DisinfoBroker, SQLiteStorage

broker = DisinfoBroker()
broker.add_source("rss", urls=["https://example.com/rss"])
broker.add_storage(SQLiteStorage("results.db"))

for event in broker.stream():
    pass  # результати автоматично пишуться в БД
```

## Наступні кроки

- [API Reference](api_reference.md) — повна документація класів
- [Техніки пропаганди](techniques.md) — що і як виявляє бібліотека
- [Розширення](extending.md) — власні детектори, джерела, storage
- [Багатомовність](multilingual.md) — підтримка мов та патерни
