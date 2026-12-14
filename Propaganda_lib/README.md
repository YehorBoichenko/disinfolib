# Система виявлення пропаганди

> Версія: 3.5.0
> Статус: Production Ready
> Рушій аналізу: disinfolib

Серверний застосунок для автоматичного виявлення пропаганди та дезінформації в новинних потоках. Збирає тексти з RSS-стрічок українських ЗМІ, аналізує трьома незалежними методами і зберігає результати в базі даних.

---

## Зміст

1. [Що це і як працює](#що-це-і-як-працює)
2. [Системні вимоги](#системні-вимоги)
3. [Встановлення](#встановлення)
4. [Конфігурація](#конфігурація)
5. [Запуск](#запуск)
6. [API](#api)
7. [Troubleshooting](#troubleshooting)

---

## Що це і як працює

Застосунок збирає новини з 4 джерел кожні 5 хвилин і аналізує кожну статтю трьома детекторами:

**Як працює детекція** (три методи):

| Метод | Вага | Що робить | Обмеження |
|---|---|---|---|
| rule_based | 1.0 | Пошук по YAML-словниках (uk/ru/en): маркери, фрази, regex | Тільки примітивна відкрита пропаганда. Не бачить контексту, іронії, фреймінгу |
| ml | 1.0 | Zero-shot семантика mDeBERTa-v3 — доповнює словники семантичними сигналами | Схильний до false positives на воєнній тематиці. Вага знижується якщо rule_based мовчить |
| ai | окремо | LLM-аналіз повного тексту через Moonshot (fallback: Gemini → OpenRouter) | Потребує API-ключ. Архітектурно відокремлений від disinfolib — запускається асинхронно |

Фінальний score = зважене середнє по активних детекторах. Детектор що нічого не знайшов — абстентується. AI-аналіз оновлює score окремо після завершення HTTP-запиту.

**Чому disinfolib окремо:**

| Підхід | Переваги | Недоліки |
|---|---|---|
| Власний детектор у застосунку | Простіше | Дублювання коду, не можна перевикористати |
| disinfolib (окрема бібліотека) | Єдина точка оновлення патернів і моделей, тестується окремо | Потрібне встановлення |

---

## Системні вимоги

| Компонент | Мінімум |
|---|---|
| Python | 3.11 або новіший |
| RAM | 2 GB (4 GB рекомендовано — ML модель займає ~280 MB) |
| Диск | 2 GB (500 MB код + 280 MB ML модель + місце для БД) |
| ОС | Windows 10+, Ubuntu 20.04+, macOS 12+ |
| Інтернет | Потрібен для збору новин та AI-аналізу |

---

## Встановлення

**Детальна інструкція з усіма кроками — у файлі [INSTALL.md](INSTALL.md)**

Швидкий старт на Windows:

```
install.bat
```

Вручну:

`install.bat` створює віртуальне середовище `venv\` і ставить усі пакети в нього.

Вручну (Windows):

```bat
:: 1. Створити віртуальне середовище
python -m venv venv

:: 2. Встановити disinfolib (потрібен архів disinfolib поряд)
venv\Scripts\python.exe -m pip install -e "..\disinfolib[ml,telegram]"

:: 3. Встановити залежності застосунку
venv\Scripts\python.exe -m pip install -r requirements.txt
```

На Linux / macOS — те саме з `python3 -m venv venv` і `venv/bin/python`.

---

## Конфігурація

Всі налаштування — у файлі `.env` у корені проекту. Скопіюйте `.env.example` в `.env` і заповніть:

```env
# Основний AI детектор (Moonshot AI)
KIMI_API_KEY=sk-your-key-here

# Резерв 1: Google Gemini (безкоштовно: 20 запитів/добу)
GEMINI_API_KEY=AIzaSy-your-key-here

# Резерв 2: OpenRouter (безкоштовні моделі)
OPENROUTER_API_KEY=sk-or-your-key-here
```

**Як отримати ключ Moonshot (KIMI_API_KEY):**

1. Зайдіть на [platform.kimi.ai](https://platform.kimi.ai)
2. Зареєструйтесь, перейдіть у **API Keys** → **Create API Key**
3. Поповніть баланс: **Billing** → мінімум $1
4. Ціна: ~$0.55/M вхідних токенів. Один аналіз статті < $0.001

**Як отримати ключ Gemini (GEMINI_API_KEY):**

1. Зайдіть на [aistudio.google.com](https://aistudio.google.com)
2. **Get API key** → **Create API key**
3. Безкоштовний тир: 20 запитів/добу

### Джерела новин

Налаштовуються у `config/config.yaml`:

```yaml
data_sources:
  poll_interval_seconds: 300  # інтервал збору в секундах
  max_articles_per_source: 30
  rss_sources:
    - name: "Google News"
      url: "https://news.google.com/rss/search?q=ukraine&hl=uk&gl=UA&ceid=UA:uk"
    - name: "Укрправда"
      url: "https://www.pravda.com.ua/rss/"
    - name: "УНІАН"
      url: "https://rss.unian.net/site/news_ukr.rss"
    - name: "НВ"
      url: "https://nv.ua/rss/all.xml"
```

### Telegram-канали

Пости з публічних Telegram-каналів аналізуються так само, як статті. Коротко:

1. Отримайте `api_id` / `api_hash` на [my.telegram.org](https://my.telegram.org) → **API development tools**
2. Заповніть у `.env`: `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_PHONE`
3. Один раз запустіть `telegram_login.bat` і введіть код, який прийде в Telegram — створиться `data\telegram.session`
4. Вкажіть канали у `config/config.yaml`:

```yaml
data_sources:
  telegram:
    enabled: true
    poll_interval_seconds: 120
    messages_per_channel: 20
    channels: ["@uniannet", "@ukrpravda_news"]
```

Без ключів або авторизації Telegram-колектор просто вимикається з попередженням у логах — RSS працює як завжди. Детальніше — [INSTALL.md, розділ 10](INSTALL.md#10-telegram-канали).

### Алерти в Telegram-бот

Повідомлення про статті з пріоритетом `critical`: заповніть `TELEGRAM_BOT_TOKEN` і `TELEGRAM_ALERT_CHAT_ID` у `.env`, перевірте командою `venv\Scripts\python.exe -m src.alerts.telegram_alerts`. Детальніше — [INSTALL.md, розділ 11](INSTALL.md#11-алерти-в-telegram-бот).

### Grafana

Дашборд зі статистикою з `data/propaganda.db` (лише читання): `winget install GrafanaLabs.Grafana.OSS`, потім `grafana_setup.bat` від імені адміністратора, далі `http://localhost:3000`. Детальніше — [INSTALL.md, розділ 12](INSTALL.md#12-дашборд-у-grafana).

---

## Запуск

### Windows

```bat
start.bat
```

`start.bat` запускає застосунок через `venv\`. Або вручну:

```bat
venv\Scripts\python.exe run.py
```

### Linux / macOS

```bash
venv/bin/python run.py
```

Після запуску застосунок доступний за адресою: `http://localhost:8000`

**Перший запуск** завантажує ML модель (~280 MB) — займає 1–3 хвилини. Під час першого збору новин (2–4 хвилини) сторінка може не відповідати — дочекайтесь у логах рядка `Всього зібрано: N нових повідомлень`.

---

## API

### GET /

Головний дашборд з таблицею статей та статистикою.

### GET /article/{id}

Детальна картка статті: результати всіх трьох детекторів, виявлені техніки та маркери, пояснення AI українською.

### GET /api/messages/recent

JSON список останніх статей.

```bash
curl "http://localhost:8000/api/messages/recent?limit=20"
```

### GET /api/stats

Статистика за 24 години.

```bash
curl http://localhost:8000/api/stats
```

### GET /health

Перевірка стану сервера.

```bash
curl http://localhost:8000/health
```

---

## Troubleshooting

**`ModuleNotFoundError: No module named 'disinfolib'`**

Застосунок запущено не через venv. Використовуйте `start.bat` або `venv\Scripts\python.exe run.py`. Якщо не допомогло:

```bat
venv\Scripts\python.exe -m pip install -e "..\disinfolib[ml]"
```

**`ModuleNotFoundError: No module named 'trafilatura'`**

```bat
venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Порт 8000 зайнятий**

Зупиніть попередній запуск. Або змініть порт у `config/config.yaml`:

```yaml
api:
  port: 8001
```

**ML модель не завантажується**

При першому запуску потрібен інтернет. Якщо в офлайн-середовищі:

```bash
# Спочатку завантажте модель з інтернетом:
set HF_HUB_OFFLINE=0
set TRANSFORMERS_OFFLINE=0
venv\Scripts\python.exe run.py
# Після завантаження модель кешується автоматично
```

**AI детектор повертає 0.00**

Перевірте:
1. `KIMI_API_KEY` у файлі `.env` присутній і починається з `sk-`
2. На рахунку Moonshot є баланс (мінімум $0.01)
3. Перевірте логи — там буде конкретна помилка

**База даних**

SQLite файл: `data/propaganda.db`. Для перегляду — [DB Browser for SQLite](https://sqlitebrowser.org/).

Для очищення і свіжого старту — видаліть `data/propaganda.db` і перезапустіть застосунок.
