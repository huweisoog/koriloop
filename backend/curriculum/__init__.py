"""Curriculum package exposing the 32 built-in KoriLoop lessons and SQLite seeder."""

from backend.curriculum.loader import SEED_LESSONS_PATH, load_seed_lessons, seed_lessons_into_db

__all__ = [
    "SEED_LESSONS_PATH",
    "load_seed_lessons",
    "seed_lessons_into_db",
]
