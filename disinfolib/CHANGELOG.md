# Changelog

Всі помітні зміни в цьому проекті документуються тут.

## [1.0.0] — 2026-05-27

### Додано

**Аналіз тексту**
- `TextAnalyzer` — аналіз одного тексту з автодетекцією мови
- `RuleBasedDetector` — 330+ маркерів для UK/RU/EN
- `MLDetector` — zero-shot класифікація через mDeBERTa-v3 (optional: `[ml]`)
- `AIDetector` — аналіз через Gemini / OpenRouter / OpenAI (optional: `[ai]`)
- `EnsembleAnalyzer` — зважена комбінація детекторів із консенсус-бонусом
- `PatternLoader` — завантаження патернів із YAML-файлів

**Моделі**
- `AnalysisResult` — результат аналізу одного тексту
- `StreamResult` — результат аналізу з потоку (метадані + AnalysisResult)
- `RawMessage` — вхідне повідомлення з джерела
- `PropagandaTechnique` — 23 техніки пропаганди (академічна класифікація)
- `DisinfoConfig` — Pydantic v2 конфігурація

**Джерела**
- `RSSSource` — RSS/Atom з дедублікацією SHA-256 та HTML-очисткою
- `TelegramSource` — Telegram-канали через Telethon (optional: `[telegram]`)
- `KafkaSource` — Apache Kafka топіки (optional: `[kafka]`)
- `FileSource` — JSONL, JSON, CSV, TXT, ZIP з можливістю repeat-loop

**Stream Engine**
- `DisinfoBroker` — головний клас з `stream()`, `astream()`, `start()`/`stop()`
- `StreamEngine` — паралельний запуск джерел через daemon threads + Queue
- `AnalysisPipeline` — RawMessage → StreamResult (sync + async)
- `EventBus` — pub/sub підписки на події (on/off/emit)

**Зберігання**
- `SQLiteStorage` — потокобезпечне збереження в SQLite (WAL mode, dedup)
- `CSVStorage` — запис у CSV з BOM (utf-8-sig, Excel-сумісний)
- `InMemoryStorage` — FIFO буфер для тестів та тимчасового зберігання

**Моніторинг**
- `StatsTracker` — статистика потоку (rate, by_source, sliding window 100)
- `AlertManager` — правила алертів із cooldown та callable-повідомленнями
- `DisinfoMetrics` — Prometheus text/plain метрики (Counter + Gauge, per-source labels)

**Підтримка мов**
- Українська (uk): 330+ маркерів у 23 техніках
- Російська (ru): 330+ маркерів
- Англійська (en): базові маркери
- Автодетекція через langdetect

### Технічні деталі

- Python 3.11+
- Потокобезпечність: threading.Lock у всіх storage/monitoring класах
- Thread-local SQLite з'єднання для паралельних записів
- Lazy imports для Telegram/Kafka (не ламають import без залежностей)
- Circular import prevention через TYPE_CHECKING + lazy method imports
