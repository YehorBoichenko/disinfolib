# FACTS — що реально робить код (для демо і відповідей комісії)

Зібрано читанням коду 2026-10-21. Шляхи — відносно `D:\DIPLOM\`.
`LIB` = `disinfolib/disinfolib/`, `APP` = `Propaganda_lib/`.

> **Важливо про версію коду.** Код застосунку змінювався 2026-10-21 (після звіту від 29.05):
> ML-аналіз винесено в окремий потік (пункт c), виправлено параметри запиту до Kimi
> (`temperature`, `thinking`), додано Telegram-колектор. Пункти нижче описують код **станом на 2026-10-21**.
> Там, де поведінка до змін була іншою, це сказано явно. Бібліотеку `disinfolib` не змінювали.

---

## a) Шляхи імпорту

| Клас | Модуль (визначення) | Також експортується з `disinfolib` |
|---|---|---|
| `EnsembleAnalyzer` | `disinfolib.analysis.ensemble` — `LIB/analysis/ensemble.py:17` | так — `LIB/__init__.py:39` |
| `RuleBasedDetector` | `disinfolib.analysis.detectors.rule_based` — `LIB/analysis/detectors/rule_based.py:25` | так — `LIB/__init__.py:38` |
| `MLDetector` | `disinfolib.analysis.detectors.ml_detector` — `LIB/analysis/detectors/ml_detector.py:147` (клас), `weight = 1.0` `:161` | **ні** (лише з модуля) |
| `AIDetector` | `disinfolib.analysis.detectors.ai_detector` — `LIB/analysis/detectors/ai_detector.py:101`, `weight = 1.5` `:127` | **ні** (лише з модуля) |
| `BaseDetector` | `disinfolib.analysis.detectors.base` — `LIB/analysis/detectors/base.py:39` | так — `LIB/__init__.py:37` |
| `DetectorResult` | `disinfolib.analysis.detectors.base` — `LIB/analysis/detectors/base.py:15` (dataclass: `score`, `techniques`, `found_markers`, `explanation`, `technique_scores`) | так — `LIB/__init__.py:37` |

Імпорти, які «вгадав» `demo_disinfolib.py`, **збігаються** з фактичними.

Сигнатури: `EnsembleAnalyzer(detectors, threshold=0.35)` (`ensemble.py:33-37`), `.analyze(text, language)` (`:43`);
`AIDetector(provider="gemini", api_key="", model=None, timeout=30.0, max_chars=4000)` (`ai_detector.py:129-136`);
`MLDetector(model_name=…, technique_threshold=0.68, max_chars=2000, min_chars=150)` (`ml_detector.py:163-169`, поріг `:50`).

**Розбіжність у документації бібліотеки:** опис поля `detectors` у `LIB/config/schema.py:57-65` каже «ml (w=1.3)», а фактична вага `MLDetector.weight = 1.0` (`ml_detector.py:161`, коментар «Знижено з 1.3»). Діє 1.0.

## b) TextAnalyzer з автовизначенням мови

- Є: `from disinfolib import TextAnalyzer` (`LIB/__init__.py:36`), клас — `LIB/analysis/text_analyzer.py:55`.
- Створення: `TextAnalyzer()` — усі параметри необов'язкові: `config`, `detectors`, `threshold`, `languages`, `patterns_dir` (`text_analyzer.py:78-85`).
- Виклик: `analyzer.analyze(text, language=None)` (`:123-127`). Якщо `language=None` і `auto_detect_language=True` (типово, `LIB/config/schema.py:52-55`) — мова визначається `LanguageDetector` на основі `langdetect` (`:144-150`).
- Повертає `AnalysisResult` (`LIB/models/result.py`): `text, language, score, is_disinformation, confidence, threshold, techniques, detector_scores, found_markers, explanation, keywords, processed_at` + властивості `technique_names`, `technique_labels`, `priority` (`result.py:25-63`).
- Обмеження, які варто знати:
  - тексти коротші за **40 символів** (після `strip`) одразу дають порожній результат `score=0.0` без запуску детекторів (`text_analyzer.py:138-139`);
  - визначення мови: тексти коротші за 30 символів → fallback; мова поза `["uk","ru","en"]` → fallback = перша мова списку, тобто `"uk"` (`LIB/core/language_detector.py:50-87`);
  - перед аналізом текст очищується `clean_text` (HTML, URL, пробіли) (`text_analyzer.py:142`). `EnsembleAnalyzer` напряму такого очищення **не робить**;
  - типовий набір детекторів `["rule_based","ml","ai"]` (`schema.py:57-58`); `ml` підключається, якщо встановлено transformers/torch; `ai` **тихо пропускається**, якщо не задано `ai_api_key` (`text_analyzer.py:215-218`; ключ з env `DISINFOLIB_AI_API_KEY`, `schema.py:30`);
  - набір детекторів можна задати змінною середовища **лише у JSON-форматі**: `DISINFOLIB_DETECTORS=["rule_based"]` працює (перевірено), а `DISINFOLIB_DETECTORS=rule_based` падає з `SettingsError` — pydantic-settings розбирає список як JSON до того, як спрацює валідатор `validate_detectors` (`schema.py:148-153`), тож розбір рядка через кому для env фактично не працює. Так само для `DISINFOLIB_LANGUAGES`.

## c) Як RSS-колектор застосунку викликає аналіз

- Колектор створює один `TextAnalyzer()` на модуль (`APP/src/collectors/google_news_collector.py:26`) і аналізує текст `f"{title} {description}"` (`:209`). **Заголовок RSS входить в аналізований текст.**
- **Зараз (з 2026-10-21):** аналіз виконується через `loop.run_in_executor` в окремому `ThreadPoolExecutor(max_workers=1)` (`:32`, `:85-88`, виклик `:210`). Цикл подій ML-інференсом **не блокується**; аналізи йдуть строго послідовно в одному потоці.
- **До 2026-10-21:** `_analyzer.analyze(text)` викликався **напряму в корутині** `_collect_source`, і ML-інференс **блокував** цикл подій: під час збору дашборд не відповідав, а паралельні RSS-запити падали з `TimeoutError` (спостерігалося 2026-10-21 до виправлення).
- Інші операції в корутині: `feedparser.parse` (`:192`) і запис у SQLite (`save_message`, `:223`) — синхронні, але короткі.

## d) AI/LLM-аналіз: коли запускається і як обмежено паралелізм

- AI-аналіз запускається **для кожної нової статті** без умови за score: `asyncio.create_task(_analyze_ai_background(...))` (`google_news_collector.py:226`). Єдина умова — наявність `KIMI_API_KEY` (`_analyze_ai_background`, `:122-124`; `APP/src/analysis/kimi_analyzer.py`, `get_kimi_analyzer`).
- Перед запитом колектор завантажує повну сторінку статті через `trafilatura` (`_fetch_full_text`, `:91`), fallback — RSS-текст.
- Паралельність: `asyncio.Semaphore(5)` на запити Kimi (`kimi_analyzer.py:38-45`, використання `:59`).
- Резерв: при помилці або 429 від Kimi — Gemini, потім OpenRouter (`kimi_analyzer.py:124-135`).
- AI застосунку — **це не `AIDetector` бібліотеки**: окремий асинхронний модуль `APP/src/analysis/kimi_analyzer.py`. `AIDetector` у застосунку не використовується (ключ `DISINFOLIB_AI_API_KEY` не задано, тому `TextAnalyzer` колектора працює з `rule_based` + `ml`).

## e) Дедублікація

- ID статті: `sha256(link + title + source_name)[:16]` (`google_news_collector.py:238-240`). **Текст і дата не хешуються.**
- Перед аналізом: `if message_exists(uid): continue` (`:197-199`).
- SQLite: `id TEXT PRIMARY KEY` (`APP/src/storage/database.py:52`) — унікальність є через первинний ключ. Але `save_message` робить `INSERT OR REPLACE` (`database.py:147`), тож повторний запис з тим самим id **перезапише** рядок, а не викличе помилку.
- Наслідок для демо-стрічки: той самий текст з **іншим посиланням або іншим заголовком** (DT-18, копія DT-01, DT-19) отримає новий id і з'явиться **окремим записом**. Дедублікації за змістом тексту немає.
- `message_title_exists` визначено (`database.py:338`), але ніде не викликається.
- Для Telegram (додано 2026-10-21): id = `sha256(url поста)[:16]` (`APP/src/collectors/telegram_collector.py`).

## f) DisinfoBroker у застосунку

- **Не використовується.** Застосунок імпортує з бібліотеки лише `TextAnalyzer` (`google_news_collector.py:11`) і `TelegramSource` (Telegram-колектор). Потік організовує власний колектор: цикл `start()` → `collect()` → `asyncio.sleep(poll_interval)`; запускається в `lifespan` (`APP/src/api/main.py:73-80`).

## g) Поріг «пропаганди» і поєднання оцінок

1. **Базова оцінка** (одразу після збору, `google_news_collector.py:42-82`):
   - `result.score` бібліотеки (поріг бібліотеки 0.35, `schema.py:40-41`) застосунок **не використовує як рішення**;
   - якщо `rule_based == 0` і `ml > 0` → `adjusted = ml * 0.35`, інакше `adjusted = result.score` (`:53-56`);
   - попередній `is_propaganda` = спрацювали **обидва**: `rule_based > 0` і `ml > 0.35` (`:58-60`);
   - пріоритет за `adjusted`: `≥0.55 critical`, `≥0.35 high`, `≥0.20 medium`, інакше `low` (`:35-39`).
2. **Після AI** (`APP/src/storage/database.py:277-301`):
   - `final = max(base, ai * 0.9)`, якщо `ai > 0`, інакше `base` (`:295`) — AI може лише підняти оцінку;
   - `is_propaganda = (ai ≥ 0.5) або (щонайменше 2 з 3: rule > 0, ml > 0.35, ai ≥ 0.35)` (`:298-301`);
   - пріоритет перераховується за `final` тими самими порогами.
3. Отже, **єдиного порогу немає**: «пропаганда» в застосунку — правило голосування детекторів, а не `score ≥ 0.35`.

## h) Секція RSS-джерел і локальна стрічка

- Формат (`APP/config/config.yaml`):
  ```yaml
  data_sources:
    poll_interval_seconds: 300
    max_articles_per_source: 30
    rss_sources:
      - name: "Назва"
        url: "https://…"
  ```
  Читається в `google_news_collector.py:137-143`.
- URL завантажується `aiohttp` без обмежень на схему чи хост (`:173-187`), тож `http://localhost:8001/feed.xml` технічно приймається. Невідомі назви джерел отримують `source_type = "rss"` (`_source_type`, `:254`).
- Шляхи `config/config.yaml`, `.env` і `data/propaganda.db` — **відносні до поточної теки** запуску (`APP/src/utils/config_loader.py:16-24`, `APP/src/storage/database.py:15`). Тому окреме демо-середовище можна підняти, запустивши `run.py` з іншої теки з власними `config/` і `data/`, без змін у коді.
- Перевірку на практиці див. у PROTOCOL.md (APP-кейси).

