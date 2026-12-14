import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from typing import List, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from ..collectors.google_news_collector import GoogleNewsCollector, ai_catchup_loop
from ..collectors.telegram_collector import TelegramCollector
from ..storage.database import get_messages, get_message_by_id, get_statistics_24h
from ..utils.config_loader import config
from ..utils.logger import get_logger

logger = get_logger(__name__)

# ─── Pydantic models ──────────────────────────────────────────────────────────

class MessageResponse(BaseModel):
    id: str
    source_type: str
    source_name: str
    title: str
    content: str
    url: Optional[str] = None
    published_at: Optional[str] = None
    is_propaganda: bool
    ensemble_score: float
    detected_techniques: List[str]
    priority: str


class StatsResponse(BaseModel):
    total_messages_24h: int
    propaganda_count_24h: int
    threat_level_percent: float
    active_sources: int


# ─── WebSocket ────────────────────────────────────────────────────────────────

class WebSocketManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for conn in list(self.active_connections):
            try:
                await conn.send_json(message)
            except Exception:
                if conn in self.active_connections:
                    self.active_connections.remove(conn)


ws_manager = WebSocketManager()
_collector: Optional[GoogleNewsCollector] = None
_collector_task: Optional[asyncio.Task] = None
_tg_collector: Optional[TelegramCollector] = None
_tg_task: Optional[asyncio.Task] = None
_catchup_task: Optional[asyncio.Task] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _collector, _collector_task, _tg_collector, _tg_task, _catchup_task
    logger.info("Запуск застосунку...")
    _catchup_task = asyncio.create_task(ai_catchup_loop())
    _collector = GoogleNewsCollector(on_message=ws_manager.broadcast)
    _collector_task = asyncio.create_task(_collector.start())
    if config.get("data_sources.telegram.enabled", False):
        _tg_collector = TelegramCollector(on_message=ws_manager.broadcast)
        _tg_task = asyncio.create_task(_tg_collector.start())
    yield
    logger.info("Зупинка застосунку...")
    if _collector:
        await _collector.stop()
    if _collector_task:
        _collector_task.cancel()
    if _tg_collector:
        await _tg_collector.stop()
    if _tg_task:
        _tg_task.cancel()
    if _catchup_task:
        _catchup_task.cancel()


# ─── App ──────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Disinformation Detection System",
    description="Система виявлення дезінформації",
    version="3.0.0",
    lifespan=lifespan,
)

