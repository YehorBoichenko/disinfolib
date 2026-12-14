"""
SQLite Database Module для системи виявлення пропаганди
Замінює JSON-файлове сховище на повноцінну БД
"""

import sqlite3
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional, Any
from contextlib import contextmanager
import threading

# Шлях до бази даних
DB_PATH = Path("data/propaganda.db")
DB_PATH.parent.mkdir(exist_ok=True)

# Thread-local storage для з'єднань
_local = threading.local()


def get_connection() -> sqlite3.Connection:
    """Отримує з'єднання з БД для поточного потоку"""
    if not hasattr(_local, 'connection') or _local.connection is None:
        _local.connection = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        _local.connection.row_factory = sqlite3.Row
        _local.connection.execute("PRAGMA journal_mode=WAL")
        _local.connection.execute("PRAGMA synchronous=NORMAL")
    return _local.connection


@contextmanager
def get_db():
    """Context manager для роботи з БД"""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e


def init_database():
    """Ініціалізація структури бази даних"""
    with get_db() as conn:
        cursor = conn.cursor()

        # Таблиця повідомлень
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                source_name TEXT NOT NULL,
                title TEXT,
                content TEXT,
                url TEXT,
                published_at TIMESTAMP,
                collected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_propaganda BOOLEAN DEFAULT FALSE,
                ensemble_score REAL DEFAULT 0.0,
                detected_techniques TEXT,  -- JSON array
                priority TEXT DEFAULT 'medium',
                explanation TEXT,
                views_count INTEGER DEFAULT 0,
                forwards_count INTEGER DEFAULT 0
            )
        """)

        # Таблиця ключових слів
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS keywords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word TEXT NOT NULL,
                frequency INTEGER DEFAULT 1,
                is_propaganda_related BOOLEAN DEFAULT FALSE,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(word)
            )
        """)

        # Таблиця статистики по годинах
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS hourly_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hour_start TIMESTAMP NOT NULL,
                total_messages INTEGER DEFAULT 0,
                propaganda_count INTEGER DEFAULT 0,
                avg_score REAL DEFAULT 0.0,
                techniques_json TEXT,  -- JSON об'єкт з лічильниками технік
                UNIQUE(hour_start)
            )
        """)

        # Таблиця статистики по дням
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS daily_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date DATE NOT NULL,
                total_messages INTEGER DEFAULT 0,
                propaganda_count INTEGER DEFAULT 0,
                avg_score REAL DEFAULT 0.0,
                top_sources TEXT,  -- JSON
                top_techniques TEXT,  -- JSON
                UNIQUE(date)
            )
        """)

        # Індекси для швидкого пошуку
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_published_at ON messages(published_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_source_name ON messages(source_name)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_is_propaganda ON messages(is_propaganda)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_collected_at ON messages(collected_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_keywords_frequency ON keywords(frequency DESC)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_hourly_stats_hour ON hourly_stats(hour_start)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_daily_stats_date ON daily_stats(date)")

        # Додаємо нові колонки до існуючих таблиць (міграція)
        new_cols = [
            ("detector_scores",  "TEXT"),
            ("found_markers",    "TEXT"),
            ("confidence",       "REAL DEFAULT 0.0"),
            ("language",         "TEXT DEFAULT 'uk'"),
            ("technique_labels", "TEXT"),
            ("ai_score",         "REAL DEFAULT 0.0"),
            ("ai_techniques",    "TEXT"),
            ("ai_markers",       "TEXT"),
            ("ai_explanation",   "TEXT"),
        ]
        for col, col_type in new_cols:
            try:
                cursor.execute(f"ALTER TABLE messages ADD COLUMN {col} {col_type}")
            except Exception:
                pass  # column already exists


def save_message(message: Dict[str, Any]) -> bool:
    """Зберігає повідомлення в БД"""
    with get_db() as conn:
        cursor = conn.cursor()

        def _j(v):
            return json.dumps(v, ensure_ascii=False) if v is not None else None

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO messages
                (id, source_type, source_name, title, content, url, published_at,
                 is_propaganda, ensemble_score, detected_techniques, priority, explanation,
                 views_count, forwards_count,
                 detector_scores, found_markers, confidence, language, technique_labels,
                 ai_score, ai_techniques, ai_markers, ai_explanation)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                message['id'],
                message.get('source_type', ''),
                message.get('source_name', ''),
                message.get('title', ''),
                message.get('content', ''),
                message.get('url', ''),
                message.get('published_at'),
                message.get('is_propaganda', False),
                message.get('ensemble_score', 0.0),
                _j(message.get('detected_techniques', [])),
                message.get('priority', 'medium'),
                message.get('explanation', ''),
                message.get('views_count', 0),
                message.get('forwards_count', 0),
                _j(message.get('detector_scores', {})),
                _j(message.get('found_markers', [])),
                message.get('confidence', 0.0),
                message.get('language', 'uk'),
                _j(message.get('technique_labels', [])),
                message.get('ai_score', 0.0),
                _j(message.get('ai_techniques', [])),
                _j(message.get('ai_markers', [])),
                message.get('ai_explanation', ''),
            ))
            return True
        except sqlite3.IntegrityError:
            return False  # Вже існує


