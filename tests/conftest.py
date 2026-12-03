"""Shared pytest fixtures for isolated KoriLoop tests (never touches data/)."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
import sqlite3

import pytest

from backend.config import AppConfig, ensure_data_dirs
from backend.db import get_connection, init_db


@pytest.fixture
def isolated_config(tmp_path: Path) -> AppConfig:
    """Create an AppConfig rooted in tmp_path so production data/ is never touched."""
    data_dir = tmp_path / "data"
    cfg = AppConfig(
        project_root=Path(__file__).resolve().parent.parent,
        data_dir=data_dir,
        db_path=data_dir / "koriloop_test.db",
        tts_cache_dir=data_dir / "tts_cache",
        recordings_dir=data_dir / "recordings",
        deepseek_api_key="",
        hf_endpoint="",
    )
    ensure_data_dirs(cfg)
    return cfg


@pytest.fixture
def empty_db_path(isolated_config: AppConfig) -> Path:
    """Initialize an isolated SQLite DB without built-in lesson seeding (fast SRS/DB tests)."""
    assert isolated_config.db_path is not None
    init_db(isolated_config.db_path, seed=False, config=isolated_config)
    return isolated_config.db_path


@pytest.fixture
def db_conn(empty_db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    """Open a SQLite connection to an unseeded isolated DB with a dummy lesson for FK tests."""
    conn = get_connection(empty_db_path)
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO lessons (
                id, stage, order_idx, title_zh, title_ko, topic_tag, level,
                phonetic_focus, chunks_json, dialogue_json, roleplay_prompt_json,
                is_builtin, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "test_l1",
                0,
                1,
                "测试课程1",
                "테스트 수업 1",
                "test",
                1,
                "연음",
                "[]",
                "[]",
                "{}",
                1,
                "2026-01-01T00:00:00+00:00",
            ),
        )
        conn.commit()
        yield conn
    finally:
        conn.close()


@pytest.fixture
def seeded_db_path(isolated_config: AppConfig) -> Path:
    """Initialize an isolated SQLite DB with all 32 built-in lessons seeded."""
    assert isolated_config.db_path is not None
    init_db(isolated_config.db_path, seed=True, config=isolated_config)
    return isolated_config.db_path


@pytest.fixture
def seeded_conn(seeded_db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    """Open a SQLite connection to a seeded isolated DB."""
    conn = get_connection(seeded_db_path)
    try:
        yield conn
    finally:
        conn.close()
