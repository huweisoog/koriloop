"""SQLite persistence layer and CRUD helpers for KoriLoop."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from backend.config import AppConfig, get_config

if TYPE_CHECKING:
    from backend.schemas import GeneratedLessonPayload

_ALLOWED_SESSION_FIELDS = {
    "level",
    "step_retest_done",
    "step_shadow_done",
    "step_roleplay_done",
    "step_closure_done",
    "closed_errors_count",
    "avg_success_score",
    "duration_sec",
    "mode",
}

_ALLOWED_ERROR_SRS_FIELDS = {
    "status",
    "ease_factor",
    "interval_days",
    "repetitions",
    "consecutive_passes",
    "last_rating",
    "next_review_at",
    "last_reviewed_at",
    "closed_at",
    "user_audio_path",
}

_ALLOWED_SETTINGS_KEYS = {
    "deepseek_api_key",
    "deepseek_base_url",
    "deepseek_model",
    "tts_voice",
    "tts_rate",
    "asr_engine",
    "whisper_model",
    "hf_endpoint",
    "daily_goal_minutes",
    "current_stage",
    "current_lesson_id",
    "current_level",
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _column_for_category(category: str) -> str:
    if category == "phonetics":
        return "phonetics"
    if category == "naturalness":
        return "naturalness"
    return "grammar_particle_honorific"


def _normalize_recording_url(path: str | None) -> str | None:
    if path is None:
        return None
    raw = str(path).strip().replace("\\", "/")
    if not raw:
        return None
    if raw.startswith(("/api/audio/recordings/", "http://", "https://")):
        return raw
    cleaned = raw.lstrip("./").lstrip("/")
    if cleaned.startswith("data/recordings/"):
        cleaned = cleaned[len("data/recordings/") :]
    elif cleaned.startswith("recordings/"):
        cleaned = cleaned[len("recordings/") :]
    if not cleaned:
        return None
    return f"/api/audio/recordings/{cleaned}"


def get_connection(db_path: Path | str) -> sqlite3.Connection:
    """Open a configured SQLite connection with foreign keys and WAL enabled."""
    db_str = str(db_path)
    if db_str != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_str, timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    if db_str != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: Path | str, seed: bool = True, config: AppConfig | None = None) -> None:
    """Create database tables, default settings, and optionally seed built-in lessons."""
    cfg = config or get_config()
    now_iso = utc_now_iso()
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS lessons (
                id TEXT PRIMARY KEY,
                stage INTEGER NOT NULL CHECK(stage IN (0, 1, 2)),
                order_idx INTEGER NOT NULL,
                title_zh TEXT NOT NULL,
                title_ko TEXT NOT NULL,
                topic_tag TEXT NOT NULL,
                level INTEGER NOT NULL DEFAULT 1 CHECK(level IN (1, 2, 3)),
                phonetic_focus TEXT NOT NULL DEFAULT '',
                chunks_json TEXT NOT NULL,
                dialogue_json TEXT NOT NULL,
                roleplay_prompt_json TEXT NOT NULL,
                is_builtin INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                lesson_id TEXT NOT NULL,
                level INTEGER NOT NULL DEFAULT 1,
                step_retest_done INTEGER NOT NULL DEFAULT 0,
                step_shadow_done INTEGER NOT NULL DEFAULT 0,
                step_roleplay_done INTEGER NOT NULL DEFAULT 0,
                step_closure_done INTEGER NOT NULL DEFAULT 0,
                closed_errors_count INTEGER NOT NULL DEFAULT 0,
                avg_success_score REAL,
                duration_sec INTEGER NOT NULL DEFAULT 0,
                mode TEXT NOT NULL DEFAULT 'normal',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(date, lesson_id),
                FOREIGN KEY (lesson_id) REFERENCES lessons(id)
            );

            CREATE TABLE IF NOT EXISTS roleplay_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                turn_index INTEGER NOT NULL DEFAULT 0,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
                text_ko TEXT NOT NULL,
                pronunciation_ko TEXT NOT NULL DEFAULT '',
                text_zh TEXT NOT NULL DEFAULT '',
                audio_path TEXT,
                feedback_json TEXT,
                success_score REAL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES daily_sessions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS error_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lesson_id TEXT NOT NULL,
                session_id INTEGER,
                category TEXT NOT NULL CHECK(category IN ('phonetics', 'particle', 'ending_honorific', 'grammar', 'naturalness')),
                grammar_tag TEXT NOT NULL,
                user_said TEXT NOT NULL,
                root_cause TEXT NOT NULL,
                minimal_fix_ko TEXT NOT NULL,
                natural_ko TEXT NOT NULL DEFAULT '',
                retest_prompt_zh TEXT NOT NULL,
                user_audio_path TEXT,
                status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'retested_today', 'scheduled', 'mastered')),
                ease_factor REAL NOT NULL DEFAULT 2.5,
                interval_days INTEGER NOT NULL DEFAULT 0,
                repetitions INTEGER NOT NULL DEFAULT 0,
                consecutive_passes INTEGER NOT NULL DEFAULT 0,
                last_rating TEXT,
                next_review_at TEXT,
                created_at TEXT NOT NULL,
                last_reviewed_at TEXT,
                closed_at TEXT,
                FOREIGN KEY (lesson_id) REFERENCES lessons(id),
                FOREIGN KEY (session_id) REFERENCES daily_sessions(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_error_items_status ON error_items(status);
            CREATE INDEX IF NOT EXISTS idx_error_items_created_at ON error_items(created_at);
            CREATE INDEX IF NOT EXISTS idx_roleplay_turns_session ON roleplay_turns(session_id, turn_index);
            """
        )

        default_settings = {
            "deepseek_api_key": "",
            "deepseek_base_url": cfg.deepseek_base_url,
            "deepseek_model": cfg.deepseek_model,
            "tts_voice": cfg.tts_voice,
            "tts_rate": cfg.tts_rate,
            "asr_engine": cfg.asr_engine,
            "whisper_model": cfg.whisper_model,
            "hf_endpoint": cfg.hf_endpoint,
            "daily_goal_minutes": "60",
            "current_stage": "0",
            "current_lesson_id": "s0_01",
            "current_level": "1",
        }
        conn.executemany(
            "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
            [(k, str(v), now_iso) for k, v in default_settings.items()],
        )
        conn.commit()

        if seed:
            from backend.curriculum.loader import seed_lessons_into_db

            seed_lessons_into_db(conn)
            conn.commit()
    finally:
        conn.close()


