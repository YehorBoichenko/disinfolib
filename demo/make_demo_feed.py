# -*- coding: utf-8 -*-
"""
Генератор контрольованої демо-RSS-стрічки для захисту (лише стандартна бібліотека Python).

Використання:
    python make_demo_feed.py demo_test_data.jsonl demo_rss
    cd demo_rss
    python -m http.server 8001
    # у config/config.yaml застосунку додати джерело http://localhost:8001/feed.xml
    # (формат секції джерел — перевірити у фактичній конфігурації)

Що генерується:
    demo_rss/feed.xml          — RSS 2.0 зі свіжими датами публікації (UTC, «зараз» мінус кілька хвилин);
    demo_rss/items/<id>.html   — прості HTML-сторінки, щоб колектор міг завантажити повний текст.

Склад стрічки (див. FEED_PLAN): DT-01, DT-02, DT-03, DT-07, DT-18 (дослівний повтор DT-01),
DT-01 вдруге з іншим посиланням (E2E-02) і DT-19 (майже-дублікат).
Усі тексти вигадані й не описують реальних подій. Позначка «демо» є в заголовках і в meta description,
а не в тексті статті, щоб не потрапити в аналіз.

ВАЖЛИВО: використовувати окрему (чисту) копію бази застосунку — інакше демо-записи змінять показники
дашборда, а повторно оброблені посилання буде відкинуто дедублікацією.
"""
import html
import json
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

FEED_PLAN = [
    # (id запису в JSONL, slug сторінки, заголовок)
    ("DT-02", "dt-02", "Демо: міська рада затвердила графік ремонту шкіл"),
    ("DT-01", "dt-01", "Демо: «Усі вже давно зрозуміли правду»"),
    ("DT-03", "dt-03", "Demo: Everyone already knows the truth"),
    ("DT-07", "dt-07", "Демо: нічна атака на місто"),
    ("DT-18", "dt-18", "Демо: повтор тексту DT-01 з іншим заголовком"),
    ("DT-01", "dt-01-copy", "Демо: той самий текст DT-01 з іншого посилання"),
    ("DT-19", "dt-19", "Демо: майже-дублікат DT-01"),
]
BASE_URL = "http://localhost:8001"


def main(jsonl_path: str, out_dir: str) -> None:
    items = {}
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rec = json.loads(line)
                items[rec["id"]] = rec

    out = Path(out_dir)
    (out / "items").mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)

    entries = []
    for i, (rid, slug, title) in enumerate(FEED_PLAN):
        rec = items[rid]
        text = rec["text"]
        link = f"{BASE_URL}/items/{slug}.html"
        page = (
            "<!doctype html><html lang=\"uk\"><head><meta charset=\"utf-8\">"
            "<meta name=\"description\" content=\"Демонстраційний вигаданий текст для захисту практики\">"
            f"<title>{html.escape(title)}</title></head><body><article>"
            f"<h1>{html.escape(title)}</h1><p>{html.escape(text)}</p>"
            "</article></body></html>"
        )
        (out / "items" / f"{slug}.html").write_text(page, encoding="utf-8")
        pub = format_datetime(now - timedelta(minutes=2 * (len(FEED_PLAN) - i)))
        entries.append(
            "    <item>\n"
            f"      <title>{html.escape(title)}</title>\n"
            f"      <link>{link}</link>\n"
            f"      <guid isPermaLink=\"true\">{link}</guid>\n"
            f"      <pubDate>{pub}</pubDate>\n"
            f"      <description>{html.escape(text)}</description>\n"
            "    </item>"
        )

    feed = (
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<rss version=\"2.0\">\n  <channel>\n"
        "    <title>Disinfolib demo feed</title>\n"
        f"    <link>{BASE_URL}/</link>\n"
        "    <description>Контрольована демо-стрічка (вигадані тексти)</description>\n"
        "    <language>uk</language>\n"
        f"    <lastBuildDate>{format_datetime(now)}</lastBuildDate>\n"
        + "\n".join(entries)
        + "\n  </channel>\n</rss>\n"
    )
    (out / "feed.xml").write_text(feed, encoding="utf-8")
    print(f"Згенеровано {out / 'feed.xml'} ({len(entries)} записів) і {len(entries)} HTML-сторінок у {out / 'items'}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1], sys.argv[2])
