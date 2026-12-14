import asyncio
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.analysis.kimi_analyzer import get_kimi_analyzer
from src.storage.database import DB_PATH


async def backfill(limit: int = 5):
    kimi = get_kimi_analyzer()
    if not kimi:
        print("Kimi not available — check KIMI_API_KEY in .env")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, title, content, url, language FROM messages "
        "WHERE (ai_explanation IS NULL OR ai_explanation = '') "
        "ORDER BY collected_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    print(f"Articles to backfill: {len(rows)}")

    ok = 0
    for row in rows:
        base_text = f"{row['title']} {row['content']}".strip()
        # Try to fetch full article text
        full_text = base_text
        url = row["url"] or ""
        if url:
            try:
                import aiohttp as _aiohttp
                from trafilatura import extract as _extract
                async with _aiohttp.ClientSession() as s:
                    async with s.get(url, timeout=_aiohttp.ClientTimeout(total=15),
                                     headers={"User-Agent": "Mozilla/5.0"}, ssl=False) as r:
                        if r.status == 200:
                            html = await r.text(errors="replace")
                            fetched = _extract(html, include_comments=False, no_fallback=False)
                            if fetched and len(fetched) > len(base_text):
                                full_text = fetched[:6000]
                                print(f"  fetched {len(full_text)} chars from {url[:50]}")
            except Exception:
                pass
        lang = row["language"] or "uk"
        try:
            result = await kimi.analyze(full_text[:4000], language=lang)
            conn.execute(
                "UPDATE messages SET ai_score=?, ai_techniques=?, ai_markers=?, ai_explanation=? WHERE id=?",
                (
                    result["ai_score"],
                    json.dumps(result["ai_techniques"], ensure_ascii=False),
                    json.dumps(result["ai_markers"], ensure_ascii=False),
                    result["ai_explanation"],
                    row["id"],
                ),
            )
            conn.commit()
            print(f"  OK {row['id'][:20]}  score={result['ai_score']:.2f}  techs={result['ai_techniques']}")
            ok += 1
        except Exception as e:
            print(f"  ERR {row['id'][:20]}: {e}")

    conn.close()
    print(f"\nDone: {ok}/{len(rows)} updated")


if __name__ == "__main__":
    asyncio.run(backfill())