def _row_to_lesson(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "stage": int(row["stage"]),
        "order_idx": int(row["order_idx"]),
        "title_zh": row["title_zh"],
        "title_ko": row["title_ko"],
        "topic_tag": row["topic_tag"],
        "level": int(row["level"]),
        "phonetic_focus": row["phonetic_focus"],
        "chunks": json.loads(row["chunks_json"]),
        "dialogue": json.loads(row["dialogue_json"]),
        "roleplay_prompt": json.loads(row["roleplay_prompt_json"]),
        "is_builtin": bool(row["is_builtin"]),
        "created_at": row["created_at"],
    }


def _row_to_session(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "date": row["date"],
        "lesson_id": row["lesson_id"],
        "level": int(row["level"]),
        "step_retest_done": bool(row["step_retest_done"]),
        "step_shadow_done": bool(row["step_shadow_done"]),
        "step_roleplay_done": bool(row["step_roleplay_done"]),
        "step_closure_done": bool(row["step_closure_done"]),
        "closed_errors_count": int(row["closed_errors_count"]),
        "avg_success_score": float(row["avg_success_score"]) if row["avg_success_score"] is not None else None,
        "duration_sec": int(row["duration_sec"]),
        "mode": row["mode"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_turn(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "session_id": int(row["session_id"]),
        "turn_index": int(row["turn_index"]),
        "role": row["role"],
        "text_ko": row["text_ko"],
        "pronunciation_ko": row["pronunciation_ko"],
        "text_zh": row["text_zh"],
        "audio_path": row["audio_path"],
        "feedback_json": row["feedback_json"],
        "success_score": float(row["success_score"]) if row["success_score"] is not None else None,
        "created_at": row["created_at"],
    }


def _row_to_error_item(row: sqlite3.Row) -> dict[str, Any]:
    category = row["category"]
    return {
        "id": int(row["id"]),
        "lesson_id": row["lesson_id"],
        "session_id": int(row["session_id"]) if row["session_id"] is not None else None,
        "category": category,
        "column": _column_for_category(category),
        "grammar_tag": row["grammar_tag"],
        "user_said": row["user_said"],
        "root_cause": row["root_cause"],
        "minimal_fix_ko": row["minimal_fix_ko"],
        "natural_ko": row["natural_ko"],
        "retest_prompt_zh": row["retest_prompt_zh"],
        "user_audio_path": _normalize_recording_url(row["user_audio_path"]),
        "status": row["status"],
        "ease_factor": float(row["ease_factor"]),
        "interval_days": int(row["interval_days"]),
        "repetitions": int(row["repetitions"]),
        "consecutive_passes": int(row["consecutive_passes"]),
        "last_rating": row["last_rating"],
        "next_review_at": row["next_review_at"],
        "created_at": row["created_at"],
        "last_reviewed_at": row["last_reviewed_at"],
        "closed_at": row["closed_at"],
    }


def list_lessons(conn: sqlite3.Connection, stage: int | None = None) -> list[dict[str, Any]]:
    if stage is None:
        rows = conn.execute(
            "SELECT * FROM lessons ORDER BY stage ASC, order_idx ASC, id ASC"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM lessons WHERE stage = ? ORDER BY order_idx ASC, id ASC",
            (int(stage),),
        ).fetchall()
    return [_row_to_lesson(r) for r in rows]


def get_lesson(conn: sqlite3.Connection, lesson_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    return _row_to_lesson(row) if row is not None else None


def insert_lesson(
    conn: sqlite3.Connection,
    payload: GeneratedLessonPayload | dict[str, Any],
    stage: int,
    is_builtin: bool = False,
    id_prefix: str | None = None,
) -> dict[str, Any]:
    data = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
    prefix = id_prefix or f"gen_s{stage}"
    lesson_id = f"{prefix}_{uuid4().hex[:8]}"

    order_row = conn.execute(
        "SELECT COALESCE(MAX(order_idx), 0) + 1 AS next_idx FROM lessons WHERE stage = ?",
        (int(stage),),
    ).fetchone()
    order_idx = int(order_row["next_idx"]) if order_row is not None else 1
    created_at = utc_now_iso()

    conn.execute(
        """
        INSERT INTO lessons (
            id, stage, order_idx, title_zh, title_ko, topic_tag, level,
            phonetic_focus, chunks_json, dialogue_json, roleplay_prompt_json,
            is_builtin, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lesson_id,
            int(stage),
            order_idx,
            data["title_zh"],
            data["title_ko"],
            data["topic_tag"],
            int(data.get("level", 1)),
            data.get("phonetic_focus", ""),
            json.dumps(data["chunks"], ensure_ascii=False),
            json.dumps(data["dialogue"], ensure_ascii=False),
            json.dumps(data["roleplay_prompt"], ensure_ascii=False),
            1 if is_builtin else 0,
            created_at,
        ),
    )
    conn.commit()
    created = get_lesson(conn, lesson_id)
    assert created is not None
    return created


def get_session(conn: sqlite3.Connection, session_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM daily_sessions WHERE id = ?", (int(session_id),)).fetchone()
    return _row_to_session(row) if row is not None else None


def get_or_create_daily_session(
    conn: sqlite3.Connection,
    date_str: str,
    lesson_id: str,
    level: int = 1,
    mode: str = "normal",
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM daily_sessions WHERE date = ? AND lesson_id = ?",
        (date_str, lesson_id),
    ).fetchone()
    if row is not None:
        return _row_to_session(row)

    now_iso = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO daily_sessions (
            date, lesson_id, level, mode, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (date_str, lesson_id, int(level), mode, now_iso, now_iso),
    )
    conn.commit()
    created = get_session(conn, int(cur.lastrowid))
    assert created is not None
    return created


def get_latest_session_for_date(conn: sqlite3.Connection, date_str: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM daily_sessions WHERE date = ? ORDER BY updated_at DESC, id DESC LIMIT 1",
        (date_str,),
    ).fetchone()
    return _row_to_session(row) if row is not None else None


def list_daily_sessions(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM daily_sessions ORDER BY date DESC, id DESC").fetchall()
    return [_row_to_session(r) for r in rows]


def update_session_fields(
    conn: sqlite3.Connection,
    session_id: int,
    updates: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any] | None:
    merged: dict[str, Any] = {}
    if updates:
        merged.update(updates)
    merged.update(kwargs)

    clean: dict[str, Any] = {}
    for key, value in merged.items():
        if key not in _ALLOWED_SESSION_FIELDS:
            continue
        if key.startswith("step_"):
            clean[key] = 1 if bool(value) else 0
        else:
            clean[key] = value

    if not clean:
        return get_session(conn, session_id)

    clean["updated_at"] = utc_now_iso()
    assignments = ", ".join(f"{col} = ?" for col in clean)
    params = list(clean.values()) + [int(session_id)]
    conn.execute(f"UPDATE daily_sessions SET {assignments} WHERE id = ?", params)
    conn.commit()
    return get_session(conn, session_id)


def add_roleplay_turn(
    conn: sqlite3.Connection,
    session_id: int,
    role: str,
    text_ko: str,
    pronunciation_ko: str = "",
    text_zh: str = "",
    audio_path: str | None = None,
    feedback_json: str | dict[str, Any] | list[Any] | None = None,
    success_score: float | None = None,
    turn_index: int | None = None,
) -> dict[str, Any]:
    if turn_index is None:
        idx_row = conn.execute(
            "SELECT COALESCE(MAX(turn_index), -1) + 1 AS next_idx FROM roleplay_turns WHERE session_id = ?",
            (int(session_id),),
        ).fetchone()
        turn_index = int(idx_row["next_idx"]) if idx_row is not None else 0

    if isinstance(feedback_json, (dict, list)):
        feedback_str: str | None = json.dumps(feedback_json, ensure_ascii=False)
    else:
        feedback_str = feedback_json

    norm_audio = _normalize_recording_url(audio_path) if audio_path else None
    created_at = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO roleplay_turns (
            session_id, turn_index, role, text_ko, pronunciation_ko,
            text_zh, audio_path, feedback_json, success_score, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(session_id),
            int(turn_index),
            role,
            text_ko,
            pronunciation_ko,
            text_zh,
            norm_audio,
            feedback_str,
            float(success_score) if success_score is not None else None,
            created_at,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM roleplay_turns WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    assert row is not None
    return _row_to_turn(row)


def list_roleplay_turns(conn: sqlite3.Connection, session_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM roleplay_turns WHERE session_id = ? ORDER BY turn_index ASC, id ASC",
        (int(session_id),),
    ).fetchall()
    return [_row_to_turn(r) for r in rows]


def create_error_item(
    conn: sqlite3.Connection,
    lesson_id: str,
    category: str,
    grammar_tag: str,
    user_said: str,
    root_cause: str,
    minimal_fix_ko: str,
    retest_prompt_zh: str,
    session_id: int | None = None,
    natural_ko: str = "",
    user_audio_path: str | None = None,
    created_at: str | None = None,
    status: str = "open",
    next_review_at: str | None = None,
) -> dict[str, Any]:
    norm_audio = _normalize_recording_url(user_audio_path)
    ts = created_at or utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO error_items (
            lesson_id, session_id, category, grammar_tag, user_said, root_cause,
            minimal_fix_ko, natural_ko, retest_prompt_zh, user_audio_path,
            status, next_review_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lesson_id,
            int(session_id) if session_id is not None else None,
            category,
            grammar_tag,
            user_said,
            root_cause,
            minimal_fix_ko,
            natural_ko,
            retest_prompt_zh,
            norm_audio,
            status,
            next_review_at,
            ts,
        ),
    )
    conn.commit()
    created = get_error_item(conn, int(cur.lastrowid))
    assert created is not None
    return created


def get_error_item(conn: sqlite3.Connection, error_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM error_items WHERE id = ?", (int(error_id),)).fetchone()
    return _row_to_error_item(row) if row is not None else None


def update_error_item_srs(
    conn: sqlite3.Connection,
    error_id: int,
    updates: dict[str, Any],
) -> dict[str, Any] | None:
    clean: dict[str, Any] = {}
    for key, value in updates.items():
        if key not in _ALLOWED_ERROR_SRS_FIELDS:
            continue
        if key == "user_audio_path":
            clean[key] = _normalize_recording_url(value)
        else:
            clean[key] = value

    if not clean:
        return get_error_item(conn, error_id)

    assignments = ", ".join(f"{col} = ?" for col in clean)
    params = list(clean.values()) + [int(error_id)]
    conn.execute(f"UPDATE error_items SET {assignments} WHERE id = ?", params)
    conn.commit()
    return get_error_item(conn, error_id)


def list_error_items(
    conn: sqlite3.Connection,
    status: str | None = None,
    category: str | None = None,
    lesson_id: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if category:
        clauses.append("category = ?")
        params.append(category)
    if lesson_id:
        clauses.append("lesson_id = ?")
        params.append(lesson_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM error_items {where_sql} ORDER BY created_at DESC, id DESC",
        params,
    ).fetchall()
    return [_row_to_error_item(r) for r in rows]


def list_recent_user_scores(conn: sqlite3.Connection, limit: int = 15) -> list[float]:
    rows = conn.execute(
        """
        SELECT success_score
        FROM roleplay_turns
        WHERE role = 'user' AND success_score IS NOT NULL
        ORDER BY id DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [float(r["success_score"]) for r in reversed(rows)]


def get_settings_dict(conn: sqlite3.Connection, config: AppConfig | None = None) -> dict[str, Any]:
    cfg = config or get_config()
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    stored = {str(r["key"]): str(r["value"]) for r in rows}

    db_api_key = stored.get("deepseek_api_key", "")
    effective_api_key = db_api_key if db_api_key else cfg.deepseek_api_key

    def _int_val(key: str, default: int) -> int:
        raw = stored.get(key, "")
        try:
            return int(raw) if raw != "" else default
        except ValueError:
            return default

    return {
        "deepseek_api_key": effective_api_key,
        "deepseek_base_url": stored.get("deepseek_base_url", cfg.deepseek_base_url),
        "deepseek_model": stored.get("deepseek_model", cfg.deepseek_model),
        "tts_voice": stored.get("tts_voice", cfg.tts_voice),
        "tts_rate": stored.get("tts_rate", cfg.tts_rate),
        "asr_engine": stored.get("asr_engine", cfg.asr_engine),
        "whisper_model": stored.get("whisper_model", cfg.whisper_model),
        "hf_endpoint": stored.get("hf_endpoint", cfg.hf_endpoint),
        "daily_goal_minutes": _int_val("daily_goal_minutes", 60),
        "current_stage": _int_val("current_stage", 0),
        "current_lesson_id": stored.get("current_lesson_id", "s0_01") or "s0_01",
        "current_level": _int_val("current_level", 1),
    }


def update_settings_dict(
    conn: sqlite3.Connection,
    patch: dict[str, Any],
    config: AppConfig | None = None,
) -> dict[str, Any]:
    now_iso = utc_now_iso()
    entries: list[tuple[str, str, str]] = []
    for key, value in patch.items():
        if key not in _ALLOWED_SETTINGS_KEYS or value is None:
            continue
        entries.append((key, str(value), now_iso))

    if entries:
        conn.executemany(
            """
            INSERT INTO settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            entries,
        )
        conn.commit()
    return get_settings_dict(conn, config)


_SAFE_BACKUP_SETTING_KEYS = (
    "tts_voice",
    "tts_rate",
    "asr_engine",
    "whisper_model",
    "daily_goal_minutes",
    "current_stage",
    "current_lesson_id",
    "current_level",
)


def export_backup(conn: sqlite3.Connection) -> dict[str, Any]:
    """Export non-secret user progress (custom lessons, sessions, turns, errors, preferences)."""
    custom_lessons = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM lessons WHERE is_builtin = 0 ORDER BY stage ASC, order_idx ASC"
        ).fetchall()
    ]
    sessions = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM daily_sessions ORDER BY date ASC, id ASC"
        ).fetchall()
    ]
    turns = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM roleplay_turns ORDER BY session_id ASC, turn_index ASC, id ASC"
        ).fetchall()
    ]
    errors = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM error_items ORDER BY id ASC"
        ).fetchall()
    ]
    settings_rows = conn.execute("SELECT key, value FROM settings").fetchall()
    safe_settings = {
        str(r["key"]): str(r["value"])
        for r in settings_rows
        if str(r["key"]) in _SAFE_BACKUP_SETTING_KEYS
    }
    return {
        "version": 1,
        "exported_at": utc_now_iso(),
        "custom_lessons": custom_lessons,
        "daily_sessions": sessions,
        "roleplay_turns": turns,
        "error_items": errors,
        "settings": safe_settings,
    }


def import_backup(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, int]:
    """Restore exported learning progress transactionally without touching API secrets."""
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise ValueError("Unsupported backup format (expected version=1).")

    custom_lessons = payload.get("custom_lessons") or []
    sessions = payload.get("daily_sessions") or []
    turns = payload.get("roleplay_turns") or []
    errors = payload.get("error_items") or []
    safe_settings = payload.get("settings") or {}

    if not all(isinstance(x, list) for x in (custom_lessons, sessions, turns, errors)):
        raise ValueError("Invalid backup payload collections.")
    if not isinstance(safe_settings, dict):
        raise ValueError("Invalid backup settings object.")

    now_iso = utc_now_iso()
    session_id_map: dict[int, int] = {}

    with conn:
        for les in custom_lessons:
            conn.execute(
                """
                INSERT INTO lessons (
                    id, stage, order_idx, title_zh, title_ko, topic_tag, level,
                    phonetic_focus, chunks_json, dialogue_json, roleplay_prompt_json,
                    is_builtin, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(id) DO UPDATE SET
                    stage = excluded.stage,
                    order_idx = excluded.order_idx,
                    title_zh = excluded.title_zh,
                    title_ko = excluded.title_ko,
                    topic_tag = excluded.topic_tag,
                    level = excluded.level,
                    phonetic_focus = excluded.phonetic_focus,
                    chunks_json = excluded.chunks_json,
                    dialogue_json = excluded.dialogue_json,
                    roleplay_prompt_json = excluded.roleplay_prompt_json
                """,
                (
                    str(les["id"]),
                    int(les["stage"]),
                    int(les["order_idx"]),
                    str(les["title_zh"]),
                    str(les["title_ko"]),
                    str(les["topic_tag"]),
                    int(les.get("level", 1)),
                    str(les.get("phonetic_focus", "")),
                    str(les["chunks_json"]),
                    str(les["dialogue_json"]),
                    str(les["roleplay_prompt_json"]),
                    str(les.get("created_at") or now_iso),
                ),
            )

        conn.execute("DELETE FROM error_items")
        conn.execute("DELETE FROM roleplay_turns")
        conn.execute("DELETE FROM daily_sessions")

        for sess in sessions:
            old_id = int(sess["id"])
            cur = conn.execute(
                """
                INSERT INTO daily_sessions (
                    date, lesson_id, level, step_retest_done, step_shadow_done,
                    step_roleplay_done, step_closure_done, closed_errors_count,
                    avg_success_score, duration_sec, mode, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(sess["date"]),
                    str(sess["lesson_id"]),
                    int(sess.get("level", 1)),
                    int(bool(sess.get("step_retest_done", 0))),
                    int(bool(sess.get("step_shadow_done", 0))),
                    int(bool(sess.get("step_roleplay_done", 0))),
                    int(bool(sess.get("step_closure_done", 0))),
                    int(sess.get("closed_errors_count", 0)),
                    sess.get("avg_success_score"),
                    int(sess.get("duration_sec", 0)),
                    str(sess.get("mode", "normal")),
                    str(sess.get("created_at") or now_iso),
                    str(sess.get("updated_at") or now_iso),
                ),
            )
            assert cur.lastrowid is not None
            session_id_map[old_id] = int(cur.lastrowid)

        imported_turns = 0
        for turn in turns:
            mapped_sid = session_id_map.get(int(turn["session_id"]))
            if mapped_sid is None:
                continue
            conn.execute(
                """
                INSERT INTO roleplay_turns (
                    session_id, turn_index, role, text_ko, pronunciation_ko,
                    text_zh, audio_path, feedback_json, success_score, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mapped_sid,
                    int(turn.get("turn_index", 0)),
                    str(turn["role"]),
                    str(turn["text_ko"]),
                    str(turn.get("pronunciation_ko", "")),
                    str(turn.get("text_zh", "")),
                    turn.get("audio_path"),
                    turn.get("feedback_json"),
                    turn.get("success_score"),
                    str(turn.get("created_at") or now_iso),
                ),
            )
            imported_turns += 1

        imported_errors = 0
        for err in errors:
            old_sid = err.get("session_id")
            mapped_sid = session_id_map.get(int(old_sid)) if old_sid is not None else None
            conn.execute(
                """
                INSERT INTO error_items (
                    lesson_id, session_id, category, grammar_tag, user_said,
                    root_cause, minimal_fix_ko, natural_ko, retest_prompt_zh,
                    user_audio_path, status, ease_factor, interval_days,
                    repetitions, consecutive_passes, last_rating, next_review_at,
                    created_at, last_reviewed_at, closed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(err["lesson_id"]),
                    mapped_sid,
                    str(err["category"]),
                    str(err["grammar_tag"]),
                    str(err["user_said"]),
                    str(err["root_cause"]),
                    str(err["minimal_fix_ko"]),
                    str(err.get("natural_ko", "")),
                    str(err["retest_prompt_zh"]),
                    err.get("user_audio_path"),
                    str(err.get("status", "open")),
                    float(err.get("ease_factor", 2.5)),
                    int(err.get("interval_days", 0)),
                    int(err.get("repetitions", 0)),
                    int(err.get("consecutive_passes", 0)),
                    err.get("last_rating"),
                    err.get("next_review_at"),
                    str(err.get("created_at") or now_iso),
                    err.get("last_reviewed_at"),
                    err.get("closed_at"),
                ),
            )
            imported_errors += 1

        setting_entries = [
            (str(k), str(v), now_iso)
            for k, v in safe_settings.items()
            if str(k) in _SAFE_BACKUP_SETTING_KEYS and v is not None
        ]
        if setting_entries:
            conn.executemany(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                setting_entries,
            )

    return {
        "custom_lessons": len(custom_lessons),
        "daily_sessions": len(session_id_map),
        "roleplay_turns": imported_turns,
        "error_items": imported_errors,
    }
