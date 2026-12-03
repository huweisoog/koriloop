"""Built-in curriculum loader and idempotent SQLite seeder."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

SEED_LESSONS_PATH = Path(__file__).resolve().parent / "seed_lessons.json"

_REQUIRED_LESSON_KEYS = (
    "id",
    "stage",
    "order_idx",
    "title_zh",
    "title_ko",
    "topic_tag",
    "level",
    "phonetic_focus",
    "chunks",
    "dialogue",
    "roleplay_prompt",
    "is_builtin",
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def load_seed_lessons(path: Path | None = None) -> list[dict[str, Any]]:
    """Load and validate the 32 built-in seed lessons (14 Stage 0 + 15 Stage 1 + 3 Stage 2)."""
    seed_path = Path(path) if path is not None else SEED_LESSONS_PATH
    raw = seed_path.read_text(encoding="utf-8")
    data = json.loads(raw)

    assert isinstance(data, list), "seed_lessons.json must contain a JSON array."
    assert len(data) == 32, f"Expected 32 seed lessons, got {len(data)}."

    stage_counts = {0: 0, 1: 0, 2: 0}
    seen_ids: set[str] = set()

    for idx, item in enumerate(data):
        assert isinstance(item, dict), f"Lesson entry at index {idx} must be a dict."
        for key in _REQUIRED_LESSON_KEYS:
            assert key in item, f"Lesson {item.get('id', idx)} missing required key '{key}'."
        assert "created_at" not in item, f"Seed lesson {item['id']} must omit 'created_at'."

        lesson_id = item["id"]
        assert isinstance(lesson_id, str) and lesson_id, f"Invalid lesson id at index {idx}."
        assert lesson_id not in seen_ids, f"Duplicate lesson id: {lesson_id}"
        seen_ids.add(lesson_id)

        stage = int(item["stage"])
        assert stage in stage_counts, f"Invalid stage {stage} in lesson {lesson_id}."
        stage_counts[stage] += 1

        level = int(item["level"])
        assert level in (1, 2, 3), f"Invalid level {level} in lesson {lesson_id}."

        chunks = item["chunks"]
        dialogue = item["dialogue"]
        roleplay = item["roleplay_prompt"]
        assert isinstance(chunks, list) and 4 <= len(chunks) <= 6, (
            f"Lesson {lesson_id} must have 4-6 chunks, got {len(chunks) if isinstance(chunks, list) else type(chunks)}."
        )
        assert isinstance(dialogue, list) and 4 <= len(dialogue) <= 6, (
            f"Lesson {lesson_id} must have 4-6 dialogue lines, got {len(dialogue) if isinstance(dialogue, list) else type(dialogue)}."
        )
        assert isinstance(roleplay, dict), f"Lesson {lesson_id} roleplay_prompt must be an object."
        for rp_key in ("ai_role", "user_role", "scenario_zh", "goal_zh", "key_vocab", "opening_ko", "opening_zh"):
            assert rp_key in roleplay, f"Lesson {lesson_id} roleplay_prompt missing '{rp_key}'."

    assert stage_counts[0] == 14, f"Expected 14 Stage 0 lessons, got {stage_counts[0]}."
    assert stage_counts[1] == 15, f"Expected 15 Stage 1 lessons, got {stage_counts[1]}."
    assert stage_counts[2] == 3, f"Expected 3 Stage 2 lessons, got {stage_counts[2]}."

    return data


def seed_lessons_into_db(conn: sqlite3.Connection) -> int:
    """Idempotently seed all 32 built-in lessons into SQLite, returning newly inserted row count."""
    lessons = load_seed_lessons()
    inserted = 0

    for lesson in lessons:
        created_at = utc_now_iso()
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO lessons (
                id, stage, order_idx, title_zh, title_ko, topic_tag, level,
                phonetic_focus, chunks_json, dialogue_json, roleplay_prompt_json,
                is_builtin, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lesson["id"],
                int(lesson["stage"]),
                int(lesson["order_idx"]),
                lesson["title_zh"],
                lesson["title_ko"],
                lesson["topic_tag"],
                int(lesson["level"]),
                lesson.get("phonetic_focus", ""),
                json.dumps(lesson["chunks"], ensure_ascii=False),
                json.dumps(lesson["dialogue"], ensure_ascii=False),
                json.dumps(lesson["roleplay_prompt"], ensure_ascii=False),
                1 if lesson.get("is_builtin", True) else 0,
                created_at,
            ),
        )
        if cur.rowcount and cur.rowcount > 0:
            inserted += cur.rowcount

    conn.commit()
    return inserted