def get_messages(
    limit: int = 50,
    offset: int = 0,
    propaganda_only: bool = False,
    source_name: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None
) -> List[Dict[str, Any]]:
    """Отримує повідомлення з фільтрацією"""
    with get_db() as conn:
        cursor = conn.cursor()

        query = "SELECT * FROM messages WHERE 1=1"
        params = []

        if propaganda_only:
            query += " AND is_propaganda = 1"

        if source_name:
            query += " AND source_name = ?"
            params.append(source_name)

        if date_from:
            query += " AND published_at >= ?"
            params.append(date_from.isoformat())

        if date_to:
            query += " AND published_at <= ?"
            params.append(date_to.isoformat())

        query += " ORDER BY published_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = cursor.fetchall()

        messages = []
        for row in rows:
            msg = dict(row)
            _parse_json_fields(msg)
            messages.append(msg)

        return messages


def _parse_json_fields(msg: Dict[str, Any]) -> None:
    """Десеріалізує JSON-поля повідомлення in-place"""
    is_prop = msg.get('is_propaganda')
    if isinstance(is_prop, bytes):
        msg['is_propaganda'] = bool(is_prop != b'\x00')
    elif is_prop is None:
        msg['is_propaganda'] = False
    else:
        msg['is_propaganda'] = bool(is_prop)

    for field, default in [
        ('detected_techniques', []),
        ('found_markers',       []),
        ('technique_labels',    []),
        ('detector_scores',     {}),
        ('ai_techniques',       []),
        ('ai_markers',          []),
    ]:
        raw = msg.get(field)
        if raw:
            try:
                msg[field] = json.loads(raw)
            except Exception:
                msg[field] = default
        else:
            msg[field] = default


def get_message_by_id(message_id: str) -> Optional[Dict[str, Any]]:
    """Повертає одне повідомлення за ID"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM messages WHERE id = ?", (message_id,))
        row = cursor.fetchone()
        if not row:
            return None
        msg = dict(row)
        _parse_json_fields(msg)
        return msg


def _score_to_priority(score: float) -> str:
    if score >= 0.55: return "critical"
    if score >= 0.35: return "high"
    if score >= 0.20: return "medium"
    return "low"


def update_message_ai(msg_id: str, ai_data: dict) -> bool:
    """Оновлює AI-поля статті і перераховує ensemble_score / is_propaganda / priority."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT detector_scores, ensemble_score, detected_techniques FROM messages WHERE id=?",
            (msg_id,)
        ).fetchone()
        if not row:
            return False

        det = json.loads(row["detector_scores"] or "{}")
        rule_score = float(det.get("rule_based", 0.0))
        ml_score   = float(det.get("ml", 0.0))
        ai_score   = float(ai_data.get("ai_score", 0.0))

        # Ensemble: base — попередній score (rule+ML, вже з mitigation)
        # AI підіймає якщо вищий, але не опускає нижче base
        base = float(row["ensemble_score"])
        final_score = round(max(base, ai_score * 0.9) if ai_score > 0 else base, 4)

        # is_propaganda: AI>=0.5 або 2+ детектори спрацювали
        rb_fires = rule_score > 0.0
        ml_fires = ml_score > 0.35
        ai_fires = ai_score >= 0.35
        is_propaganda = (ai_score >= 0.5) or (sum([rb_fires, ml_fires, ai_fires]) >= 2)

        # Мерж технік: rule_based/ML + AI (без дублів)
        existing = json.loads(row["detected_techniques"] or "[]")
        ai_techs = ai_data.get("ai_techniques", [])
        merged = existing + [t for t in ai_techs if t not in existing]

        priority = _score_to_priority(final_score)

        conn.execute(
            """UPDATE messages SET
                ai_score=?, ai_techniques=?, ai_markers=?, ai_explanation=?,
                ensemble_score=?, is_propaganda=?, priority=?, detected_techniques=?
               WHERE id=?""",
            (
                ai_score,
                json.dumps(ai_techs, ensure_ascii=False),
                json.dumps(ai_data.get("ai_markers", []), ensure_ascii=False),
                ai_data.get("ai_explanation", ""),
                final_score,
                is_propaganda,
                priority,
                json.dumps(merged, ensure_ascii=False),
                msg_id,
            ),
        )
        return True


