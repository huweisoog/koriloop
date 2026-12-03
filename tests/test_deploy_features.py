"""Tests for optional access gate, progress backup/restore, and Docker deployment files."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import AppConfig

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _make_config(tmp_path: Path, access_token: str = "", api_key: str = "") -> AppConfig:
    data_dir = tmp_path / "data"
    return AppConfig(
        project_root=PROJECT_ROOT,
        data_dir=data_dir,
        db_path=data_dir / "koriloop.db",
        tts_cache_dir=data_dir / "tts_cache",
        recordings_dir=data_dir / "recordings",
        frontend_dir=PROJECT_ROOT / "frontend",
        deepseek_api_key=api_key,
        access_token=access_token,
    )


class TestAccessGate:
    def test_open_when_access_token_empty(self, tmp_path: Path) -> None:
        app = create_app(config=_make_config(tmp_path, access_token=""))
        with TestClient(app) as client:
            st = client.get("/api/auth/status")
            assert st.status_code == 200
            assert st.json() == {"auth_required": False, "authenticated": True}
            assert client.get("/api/today").status_code == 200

    def test_access_gate_cookie_and_header_flow(self, tmp_path: Path) -> None:
        app = create_app(config=_make_config(tmp_path, access_token="korean-2026-pass"))
        with TestClient(app) as client:
            assert client.get("/api/health").status_code == 200
            st = client.get("/api/auth/status")
            assert st.status_code == 200
            assert st.json() == {"auth_required": True, "authenticated": False}

            assert client.get("/api/today").status_code == 401
            assert client.get("/api/settings").status_code == 401
            assert client.get("/api/backup/export").status_code == 401

            bad = client.post("/api/auth/login", json={"token": "wrong"})
            assert bad.status_code == 401

            # Header auth works without cookies
            by_header = client.get("/api/today", headers={"X-Access-Token": "korean-2026-pass"})
            assert by_header.status_code == 200

            # Cookie login unlocks subsequent requests
            ok = client.post("/api/auth/login", json={"token": "korean-2026-pass"})
            assert ok.status_code == 200
            assert ok.json() == {"auth_required": True, "authenticated": True}
            assert "koriloop_session" in ok.cookies

            assert client.get("/api/today").status_code == 200
            assert client.get("/api/auth/status").json() == {
                "auth_required": True,
                "authenticated": True,
            }

            # Logout clears cookie
            out = client.post("/api/auth/logout")
            assert out.status_code == 200
            assert client.get("/api/today").status_code == 401


class TestBackupExportImport:
    def test_backup_roundtrip_excludes_api_key(self, tmp_path: Path) -> None:
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"

        src_app = create_app(config=_make_config(src_dir, api_key="sk-source-secret-do-not-export"))
        with TestClient(src_app) as client:
            # Create session + error + preference change
            client.put("/api/settings", json={"tts_rate": "0.85x", "daily_goal_minutes": 50})
            start = client.post("/api/roleplay/start", json={"lesson_id": "s0_01", "date": "2026-12-03"})
            assert start.status_code == 200

            exported = client.get("/api/backup/export")
            assert exported.status_code == 200
            snap = exported.json()
            assert snap["version"] == 1
            assert len(snap["daily_sessions"]) == 1
            assert len(snap["roleplay_turns"]) >= 1
            assert snap["settings"]["tts_rate"] == "0.85x"
            assert snap["settings"]["daily_goal_minutes"] == "50"
            assert "deepseek_api_key" not in snap["settings"]
            assert "sk-source-secret-do-not-export" not in json.dumps(snap)

        dst_app = create_app(config=_make_config(dst_dir, api_key="sk-target-keep-me"))
        with TestClient(dst_app) as client:
            bad = client.post("/api/backup/import", json={"version": 999})
            assert bad.status_code == 400

            imp = client.post("/api/backup/import", json=snap)
            assert imp.status_code == 200
            assert imp.json()["ok"] is True
            assert imp.json()["imported"]["daily_sessions"] == 1

            # Preferences restored, target API key preserved
            st = client.get("/api/settings").json()
            assert st["tts_rate"] == "0.85x"
            assert st["daily_goal_minutes"] == 50
            assert st["has_deepseek_api_key"] is True

            # Session restored cleanly
            today = client.get("/api/today", params={"date": "2026-12-03"}).json()
            assert today["lesson"]["id"] == "s0_01"


class TestDockerDeploymentAssets:
    def test_dockerfile_and_deploy_docs_present(self) -> None:
        dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
        assert "useradd -m -u 1000 user" in dockerfile
        assert "USER user" in dockerfile
        assert "7860" in dockerfile
        assert "${PORT:-7860}" in dockerfile

        dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
        assert ".env" in dockerignore
        assert "data/" in dockerignore

        assert (PROJECT_ROOT / "DEPLOY.md").is_file()
