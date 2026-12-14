# Розширення бібліотеки

## Власний детектор

```python
from disinfolib import BaseDetector
from disinfolib.analysis.detectors.base import DetectorResult

class KeywordDetector(BaseDetector):
    """Приклад детектора за ключовими словами."""
    name = "keyword"
    weight = 0.3        # Вага в ensemble (0.0–2.0)

    DANGER_WORDS = {"секретно", "засекречено", "змова", "вбивають"}

    def detect(self, text: str, language: str) -> DetectorResult:
        text_lower = text.lower()
        found = [w for w in self.DANGER_WORDS if w in text_lower]
        score = min(len(found) * 0.2, 1.0)

        return DetectorResult(
            score=score,
            techniques=[],       # List[PropagandaTechnique]
            found_markers=found,
            explanation=f"Знайдено слів: {len(found)}",
        )
```

### Підключення до аналізатора

```python
from disinfolib import TextAnalyzer

analyzer = TextAnalyzer()
analyzer.add_detector(KeywordDetector())

result = analyzer.analyze("Секретна змова вбивають нас!")
print(result.detector_scores)  # {"rule_based": ..., "keyword": 0.4}
```

### Підключення до брокера

```python
from disinfolib import DisinfoBroker

broker = DisinfoBroker()
broker.add_detector(KeywordDetector())
broker.add_source("rss", urls=["https://example.com/rss"])

for event in broker.stream():
    print(event.result.detector_scores)
```

---

## Власне джерело даних

```python
from disinfolib.sources.base import BaseSource
from disinfolib.models.message import RawMessage
from typing import Iterator

class DatabaseSource(BaseSource):
    """Читає тексти з PostgreSQL."""
    source_type = "database"

    def __init__(self, connection_string: str, source_id: str = "db"):
        super().__init__(source_id=source_id, source_name="Database")
        self._conn_str = connection_string

    def __iter__(self) -> Iterator[RawMessage]:
        import psycopg2
        conn = psycopg2.connect(self._conn_str)
        cursor = conn.cursor()
        cursor.execute("SELECT id, title, content, url FROM articles WHERE processed = FALSE")

        for row in cursor:
            yield self._make_message(
                message_id=str(row[0]),
                title=row[1],
                text=row[2],
                url=row[3],
            )

        conn.close()

    def close(self) -> None:
        super().close()
```

### Підключення

```python
broker = DisinfoBroker()
broker.add_source(DatabaseSource("postgresql://user:pass@localhost/mydb"))
```

---

## Власне сховище

```python
from disinfolib.storage.base import BaseStorage
from disinfolib.models.result import StreamResult

class ElasticsearchStorage(BaseStorage):
    """Зберігає результати в Elasticsearch."""

    def __init__(self, es_url: str, index: str = "disinfolib"):
        self._es_url = es_url
        self._index = index

    def save(self, result: StreamResult) -> None:
        import httpx
        doc = result.to_dict()
        httpx.post(
            f"{self._es_url}/{self._index}/_doc/{result.message_id}",
            json=doc,
        )

    def close(self) -> None:
        pass
```

---

## Власний монітор

Монітор — будь-який об'єкт з методом `track(result: StreamResult)`:

```python
class WebSocketMonitor:
    """Надсилає результати через WebSocket."""

    def __init__(self, send_func):
        self._send = send_func

    def track(self, result: StreamResult) -> None:
        import asyncio
        asyncio.create_task(
            self._send(result.to_json())
        )

# broker.add_monitor(WebSocketMonitor(ws.send_text))
```

---

## Власні патерни (додаткові маркери)

```python
from pathlib import Path
from disinfolib import DisinfoConfig, TextAnalyzer

config = DisinfoConfig(
    patterns_dir=Path("my_patterns"),  # директорія з *.yaml файлами
)

analyzer = TextAnalyzer(config=config)
```

Файли у `my_patterns/` перевизначають вбудовані за ключами технік.
Мова визначається полем `language:` у YAML.