def message_exists(message_id: str) -> bool:
    """Перевіряє чи існує повідомлення"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM messages WHERE id = ?", (message_id,))
        return cursor.fetchone() is not None


def message_title_exists(title: str) -> bool:
    """Перевіряє чи існує повідомлення з таким title"""
    if not title or len(title) < 10:
        return False
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM messages WHERE title = ?", (title,))
        return cursor.fetchone() is not None


def _since(hours: int = 24) -> str:
    return (datetime.utcnow() - timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')


def get_statistics_24h() -> Dict[str, Any]:
    """Отримує статистику за останні 24 години"""
    with get_db() as conn:
        cursor = conn.cursor()

        since = _since(24)

        # Загальна кількість
        cursor.execute("""
            SELECT COUNT(*) as total,
                   SUM(CASE WHEN is_propaganda = 1 THEN 1 ELSE 0 END) as propaganda
            FROM messages
            WHERE collected_at >= ?
        """, (since,))

        row = cursor.fetchone()
        total = row['total'] or 0
        propaganda = row['propaganda'] or 0

        cursor.execute("""
            SELECT COUNT(DISTINCT source_name) as sources
            FROM messages
            WHERE collected_at >= ?
        """, (since,))

        sources = cursor.fetchone()['sources'] or 0

        threat_level = round((propaganda / total * 100) if total > 0 else 0, 2)

        return {
            'total_messages_24h': total,
            'propaganda_count_24h': propaganda,
            'threat_level_percent': threat_level,
            'active_sources': sources
        }


def get_hourly_stats(hours: int = 24) -> List[Dict[str, Any]]:
    """Статистика по годинах за останні N годин"""
    with get_db() as conn:
        cursor = conn.cursor()

        since = _since(hours)

        cursor.execute("""
            SELECT
                strftime('%Y-%m-%d %H:00:00', published_at) as hour,
                COUNT(*) as total,
                SUM(CASE WHEN is_propaganda = 1 THEN 1 ELSE 0 END) as propaganda,
                AVG(CASE WHEN is_propaganda = 1 THEN ensemble_score ELSE NULL END) as avg_score
            FROM messages
            WHERE published_at >= ?
            GROUP BY strftime('%Y-%m-%d %H', published_at)
            ORDER BY hour ASC
        """, (since,))

        return [dict(row) for row in cursor.fetchall()]


def get_daily_stats(days: int = 7) -> List[Dict[str, Any]]:
    """Статистика по днях за останні N днів"""
    with get_db() as conn:
        cursor = conn.cursor()

        since = _since(days * 24)

        cursor.execute("""
            SELECT
                DATE(published_at) as date,
                COUNT(*) as total,
                SUM(CASE WHEN is_propaganda = 1 THEN 1 ELSE 0 END) as propaganda,
                AVG(CASE WHEN is_propaganda = 1 THEN ensemble_score ELSE NULL END) as avg_score
            FROM messages
            WHERE published_at >= ?
            GROUP BY DATE(published_at)
            ORDER BY date ASC
        """, (since,))

        return [dict(row) for row in cursor.fetchall()]


def get_techniques_distribution() -> List[Dict[str, Any]]:
    """Розподіл технік пропаганди"""
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT detected_techniques
            FROM messages
            WHERE is_propaganda = 1 AND detected_techniques IS NOT NULL
        """)

        technique_counts = {}
        for row in cursor.fetchall():
            try:
                techniques = json.loads(row['detected_techniques'])
                for tech in techniques:
                    technique_counts[tech] = technique_counts.get(tech, 0) + 1
            except:
                pass

        result = [{'name': k, 'count': v} for k, v in technique_counts.items()]
        result.sort(key=lambda x: x['count'], reverse=True)

        return result


