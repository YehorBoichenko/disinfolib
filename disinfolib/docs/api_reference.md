# API Reference

## TextAnalyzer

```python
from disinfolib import TextAnalyzer

analyzer = TextAnalyzer(
    config=None,          # DisinfoConfig або None (використовуються defaults)
    detectors=None,       # список детекторів або None (всі доступні)
)
```

### Методи

#### `analyze(text, language=None) -> AnalysisResult`

Аналізує один текст.

| Параметр | Тип | Опис |
|----------|-----|------|
| `text` | `str` | Текст для аналізу |
| `language` | `str \| None` | ISO 639-1 код мови або None для автодетекції |

**Повертає:** `AnalysisResult`

#### `analyze_batch(texts, language=None) -> List[AnalysisResult]`

Аналізує список текстів.

---

## AnalysisResult

```python
result.text               # str: оригінальний текст
result.language           # str: "uk", "ru", "en", ...
result.score              # float: 0.0 – 1.0
result.is_disinformation  # bool: score >= threshold
result.confidence         # float: впевненість (середнє детекторів)
result.threshold          # float: поріг, що використовувався
result.techniques         # List[PropagandaTechnique]
result.technique_names    # List[str]: ["appeal_to_fear", ...]
result.detector_scores    # Dict[str, float]: {"rule_based": 0.85}
result.found_markers      # List[str]: знайдені маркери
result.explanation        # Optional[str]: пояснення (якщо AI детектор)
result.keywords           # List[str]
result.processed_at       # datetime

result.to_dict()          # -> Dict
result.to_json()          # -> str
```

---

## DisinfoBroker

```python
from disinfolib import DisinfoBroker, DisinfoConfig

broker = DisinfoBroker(config=None)
```

### Додавання джерел

```python
# RSS
broker.add_source("rss", urls=["https://example.com/rss"], poll_interval=300)

# Файл
broker.add_source("file", path="data/messages.jsonl")

# Власний об'єкт
from disinfolib import RSSSource
broker.add_source(RSSSource(urls=[...], one_shot=True))
```

### Стрімінг

```python
# Синхронний (блокуючий)
for result in broker.stream():
    print(result.score)

# Асинхронний
async for result in broker.astream():
    print(result.score)

# Фоновий потік
broker.start()
# ... інша логіка ...
broker.stop()
broker.wait(timeout=10)
```

### Підписки на події

```python
@broker.on("detection")          # тільки дезінформація
def on_detect(event: StreamResult):
    send_alert(event)

@broker.on("result")             # всі результати
def on_result(event: StreamResult):
    log(event)

@broker.on("error")
def on_error(exc: Exception):
    print(exc)
```

---

## StreamResult

```python
event.message_id          # str: унікальний ID
event.source_id           # str: "rss_pravda"
event.source_type         # str: "rss" | "file" | "telegram" | ...
event.source_name         # str: "Українська правда"
event.title               # Optional[str]
event.text                # str
event.url                 # Optional[str]
event.author              # Optional[str]
event.published_at        # Optional[datetime]
event.collected_at        # datetime
event.result              # AnalysisResult (повний результат аналізу)
event.score               # float (властивість через result)
event.is_disinformation   # bool (властивість через result)
event.extra               # Dict[str, Any]: додаткові поля

event.to_dict()
event.to_json()
```

---

## DisinfoConfig

```python
from disinfolib import DisinfoConfig

config = DisinfoConfig(
    threshold=0.35,
    languages=["uk", "ru", "en"],
    auto_detect_language=True,
    detectors=["rule_based"],    # або ["rule_based", "ml", "ai"]
    ai_provider=None,            # "gemini" | "openrouter" | "openai"
    ai_api_key=None,
    stream_buffer_size=100,
    log_level="WARNING",
    patterns_dir=None,           # Path до кастомних YAML-патернів
)

# З файлу YAML
config = DisinfoConfig.from_yaml("disinfolib.yaml")

# Зі змінних середовища (DISINFOLIB_THRESHOLD=0.4 тощо)
config = DisinfoConfig.from_env()
```

---

## Storage

### SQLiteStorage

```python
from disinfolib import SQLiteStorage

storage = SQLiteStorage("results.db")

storage.save(stream_result)
storage.count()                        # -> int
storage.query(
    limit=100,
    offset=0,
    only_disinformation=False,
    source_id=None,
)                                      # -> List[Dict]
storage.stats()                        # -> Dict (rate, avg_score, by_source, ...)
storage.close()

# Як context manager
with SQLiteStorage("results.db") as s:
    s.save(result)
```

### CSVStorage

```python
from disinfolib import CSVStorage

storage = CSVStorage("results.csv", delimiter=",")
storage.save(result)
storage.close()
```

### InMemoryStorage

```python
from disinfolib import InMemoryStorage

storage = InMemoryStorage(max_size=1000)
storage.save(result)
storage.results                    # List[StreamResult]
storage.disinformation_results     # List[StreamResult] — тільки виявлені
storage.disinformation_rate        # float
storage.stats()
storage.clear()
```

---

## Моніторинг

### StatsTracker

```python
from disinfolib import StatsTracker

tracker = StatsTracker()
broker.add_monitor(tracker)

stats = tracker.get_stats()
stats.total_processed        # int
stats.disinformation_count   # int
stats.disinformation_rate    # float
stats.avg_score              # float
stats.by_source              # Dict[str, Dict]
stats.by_technique           # Dict[str, int]
stats.by_language            # Dict[str, int]
stats.top_markers            # List[Tuple[str, int]]
stats.hourly_breakdown       # Dict[str, int]
stats.rate_last_100          # float (ковзне вікно)
```

### AlertManager

```python
from disinfolib import AlertManager, AlertRule

manager = AlertManager(check_every=10)
manager.add_rule(AlertRule(
    name="high_rate",
    condition=lambda stats: stats.disinformation_rate > 0.30,
    handler=lambda alert: print(alert),
    severity="warning",     # "info" | "warning" | "critical"
    cooldown=600.0,         # секунд між повторними алертами
    message="Перевищено поріг 30%",
))

broker.add_monitor(manager)

# Доступ до спрацьованих алертів
for alert in manager.history:
    print(alert.rule_name, alert.severity, alert.triggered_at)
```

### DisinfoMetrics (Prometheus)

```python
from disinfolib import DisinfoMetrics

metrics = DisinfoMetrics(namespace="disinfolib")
broker.add_monitor(metrics)

# Prometheus text/plain для /metrics ендпоінту
print(metrics.to_prometheus_text())

# Або як словник
d = metrics.to_dict()
```

---

## PropagandaTechnique

```python
from disinfolib import PropagandaTechnique

# Всі доступні техніки:
list(PropagandaTechnique)

# Мітка мовою
from disinfolib.models.technique import get_technique_label
get_technique_label(PropagandaTechnique.APPEAL_TO_FEAR, "uk")  # "Апеляція до страху"
get_technique_label(PropagandaTechnique.APPEAL_TO_FEAR, "en")  # "Appeal to Fear"
```

Повний список технік: [techniques.md](techniques.md)