cors_origins = config.get("api.cors_origins", ["http://localhost:3000"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── HTML helpers ─────────────────────────────────────────────────────────────

_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0 }
body { background: #0f172a; color: #e2e8f0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; font-size: 14px }
a { color: inherit; text-decoration: none }
.header { background: #1e293b; border-bottom: 1px solid #334155; padding: 14px 24px; display: flex; align-items: center; gap: 12px }
.header h1 { font-size: 1rem; font-weight: 600; color: #f1f5f9 }
.badge { background: #ef4444; color: #fff; font-size: 0.7rem; padding: 2px 8px; border-radius: 9999px }
.wrap { padding: 20px 24px; max-width: 1400px; margin: 0 auto }
.stats { display: grid; grid-template-columns: repeat(4,1fr); gap: 14px; margin-bottom: 18px }
.card { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 16px }
.card .lbl { color: #94a3b8; font-size: 0.75rem; margin-bottom: 6px; text-transform: uppercase; letter-spacing: .05em }
.card .val { font-size: 1.8rem; font-weight: 700 }
.card .sub { color: #64748b; font-size: 0.75rem; margin-top: 4px }
.red { color: #ef4444 }
.orange { color: #f97316 }
.yellow { color: #eab308 }
.green { color: #22c55e }
.muted { color: #64748b }
.grid2 { display: grid; grid-template-columns: 1fr 300px; gap: 14px; margin-bottom: 18px }
.panel { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 16px }
.panel h2 { font-size: 0.78rem; font-weight: 600; color: #64748b; text-transform: uppercase; letter-spacing: .06em; margin-bottom: 14px }
table { width: 100%; border-collapse: collapse }
th { color: #64748b; font-size: 0.72rem; text-transform: uppercase; letter-spacing: .05em; padding: 6px 10px; border-bottom: 1px solid #334155; text-align: left; white-space: nowrap }
td { padding: 9px 10px; border-bottom: 1px solid #1a2438; vertical-align: top; line-height: 1.4 }
tr.clickable:hover td { background: #1a2d4a; cursor: pointer }
.pill { display: inline-block; padding: 2px 7px; border-radius: 9999px; font-size: 0.72rem; font-weight: 600; white-space: nowrap }
.pill-red { background: #450a0a; color: #fca5a5 }
.pill-green { background: #052e16; color: #86efac }
.pill-orange { background: #431407; color: #fdba74 }
.pill-yellow { background: #422006; color: #fde68a }
.pill-gray { background: #1e293b; color: #94a3b8; border: 1px solid #334155 }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #22c55e; display: inline-block; margin-right: 6px; animation: pulse 2s infinite }
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.4} }
/* Detail page */
.back { color: #60a5fa; font-size: 0.85rem; margin-bottom: 18px; display: inline-block }
.back:hover { text-decoration: underline }
.detail-grid { display: grid; grid-template-columns: 1fr 340px; gap: 18px; align-items: start }
.verdict { border-radius: 10px; padding: 20px; margin-bottom: 16px }
.verdict-prop { background: #2d0a0a; border: 1px solid #7f1d1d }
.verdict-ok { background: #0a1f14; border: 1px solid #14532d }
.score-bar { height: 8px; border-radius: 4px; background: #1e293b; margin: 8px 0 }
.score-fill { height: 8px; border-radius: 4px }
.detector-card { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 14px; margin-bottom: 10px }
.detector-name { font-size: 0.8rem; font-weight: 600; text-transform: uppercase; letter-spacing: .05em; margin-bottom: 8px }
.marker { display: inline-block; background: #1e293b; border: 1px solid #475569; border-radius: 4px; padding: 2px 6px; font-size: 0.78rem; margin: 2px; color: #fbbf24 }
.technique-row { display: flex; align-items: center; gap: 8px; padding: 8px 0; border-bottom: 1px solid #1e293b }
.technique-row:last-child { border-bottom: none }
"""


def _priority_pill(priority: str) -> str:
    mapping = {
        "critical": ("pill-red", "critical"),
        "high": ("pill-orange", "high"),
        "medium": ("pill-yellow", "medium"),
        "low": ("pill-green", "low"),
    }
    cls, label = mapping.get(priority, ("pill-gray", priority or "—"))
    return f'<span class="pill {cls}">{label}</span>'


def _score_color(score: float) -> str:
    if score >= 0.55: return "#ef4444"
    if score >= 0.35: return "#f97316"
    if score >= 0.2:  return "#eab308"
    return "#22c55e"


def _page(title: str, body: str) -> str:
    ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!DOCTYPE html>
<html lang="uk">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<title>{title}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="header">
  <span class="dot"></span>
  <h1><a href="/">Disinformation Detection System</a></h1>
  <span class="badge">LIVE</span>
  <nav style="margin-left:24px;display:flex;gap:20px">
    <a href="/" style="color:#94a3b8;font-size:0.85rem;transition:color .15s" onmouseover="this.style.color='#e2e8f0'" onmouseout="this.style.color='#94a3b8'">Дашборд</a>
    <a href="/help" style="color:#94a3b8;font-size:0.85rem;transition:color .15s" onmouseover="this.style.color='#e2e8f0'" onmouseout="this.style.color='#94a3b8'">Довідка</a>
  </nav>
  <span style="margin-left:auto;color:#64748b;font-size:0.8rem">{ts}</span>
</div>
<div class="wrap">{body}</div>
</body>
</html>"""


# ─── Dashboard ────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    from ..storage.database import get_techniques_distribution, get_hourly_stats

    stats   = get_statistics_24h()
    messages = get_messages(limit=30)
    techniques = get_techniques_distribution()
    hourly  = get_hourly_stats(hours=24)

    total   = stats.get("total_messages_24h", 0)
    prop    = stats.get("propaganda_count_24h", 0)
    threat  = stats.get("threat_level_percent", 0.0)
    sources = stats.get("active_sources", 0)

    # — stats cards —
    threat_cls = "red" if threat >= 50 else "orange" if threat >= 20 else "green"
    prop_cls   = "red" if prop > 0 else "green"

    cards = f"""
    <div class="stats">
      <div class="card"><div class="lbl">Повідомлень (24г)</div><div class="val">{total}</div><div class="sub">Google News RSS</div></div>
      <div class="card"><div class="lbl">Дезінформація виявлена</div><div class="val {prop_cls}">{prop}</div><div class="sub">за останні 24 год</div></div>
      <div class="card"><div class="lbl">Рівень загрози</div><div class="val {threat_cls}">{threat:.1f}%</div><div class="sub">{'Критичний' if threat>=50 else 'Середній' if threat>=20 else 'Низький'}</div></div>
      <div class="card"><div class="lbl">Активних джерел</div><div class="val">{sources}</div><div class="sub">унікальних видань</div></div>
    </div>"""

    # — hourly chart (SVG) —
    chart_rects = ""
    if hourly:
        max_t = max(h["total"] for h in hourly) or 1
        w = 700 / max(1, len(hourly))
        for i, h in enumerate(hourly):
            bh = int(h["total"] / max_t * 120)
            ph = int((h.get("propaganda") or 0) / max_t * 120)
            x  = int(i * w)
            bw = max(1, int(w) - 2)
            chart_rects += f'<rect x="{x}" y="{130-bh}" width="{bw}" height="{bh}" fill="#334155" rx="1"/>'
            if ph:
                chart_rects += f'<rect x="{x}" y="{130-ph}" width="{bw}" height="{ph}" fill="#ef4444" opacity="0.85" rx="1"/>'

    # — technique bars —
    tech_html = ""
    for t in techniques[:10]:
        pct = min(100, t["count"] / max(1, techniques[0]["count"]) * 100) if techniques else 0
        tech_html += f"""
        <div style="margin-bottom:9px">
          <div style="display:flex;justify-content:space-between;margin-bottom:3px">
            <span style="color:#cbd5e1;font-size:0.82rem">{t["name"]}</span>
            <span class="muted">{t["count"]}</span>
          </div>
          <div style="background:#0f172a;border-radius:4px;height:6px">
            <div style="background:#ef4444;width:{pct:.0f}%;height:6px;border-radius:4px"></div>
          </div>
        </div>"""

    grid = f"""
    <div class="grid2">
      <div class="panel">
        <h2>Активність за 24 години</h2>
        <svg width="100%" height="140" viewBox="0 0 700 140" preserveAspectRatio="none">
          {chart_rects}
          <line x1="0" y1="130" x2="700" y2="130" stroke="#334155" stroke-width="1"/>
        </svg>
        <div style="display:flex;gap:16px;margin-top:8px;font-size:0.75rem;color:#64748b">
          <span><span style="display:inline-block;width:10px;height:10px;background:#334155;vertical-align:middle;margin-right:4px"></span>Всього</span>
          <span><span style="display:inline-block;width:10px;height:10px;background:#ef4444;vertical-align:middle;margin-right:4px"></span>Дезінформація</span>
        </div>
      </div>
      <div class="panel">
        <h2>Топ технік дезінформації</h2>
        {tech_html or '<span class="muted">Немає даних</span>'}
      </div>
    </div>"""

    # — messages table —
    rows = ""
    for m in messages:
        score = m.get("ensemble_score", 0)
        sc    = _score_color(score)
        flag  = ('<span class="pill pill-red">YES</span>' if m.get("is_propaganda")
                 else '<span class="pill pill-gray">no</span>')
        techs = ", ".join(m.get("detected_techniques") or []) or "—"
        title_text = (m.get("title") or "")[:90]
        src   = m.get("source_name") or ""
        aid   = m.get("id", "")
        rows += f"""
        <tr class="clickable" onclick="location.href='/article/{aid}'">
          <td style="max-width:420px"><span style="color:#e2e8f0">{title_text}</span></td>
          <td style="white-space:nowrap;color:#94a3b8;font-size:0.82rem">{src}</td>
          <td style="text-align:center">{flag}</td>
          <td style="text-align:center;font-weight:600;color:{sc}">{score:.2f}</td>
          <td>{_priority_pill(m.get("priority","low"))}</td>
          <td style="color:#94a3b8;font-size:0.78rem;max-width:280px">{techs}</td>
        </tr>"""

    table = f"""
    <div class="panel">
      <h2>Останні повідомлення &mdash; натисни на рядок для деталей</h2>
      <table>
        <thead>
          <tr><th>Заголовок</th><th>Джерело</th><th>Дезінформація</th><th>Score</th><th>Пріоритет</th><th>Техніки</th></tr>
        </thead>
        <tbody>{rows}</tbody>
      </table>
    </div>"""

    body = cards + grid + table
    return HTMLResponse(_page("Disinformation Detection System", body))


# ─── Article detail ───────────────────────────────────────────────────────────

@app.get("/article/{article_id}", response_class=HTMLResponse)
async def article_detail(article_id: str):
    msg = get_message_by_id(article_id)
    if not msg:
        raise HTTPException(status_code=404, detail="Стаття не знайдена")

    title         = msg.get("title") or "Без заголовку"
    content       = msg.get("content") or ""
    url           = msg.get("url") or "#"
    src           = msg.get("source_name") or ""
    published     = msg.get("published_at") or ""
    is_prop       = msg.get("is_propaganda", False)
    score         = msg.get("ensemble_score", 0.0)
    confidence    = msg.get("confidence", 0.0)
    language      = msg.get("language", "uk")
    priority      = msg.get("priority", "low")
    explanation   = msg.get("explanation") or ""
    techniques    = msg.get("detected_techniques") or []
    tech_labels   = msg.get("technique_labels") or []
    det_scores    = msg.get("detector_scores") or {}
    markers       = msg.get("found_markers") or []
    ai_score      = float(msg.get("ai_score") or 0.0)
    ai_techniques = msg.get("ai_techniques") or []
    ai_markers    = msg.get("ai_markers") or []
    ai_explanation = msg.get("ai_explanation") or ""

    sc = _score_color(score)

    # — verdict banner —
    if is_prop:
        verdict_cls  = "verdict verdict-prop"
        verdict_icon = "ДЕЗІНФОРМАЦІЯ ВИЯВЛЕНА"
        verdict_col  = "#fca5a5"
    else:
        verdict_cls  = "verdict verdict-ok"
        verdict_icon = "Дезінформацію не виявлено"
        verdict_col  = "#86efac"

    verdict_html = f"""
    <div class="{verdict_cls}" style="margin-bottom:16px">
      <div style="font-size:1.1rem;font-weight:700;color:{verdict_col};margin-bottom:10px">{verdict_icon}</div>
      <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:12px">
        <div>
          <div style="color:#94a3b8;font-size:0.75rem;margin-bottom:3px">ENSEMBLE SCORE</div>
          <div style="font-size:1.6rem;font-weight:700;color:{sc}">{score:.3f}</div>
          <div class="score-bar"><div class="score-fill" style="width:{min(100,score*100):.0f}%;background:{sc}"></div></div>
        </div>
        <div>
          <div style="color:#94a3b8;font-size:0.75rem;margin-bottom:3px">ДОВІРА ДО РІШЕННЯ</div>
          <div style="font-size:1.6rem;font-weight:700;color:#e2e8f0">{confidence:.0%}</div>
          <div class="score-bar"><div class="score-fill" style="width:{min(100,confidence*100):.0f}%;background:#60a5fa"></div></div>
        </div>
        <div>
          <div style="color:#94a3b8;font-size:0.75rem;margin-bottom:3px">ПРІОРИТЕТ / МОВА</div>
          <div style="margin-top:4px">{_priority_pill(priority)}</div>
          <div style="color:#94a3b8;font-size:0.82rem;margin-top:6px">мова: {language}</div>
        </div>
      </div>
    </div>"""

    # — detector cards (завжди 3, фіксований порядок) —
    def _detector_card(label: str, desc: str, ds: float, color: str, extra_html: str = "", active: bool = None) -> str:
        dsc = _score_color(ds)
        is_active = (ds > 0) if active is None else active
        status_html = (
            '<span style="font-size:0.78rem;color:#22c55e">активний</span>'
            if is_active else
            '<span style="font-size:0.78rem;color:#64748b">не спрацював</span>'
        )
        mb = "10px" if extra_html else "0"
        return f"""
        <div class="detector-card">
          <div class="detector-name" style="color:{color}">{label}</div>
          <div style="color:#94a3b8;font-size:0.8rem;margin-bottom:10px">{desc}</div>
          <div style="display:flex;align-items:center;gap:12px;margin-bottom:{mb}">
            <div>
              <div style="color:#64748b;font-size:0.72rem">SCORE</div>
              <div style="font-size:1.4rem;font-weight:700;color:{dsc}">{ds:.3f}</div>
            </div>
            <div style="flex:1">
              <div class="score-bar"><div class="score-fill" style="width:{min(100,ds*100):.0f}%;background:{dsc}"></div></div>
            </div>
            {status_html}
          </div>
          {extra_html}
        </div>"""

    rb_score = float(det_scores.get("rule_based", 0.0))
    ml_score = float(det_scores.get("ml", 0.0))

    # Детектор 1
    rb_extra = ""
    if markers:
        rb_extra = '<div style="margin-top:8px"><div style="color:#64748b;font-size:0.72rem;margin-bottom:4px">МАРКЕРИ</div><div>' + \
                   "".join(f'<span class="marker">{m}</span>' for m in markers) + "</div></div>"

    # Детектор 2 — примітка про знижену вагу при rule_based=0
    ml_extra = ""
    if rb_score == 0.0 and ml_score > 0.0:
        if ml_score > 0.35:
            ml_extra = (
                '<div style="margin-top:8px;padding:8px 10px;background:#1c1800;border:1px solid #854d0e;border-radius:6px">'
                '<div style="color:#fbbf24;font-size:0.78rem;font-weight:600;margin-bottom:4px">Хибнопозитив: вага знижена до 35%</div>'
                '<div style="color:#d97706;font-size:0.77rem;line-height:1.6">'
                'mDeBERTa — zero-shot модель: вона не знає контексту статті. '
                'Слова пов\'язані з Україною, конфліктом або офіційними заявами потрапляють у розподіл ознак '
                'схожий на дезінформацію — навіть у нейтральних новинах. '
                'Rule-based детектор не знайшов жодного маркера, тому ML-оцінка зменшена з '
                f'{ml_score:.2f} до {ml_score * 0.35:.2f} у фінальному score.'
                '</div></div>'
            )
        else:
            ml_extra = (
                '<div style="margin-top:8px;color:#64748b;font-size:0.77rem">'
                'Rule-based маркерів не знайдено — ML-оцінка враховується зі зниженою вагою.'
                '</div>'
            )

    # Детектор 3 — AI
    ai_sc = _score_color(ai_score)
    if ai_score > 0 or ai_explanation:
        ai_tech_pills = "".join(
            f'<span class="pill pill-red" style="margin:2px">{t}</span>' for t in ai_techniques
        ) if ai_techniques else '<span class="muted">—</span>'
        ai_markers_pills = "".join(
            f'<span class="marker">{m}</span>' for m in ai_markers
        ) if ai_markers else '<span class="muted">—</span>'
        ai_expl_line = (
            f'<div style="color:#94a3b8;font-size:0.82rem;line-height:1.6;margin-top:6px">{ai_explanation}</div>'
            if ai_explanation else ""
        )
        ai_extra = f"""
        <div style="margin-bottom:6px">
          <div style="color:#64748b;font-size:0.72rem;margin-bottom:4px">ТЕХНІКИ</div>
          <div>{ai_tech_pills}</div>
        </div>
        <div style="margin-bottom:6px">
          <div style="color:#64748b;font-size:0.72rem;margin-bottom:4px">МАРКЕРИ</div>
          <div>{ai_markers_pills}</div>
        </div>
        {ai_expl_line}"""
    else:
        ai_extra = (
            '<div style="color:#475569;font-size:0.78rem;margin-top:8px">'
            'AI аналіз виконується... <span id="ai-countdown" style="color:#64748b"></span>'
            '</div>'
            '<script>'
            '(function(){'
            '  var reloads=parseInt(sessionStorage.getItem("ai_reloads")||"0");'
            '  if(reloads>=3){document.getElementById("ai-countdown").textContent="(аналіз недоступний)";return;}'
            '  var s=document.getElementById("ai-countdown");'
            '  var t=60;'
            '  var iv=setInterval(function(){'
            '    t--;s.textContent="(оновлення через "+t+"с)";'
            '    if(t<=0){clearInterval(iv);sessionStorage.setItem("ai_reloads",reloads+1);location.reload();}'
            '  },1000);'
            '})();'
            '</script>'
        )

    detectors_html = (
        _detector_card("Детектор 1: Rule-Based",
                       "Лексичні паттерни та маркери дезінформації з бази знань YAML. Аналізує збіги з класичними техніками (Еллюль, IPA-1937, NATO StratCom).",
                       rb_score, "#60a5fa", rb_extra)
        + _detector_card("Детектор 2: ML (mDeBERTa)",
                         "Zero-shot класифікація нейромережею mDeBERTa-v3. Порівнює текст із гіпотезами технік дезінформації без донавчання.",
                         ml_score, "#60a5fa", ml_extra)
        + _detector_card("Детектор 3: AI (Moonshot)",
                         "LLM-аналіз через Moonshot moonshot-v1-128k. При недоступності: Gemini -> OpenRouter. Пояснює техніки природною мовою тексту.",
                         ai_score, "#a78bfa", ai_extra,
                         active=(ai_score > 0 or bool(ai_explanation)))
    )

    # — found markers —
    markers_html = ""
    if markers:
        pills = "".join(f'<span class="marker">{m}</span>' for m in markers)
        markers_html = f"""
        <div class="panel" style="margin-bottom:10px">
          <h2>Знайдені маркери</h2>
          <div>{pills}</div>
        </div>"""

    # — techniques —
    tech_html = ""
    if techniques:
        rows_t = ""
        for i, tech in enumerate(techniques):
            label = tech_labels[i] if i < len(tech_labels) else tech
            rows_t += f"""
            <div class="technique-row">
              <span class="pill pill-red">{tech}</span>
              <span style="color:#cbd5e1">{label}</span>
            </div>"""
        tech_html = f"""
        <div class="panel" style="margin-bottom:10px">
          <h2>Виявлені техніки ({len(techniques)})</h2>
          {rows_t}
        </div>"""

    # — explanation —
    expl_html = ""
    if explanation:
        expl_lines = explanation.replace("\n", "<br>")
        expl_html = f"""
        <div class="panel" style="margin-bottom:10px">
          <h2>Пояснення алгоритму</h2>
          <div style="color:#94a3b8;font-size:0.85rem;line-height:1.7;font-family:monospace">{expl_lines}</div>
        </div>"""

    # — article meta —
    meta_html = f"""
    <div class="panel" style="margin-bottom:10px">
      <h2>Джерело</h2>
      <div style="margin-bottom:8px">
        <div style="color:#94a3b8;font-size:0.75rem">ВИДАННЯ</div>
        <div style="color:#e2e8f0">{src}</div>
      </div>
      <div style="margin-bottom:8px">
        <div style="color:#94a3b8;font-size:0.75rem">ОПУБЛІКОВАНО</div>
        <div style="color:#e2e8f0">{published[:19] if published else '—'}</div>
      </div>
      <div>
        <div style="color:#94a3b8;font-size:0.75rem">ПОСИЛАННЯ</div>
        <a href="{url}" target="_blank" style="color:#60a5fa;word-break:break-all;font-size:0.82rem">{url[:80]}...</a>
      </div>
    </div>"""

    content_html = f"""
    <div class="panel" style="margin-bottom:10px">
      <h2>Текст статті</h2>
      <div style="color:#94a3b8;font-size:0.85rem;line-height:1.7">{content[:600]}{'…' if len(content)>600 else ''}</div>
    </div>"""

    body = f"""
    <a class="back" href="/">&larr; Назад до дашборду</a>
    <h2 style="font-size:1.1rem;font-weight:600;color:#f1f5f9;margin-bottom:16px;line-height:1.5">{title}</h2>
    <div class="detail-grid">
      <div>
        {verdict_html}
        <div class="panel" style="margin-bottom:10px">
          <h2>Результати детекторів</h2>
          {detectors_html}
        </div>
        {tech_html}
        {markers_html}
        {expl_html}
      </div>
      <div>
        {meta_html}
        {content_html}
      </div>
    </div>"""

    return HTMLResponse(_page(f"{title[:50]}... | PDS", body))


# ─── Help page ────────────────────────────────────────────────────────────────

@app.get("/help", response_class=HTMLResponse)
async def help_page():
    body = """
    <a class="back" href="/">&larr; Назад до дашборду</a>
    <h2 style="font-size:1.3rem;font-weight:700;color:#f1f5f9;margin-bottom:20px">Довідка</h2>

    <div class="detail-grid" style="grid-template-columns:1fr 1fr;gap:18px;align-items:start">
      <div>

        <!-- App description -->
        <div class="panel" style="margin-bottom:14px">
          <h2>Про застосунок</h2>
          <div style="color:#94a3b8;font-size:0.88rem;line-height:1.8">
            <p style="margin-bottom:10px"><strong style="color:#e2e8f0">Disinformation Detection System</strong> — система автоматичного виявлення дезінформації у новинних потоках.</p>
            <p style="margin-bottom:10px">Застосунок у реальному часі збирає новини з 4 джерел (Google News, Укрправда, УНІАН, НВ) і автоматично аналізує кожну статтю трьома алгоритмами. Для AI-аналізу завантажується повний текст статті через trafilatura.</p>
            <p style="margin-bottom:4px"><strong style="color:#e2e8f0">Технічний стек:</strong></p>
            <ul style="padding-left:18px;margin-bottom:10px">
              <li>FastAPI + Uvicorn (асинхронний веб-сервер)</li>
              <li>SQLite (локальне сховище, WAL-режим)</li>
              <li>aiohttp + feedparser + trafilatura (збирач RSS + повний текст)</li>
              <li>disinfolib (Rule-Based + ML детектори)</li>
              <li>Moonshot AI / Gemini / OpenRouter (AI детектор, каскадний fallback)</li>
            </ul>
            <p style="margin-bottom:4px"><strong style="color:#e2e8f0">Основні можливості:</strong></p>
            <ul style="padding-left:18px">
              <li>Авто-збір новин кожні 5 хвилин</li>
              <li>Три незалежних детектори на кожну статтю</li>
              <li>Ensemble-score: фінальна оцінка на основі всіх детекторів</li>
              <li>WebSocket-сповіщення про нові матеріали</li>
              <li>Детальна картка аналізу для кожної статті</li>
            </ul>
          </div>
        </div>

        <!-- Detectors -->
        <div class="panel" style="margin-bottom:14px">
          <h2>Три детектори дезінформації</h2>

          <div class="detector-card" style="margin-bottom:8px">
            <div class="detector-name" style="color:#60a5fa">Детектор 1: Rule-Based</div>
            <div style="color:#94a3b8;font-size:0.83rem;line-height:1.6">
              Лексичний пошук по словниках YAML: назви технік, характерні маркери, маніпулятивні фрази та regex-патерни. Ефективний для <strong style="color:#e2e8f0">примітивної та прямолінійної дезінформації</strong> — відкрита дегуманізація, гасла, штампи рівня радянської преси. Не бачить контексту, іронії та сучасної «м'якої» маніпуляції.
              <div style="margin-top:6px;color:#64748b;font-size:0.78rem">Швидкість: миттєво. Вказує конкретні слова та фрази що спрацювали.</div>
            </div>
          </div>

          <div class="detector-card" style="margin-bottom:8px">
            <div class="detector-name" style="color:#60a5fa">Детектор 2: ML (mDeBERTa)</div>
            <div style="color:#94a3b8;font-size:0.83rem;line-height:1.6">
              Zero-shot класифікація мультимовною нейромережею <strong style="color:#e2e8f0">mDeBERTa-v3-base</strong>. Порівнює текст із семантичними гіпотезами кожної техніки — знаходить маркери без прив'язки до конкретних слів зі словника. Використовується <strong style="color:#e2e8f0">як доповнення</strong> до Rule-Based і AI: додає семантичні сигнали там де словники мовчать. Схильний до false positives на воєнній тематиці.
              <div style="margin-top:6px;color:#64748b;font-size:0.78rem">Перший запуск завантажує модель (~280 МБ). Далі — з кешу. Вага знижена коли Rule-Based не підтвердив.</div>
            </div>
          </div>

          <div class="detector-card">
            <div class="detector-name" style="color:#a78bfa">Детектор 3: AI (Moonshot)</div>
            <div style="color:#94a3b8;font-size:0.83rem;line-height:1.6">
              Основний детектор. LLM-аналіз через <strong style="color:#e2e8f0">moonshot-v1-128k</strong> (Moonshot AI) з повним текстом статті (trafilatura). Фіксує сучасні маніпулятивні техніки: фреймінг, пресупозицію, іронію через кавички, псевдонаукові авторитети, штучний консенсус. Відповідає виключно українською. При недоступності: Gemini → OpenRouter.
              <div style="margin-top:6px;color:#64748b;font-size:0.78rem">Потребує KIMI_API_KEY у .env. Аналізує повний текст статті (~5–15 сек на матеріал).</div>
            </div>
          </div>
        </div>

        <!-- Scoring -->
        <div class="panel" style="margin-bottom:14px">
          <h2>Система оцінювання</h2>
          <div style="color:#94a3b8;font-size:0.83rem;line-height:1.7">
            <p style="margin-bottom:8px"><strong style="color:#e2e8f0">Ensemble Score</strong> — фінальна оцінка від 0.0 до 1.0, яка поєднує результати всіх активних детекторів.</p>
            <p style="margin-bottom:6px">Якщо AI-детектор активний, фінальний score = <code style="background:#0f172a;padding:1px 5px;border-radius:3px">max(ML_score, AI_score × 0.9)</code></p>
            <table style="margin-top:10px;font-size:0.82rem">
              <thead>
                <tr>
                  <th style="text-align:left;padding:5px 12px 5px 0">Score</th>
                  <th style="text-align:left;padding:5px 12px 5px 0">Рівень</th>
                  <th style="text-align:left;padding:5px 0">Пріоритет</th>
                </tr>
              </thead>
              <tbody>
                <tr><td style="padding:4px 12px 4px 0"><span style="color:#22c55e">0.00 – 0.19</span></td><td style="padding:4px 12px 4px 0">Норма</td><td>low</td></tr>
                <tr><td style="padding:4px 12px 4px 0"><span style="color:#eab308">0.20 – 0.34</span></td><td style="padding:4px 12px 4px 0">Підозрілий</td><td>medium</td></tr>
                <tr><td style="padding:4px 12px 4px 0"><span style="color:#f97316">0.35 – 0.54</span></td><td style="padding:4px 12px 4px 0">Дезінформація</td><td>high</td></tr>
                <tr><td style="padding:4px 12px 4px 0"><span style="color:#ef4444">0.55 – 1.00</span></td><td style="padding:4px 12px 4px 0">Критична загроза</td><td>critical</td></tr>
              </tbody>
            </table>
          </div>
        </div>

      </div>

      <div>

        <!-- disinfolib -->
        <div class="panel" style="margin-bottom:14px">
          <h2>Бібліотека disinfolib</h2>
          <div style="color:#94a3b8;font-size:0.83rem;line-height:1.7">
            <p style="margin-bottom:10px"><strong style="color:#e2e8f0">disinfolib</strong> — Python-бібліотека для аналізу дезінформації. Надає уніфікований інтерфейс для двох локальних детекторів (rule-based та ML).</p>

            <p style="margin-bottom:6px"><strong style="color:#e2e8f0">Встановлення:</strong></p>
            <pre style="background:#0f172a;border:1px solid #334155;border-radius:6px;padding:10px;font-size:0.8rem;overflow-x:auto;margin-bottom:10px">pip install disinfolib</pre>

            <p style="margin-bottom:6px"><strong style="color:#e2e8f0">Базове використання:</strong></p>
            <pre style="background:#0f172a;border:1px solid #334155;border-radius:6px;padding:10px;font-size:0.8rem;overflow-x:auto;margin-bottom:10px">from disinfolib import TextAnalyzer

analyzer = TextAnalyzer()
result = analyzer.analyze("Ворог атакував мирних жителів")

print(result.score)           # 0.0 – 1.0
print(result.techniques)      # [&lt;PropagandaTechnique.NAME_CALLING: ...&gt;]
print(result.technique_labels) # ["Name Calling"]
print(result.found_markers)   # ["ворог"]
print(result.confidence)      # 0.0 – 1.0
print(result.language)        # "uk"
print(result.priority)        # "low" / "medium" / "high" / "critical"
print(result.explanation)     # текстове пояснення</pre>

            <p style="margin-bottom:6px"><strong style="color:#e2e8f0">Клас TextAnalyzer:</strong></p>
            <div style="margin-bottom:10px">
              <div class="technique-row"><span class="pill pill-gray">analyze(text)</span><span style="color:#cbd5e1;font-size:0.8rem">Основний метод аналізу. Повертає AnalysisResult.</span></div>
              <div class="technique-row"><span class="pill pill-gray">analyze_batch(texts)</span><span style="color:#cbd5e1;font-size:0.8rem">Аналізує список текстів разом.</span></div>
            </div>

            <p style="margin-bottom:6px"><strong style="color:#e2e8f0">Клас AnalysisResult:</strong></p>
            <div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.score</span><span style="color:#cbd5e1;font-size:0.8rem">float — загальна ймовірність дезінформації</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.techniques</span><span style="color:#cbd5e1;font-size:0.8rem">list[PropagandaTechnique] — виявлені техніки</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.technique_labels</span><span style="color:#cbd5e1;font-size:0.8rem">list[str] — людські назви технік</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.found_markers</span><span style="color:#cbd5e1;font-size:0.8rem">list[str] — фрази, що спрацювали</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.detector_scores</span><span style="color:#cbd5e1;font-size:0.8rem">dict — score кожного детектора</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.confidence</span><span style="color:#cbd5e1;font-size:0.8rem">float — достовірність рішення</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.language</span><span style="color:#cbd5e1;font-size:0.8rem">str — виявлена мова тексту</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.priority</span><span style="color:#cbd5e1;font-size:0.8rem">str — рівень загрози</span></div>
              <div class="technique-row"><span class="pill pill-gray" style="min-width:130px">.explanation</span><span style="color:#cbd5e1;font-size:0.8rem">str — текстове пояснення алгоритму</span></div>
            </div>
          </div>
        </div>

        <!-- API Keys -->
        <div class="panel" style="margin-bottom:14px">
          <h2>Отримання ключів AI</h2>
          <div style="color:#94a3b8;font-size:0.83rem;line-height:1.7">

            <div style="margin-bottom:14px">
              <div style="color:#e2e8f0;font-weight:600;margin-bottom:6px">Kimi K2.6 — основний детектор (платний)</div>
              <ol style="padding-left:18px;margin-bottom:8px">
                <li>Зайдіть на <a href="https://platform.kimi.ai" target="_blank" style="color:#60a5fa">platform.kimi.ai</a></li>
                <li>Зареєструйтесь або увійдіть</li>
                <li>Розділ <strong style="color:#e2e8f0">API Keys</strong> → <strong style="color:#e2e8f0">Create API Key</strong></li>
                <li>Поповніть баланс: <strong style="color:#e2e8f0">Billing</strong> → мінімум $1</li>
                <li>Вставте ключ у <code style="background:#0f172a;padding:1px 5px;border-radius:3px">.env</code> як <code style="background:#0f172a;padding:1px 5px;border-radius:3px">KIMI_API_KEY</code></li>
              </ol>
              <div style="color:#64748b;font-size:0.78rem">Вартість: ~$0.55/M вхідних токенів, ~$2.65/M вихідних. Один аналіз статті &lt; $0.001.</div>
            </div>

            <div style="margin-bottom:14px">
              <div style="color:#e2e8f0;font-weight:600;margin-bottom:6px">Google Gemini — резерв 1 (безкоштовно)</div>
              <ol style="padding-left:18px;margin-bottom:8px">
                <li>Зайдіть на <a href="https://aistudio.google.com" target="_blank" style="color:#60a5fa">aistudio.google.com</a></li>
                <li>Натисніть <strong style="color:#e2e8f0">Get API key</strong> → <strong style="color:#e2e8f0">Create API key</strong></li>
                <li>Вставте ключ як <code style="background:#0f172a;padding:1px 5px;border-radius:3px">GEMINI_API_KEY</code></li>
              </ol>
              <div style="color:#64748b;font-size:0.78rem">Безкоштовний тир: 20 запитів/добу. Автоматично активується коли Kimi недоступний.</div>
            </div>

            <div>
              <div style="color:#e2e8f0;font-weight:600;margin-bottom:6px">OpenRouter — резерв 2 (безкоштовні моделі)</div>
              <ol style="padding-left:18px;margin-bottom:8px">
                <li>Зайдіть на <a href="https://openrouter.ai" target="_blank" style="color:#60a5fa">openrouter.ai</a></li>
                <li>Розділ <strong style="color:#e2e8f0">Keys</strong> → <strong style="color:#e2e8f0">Create Key</strong></li>
                <li>Вставте ключ як <code style="background:#0f172a;padding:1px 5px;border-radius:3px">OPENROUTER_API_KEY</code></li>
              </ol>
              <div style="color:#64748b;font-size:0.78rem">Черга безкоштовних моделей: Kimi K2.6 free → DeepSeek V4 Flash → Gemma 4 31B → Qwen3 80B.</div>
            </div>

          </div>
        </div>

        <!-- Techniques -->
        <div class="panel" style="margin-bottom:14px">
          <h2>17 технік дезінформації</h2>
          <div style="color:#94a3b8;font-size:0.82rem">
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">name_calling</span><span>Образливі ярлики без аргументів</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">appeal_to_fear</span><span>Нагнітання страху, катастрофізм</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">loaded_language</span><span>Емоційно заряджені слова</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">whataboutism</span><span>Відволікання через "а у вас..."</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">dehumanization</span><span>Знелюднення груп чи народів</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">bandwagon</span><span>"Всі так думають / тільки дурні ні"</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">black_white</span><span>Помилкова дилема, лише 2 варіанти</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">glittering_generalities</span><span>Розпливчасті ідеалістичні гасла</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">absolute_judgment</span><span>Узагальнення на цілі нації/групи</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">appeal_to_authority</span><span>Посилання на анонімних "експертів"</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">exaggeration</span><span>Навмисне перебільшення, катастрофізм</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">false_causality</span><span>Підроблені причинно-наслідкові зв'язки</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">manipulative_pattern</span><span>Псевдологіка, теорії змови</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">cult_of_personality</span><span>Звеличення лідера як рятівника</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">defeat_euphemisms</span><span>Поразки подаються як "тактичний відступ"</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">silencing_dissent</span><span>Критиків оголошують зрадниками</span></div>
            <div class="technique-row"><span class="pill pill-red" style="min-width:160px;text-align:center">emotional_punctuation</span><span>Зайві !!!, CAPS для тиску</span></div>
          </div>
        </div>

      </div>
    </div>"""

    return HTMLResponse(_page("Довідка | Disinformation Detection System", body))


# ─── REST API ─────────────────────────────────────────────────────────────────

@app.get("/api/messages/recent", response_model=List[MessageResponse])
async def get_recent_messages(limit: int = 100, propaganda_only: bool = False):
    try:
        items = get_messages(limit=limit, propaganda_only=propaganda_only)
        return [MessageResponse(**{k: m.get(k) for k in MessageResponse.model_fields}) for m in items]
    except Exception as e:
        logger.error(f"Помилка отримання повідомлень: {e}")
        raise HTTPException(status_code=500, detail="Помилка отримання даних")


@app.get("/api/stats", response_model=StatsResponse)
async def get_statistics():
    try:
        return StatsResponse(**get_statistics_24h())
    except Exception as e:
        logger.error(f"Помилка отримання статистики: {e}")
        raise HTTPException(status_code=500, detail="Помилка отримання статистики")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


@app.get("/favicon.svg")
async def favicon():
    from fastapi.responses import Response
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
  <rect width="32" height="32" rx="7" fill="#0f172a"/>
  <path d="M8 16 Q16 4 24 16" fill="none" stroke="#1e3a5f" stroke-width="1.2" stroke-linecap="round"/>
  <path d="M8 16 Q16 28 24 16" fill="none" stroke="#1e3a5f" stroke-width="1.2" stroke-linecap="round"/>
  <path d="M4 16 Q16 5 28 16" fill="none" stroke="#60a5fa" stroke-width="1.8" stroke-linecap="round"/>
  <path d="M4 16 Q16 27 28 16" fill="none" stroke="#60a5fa" stroke-width="1.8" stroke-linecap="round"/>
  <circle cx="16" cy="16" r="5.5" fill="none" stroke="#3b82f6" stroke-width="1.4"/>
  <circle cx="16" cy="16" r="3" fill="#ef4444"/>
  <circle cx="17.5" cy="14.5" r="1" fill="#fca5a5" opacity="0.7"/>
</svg>"""
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat()}