def get_sources_stats() -> List[Dict[str, Any]]:
    """Статистика по джерелах"""
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                source_name,
                source_type,
                COUNT(*) as total,
                SUM(CASE WHEN is_propaganda = 1 THEN 1 ELSE 0 END) as propaganda,
                AVG(CASE WHEN is_propaganda = 1 THEN ensemble_score ELSE NULL END) as avg_score
            FROM messages
            GROUP BY source_name, source_type
            ORDER BY propaganda DESC
            LIMIT 20
        """)

        return [dict(row) for row in cursor.fetchall()]


def get_heatmap_data() -> List[Dict[str, Any]]:
    """Дані для теплової карти (день тижня × година)"""
    with get_db() as conn:
        cursor = conn.cursor()

        # SQLite: %w = день тижня (0=неділя), %H = година
        cursor.execute("""
            SELECT
                CAST(strftime('%w', published_at) AS INTEGER) as day_of_week,
                CAST(strftime('%H', published_at) AS INTEGER) as hour,
                COUNT(*) as total,
                SUM(CASE WHEN is_propaganda = 1 THEN 1 ELSE 0 END) as propaganda
            FROM messages
            WHERE published_at >= datetime('now', '-30 days')
            GROUP BY day_of_week, hour
        """)

        return [dict(row) for row in cursor.fetchall()]


# === KEYWORDS ===

def update_keywords(words: List[str], is_propaganda: bool = False):
    """Оновлює лічильники ключових слів"""
    with get_db() as conn:
        cursor = conn.cursor()

        for word in words:
            if len(word) < 3:  # Ігноруємо короткі слова
                continue

            cursor.execute("""
                INSERT INTO keywords (word, frequency, is_propaganda_related, last_seen)
                VALUES (?, 1, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(word) DO UPDATE SET
                    frequency = frequency + 1,
                    is_propaganda_related = is_propaganda_related OR excluded.is_propaganda_related,
                    last_seen = CURRENT_TIMESTAMP
            """, (word.lower(), is_propaganda))


def get_top_keywords(
    limit: int = 50,
    propaganda_only: bool = False,
    days: int = 7
) -> List[Dict[str, Any]]:
    """Топ ключових слів"""
    with get_db() as conn:
        cursor = conn.cursor()

        since = _since(days * 24)

        query = """
            SELECT word, frequency, is_propaganda_related
            FROM keywords
            WHERE last_seen >= ?
        """
        params = [since]

        if propaganda_only:
            query += " AND is_propaganda_related = 1"

        query += " ORDER BY frequency DESC LIMIT ?"
        params.append(limit)

        cursor.execute(query, params)

        return [dict(row) for row in cursor.fetchall()]


def get_keyword_cloud_data(limit: int = 100) -> List[Dict[str, Any]]:
    """Дані для облака слів"""
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT word, frequency, is_propaganda_related
            FROM keywords
            WHERE last_seen >= datetime('now', '-7 days')
              AND frequency >= 2
            ORDER BY frequency DESC
            LIMIT ?
        """, (limit,))

        results = []
        max_freq = 1

        rows = cursor.fetchall()
        if rows:
            max_freq = max(row['frequency'] for row in rows)

        for row in rows:
            results.append({
                'text': row['word'],
                'value': row['frequency'],
                'size': 10 + (row['frequency'] / max_freq) * 50,  # Розмір 10-60
                'is_propaganda': row['is_propaganda_related']
            })

        return results


# === MIGRATION ===

def migrate_from_json(json_path: str = "data/messages.json"):
    """Міграція даних з JSON файлу в SQLite"""
    json_file = Path(json_path)
    if not json_file.exists():
        return

    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            messages = json.load(f)

        if not messages:
            return

        count = 0
        for msg in messages:
            if save_message(msg):
                count += 1

        backup_path = json_file.with_suffix('.json.backup')
        json_file.rename(backup_path)

    except Exception:
        pass


# Ініціалізація при імпорті
init_database()