## Безпека: ключ Gemini у логах (знайдено під час прогону 2026-10-21)

- `AIDetector` для провайдера `gemini` передає ключ **у query-параметрі URL** (`?key=…`) (`LIB/analysis/detectors/ai_detector.py:206-232`). При HTTP-помилці `raise_for_status()` (`:232`) текст винятку містить повний URL, а `detect()` логує його з `exc_info=True` (`:173-175`) — **ключ потрапляє в лог відкритим текстом**.
- Під час прогону `ml_ai` (Gemini відповів `404` — модель `gemini-2.0-flash`, `ai_detector.py:89`, недоступна) ключ записався у `demo/runs/…_ml_ai.txt`. Файл одразу очищено (`***REDACTED***`), у демо-скрипт додано маскування виводу. **Ключ Gemini варто перевипустити**: він з'являвся у виводі.
- Виправлення в бібліотеці (не зроблено — правки бібліотеки поза межами демо): передавати ключ заголовком `x-goog-api-key` замість `?key=`, і не логувати URL запиту.
- AI-модуль застосунку (`APP/src/analysis/gemini_analyzer.py`) — окремий код, через `google-genai`; ця проблема стосується `AIDetector` бібліотеки.

## Що врахувати у відповідях комісії

- «Мова визначається автоматично» — так, але тільки в `TextAnalyzer` (langdetect); `EnsembleAnalyzer` приймає мову параметром.
- «Тексти < 40 символів» не аналізуються `TextAnalyzer` взагалі; ML пропускає тексти < 150 символів.
- «Дедублікація» — за посиланням, заголовком і джерелом, **не за текстом**.
- «AI — для кожної статті», обмеження — семафор на 5 запитів, а не фільтр за score.
- «Поріг 0.35» — це поріг бібліотеки; застосунок приймає рішення правилом голосування (пункт g).
- Вага ML у коді — 1.0, а не 1.3, як у описі конфігурації.
- Блокування циклу подій ML-аналізом було реальним і виправлене 2026-10-21 (пункт c).
