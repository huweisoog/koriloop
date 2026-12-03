"""End-to-end API, repository hygiene, seeding, and daily 4-step workflow tests."""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import io
from pathlib import Path
from typing import Any, Literal
import wave

from fastapi.testclient import TestClient
import pytest

from backend.app import create_app
from backend.config import AppConfig, ensure_data_dirs
from backend.db import create_error_item, get_connection, init_db
from backend.korean_phonetics import analyze_phonetics
from backend.schemas import (
    DialogueLine,
    FossilizationCluster,
    GeneratedLessonPayload,
    LessonChunk,
    LessonOut,
    RetestEvalAIResponse,
    RoleplayIssue,
    RoleplayPromptConfig,
    RoleplayTurnAIResponse,
    TtsResponse,
)
from backend.services.asr_service import AsrService
from backend.services.tts_service import normalize_rate_label


def make_minimal_wav_bytes(duration_sec: float = 0.25, sample_rate: int = 16000) -> bytes:
    """Generate minimal valid 16 kHz mono 16-bit PCM WAV bytes without external tools."""
    nframes = int(sample_rate * duration_sec)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * nframes)
    return buf.getvalue()


class FakeTtsService:
    """In-memory + local-cache stub for TtsService avoiding network edge-tts calls."""

    def __init__(
        self,
        cache_dir: Path,
        default_voice: str = "ko-KR-SunHiNeural",
        default_rate: str = "1.0x",
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.default_voice = default_voice
        self.default_rate = normalize_rate_label(default_rate)

    def configure(
        self,
        default_voice: str | None = None,
        default_rate: str | None = None,
    ) -> None:
        if default_voice is not None and default_voice.strip():
            self.default_voice = default_voice.strip()
        if default_rate is not None and str(default_rate).strip():
            self.default_rate = normalize_rate_label(default_rate)

    async def synthesize(
        self,
        text: str,
        voice: str | None = None,
        rate: str | None = None,
    ) -> TtsResponse:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("TTS text must not be empty.")
        eff_voice = (voice or self.default_voice).strip()
        eff_rate = normalize_rate_label(rate or self.default_rate)
        cache_key = hashlib.sha256(
            f"{clean_text}|{eff_voice}|{eff_rate}".encode("utf-8")
        ).hexdigest()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        mp3_path = self.cache_dir / f"{cache_key}.mp3"
        if mp3_path.exists() and mp3_path.stat().st_size > 0:
            cache_hit = True
        else:
            cache_hit = False
            mp3_path.write_bytes(b"ID3FAKEAUDIO")
        return TtsResponse(
            audio_url=f"/api/audio/tts/{cache_key}.mp3",
            cache_hit=cache_hit,
            voice=eff_voice,
            rate=eff_rate,
            phonetics=analyze_phonetics(clean_text),
        )


class FakeWhisperSegment:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeWhisperInfo:
    def __init__(self, duration: float = 0.25) -> None:
        self.duration = duration


class FakeWhisperModel:
    def transcribe(self, audio_path: str, **kwargs: Any) -> tuple[list[FakeWhisperSegment], FakeWhisperInfo]:
        return ([FakeWhisperSegment("한국어 커피를 주세요.")], FakeWhisperInfo(0.25))


class FakeDeepSeekCoach:
    """Deterministic stub matching DeepSeekCoach async interface."""

    def __init__(self) -> None:
        self.api_key = ""
        self.base_url = "https://api.deepseek.com"
        self.model = "deepseek-chat"
        self.retest_eval_calls = 0

    def configure(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        if api_key is not None:
            self.api_key = api_key
        if base_url is not None:
            self.base_url = base_url
        if model is not None:
            self.model = model

    async def roleplay_turn(
        self,
        lesson: LessonOut,
        level: int,
        history: list[dict[str, Any]],
        user_text: str,
        simpler_mode: bool = False,
    ) -> RoleplayTurnAIResponse:
        return RoleplayTurnAIResponse(
            reply_ko="네, 따뜻한 아메리카노 한 잔 드릴게요.",
            reply_zh="好的，给您一杯热美式咖啡。",
            simpler_ko="네, 아메리카노 한 잔 드릴게요.",
            success_score=0.84,
            user_issues=[
                RoleplayIssue(
                    column="grammar_particle_honorific",
                    category="particle",
                    grammar_tag="-을/를",
                    user_said=user_text,
                    root_cause="宾语助词需使用 -를。",
                    minimal_fix_ko="아메리카노를 주세요.",
                    natural_ko="따뜻한 아메리카노 한 잔 주세요.",
                    retest_prompt_zh="请点一杯美式咖啡。",
                ),
            ],
            closure_trigger_ko="아메리카노를 주세요.",
        )

    async def evaluate_retest(
        self,
        error_item: dict[str, Any],
        user_text: str,
        mode: Literal["retest", "closure"] = "retest",
    ) -> RetestEvalAIResponse:
        self.retest_eval_calls += 1
        return RetestEvalAIResponse(
            passed=True,
            suggested_rating="good",
            feedback_zh="助词 -를 使用正确，表达自然。",
            corrected_ko=error_item["minimal_fix_ko"],
        )

    async def generate_drill_lesson(
        self,
        clusters: list[FossilizationCluster],
        sample_errors: list[dict[str, Any]],
    ) -> GeneratedLessonPayload:
        top_tag = clusters[0].grammar_tag if clusters else "-을/를"
        return GeneratedLessonPayload(
            title_zh=f"15分钟高频纠错：{top_tag}",
            title_ko="자주 틀리는 표현 집중 연습",
            topic_tag="drill",
            level=1,
            phonetic_focus="연음(连音)",
            chunks=[
                LessonChunk(
                    ko="커피를 주세요.",
                    zh="请给我咖啡。",
                    grammar_tag=top_tag,
                    note_zh="宾语后用 -을/를。",
                )
            ],
            dialogue=[
                DialogueLine(speaker="A", ko="무엇을 드릴까요?", zh="请问需要点什么？"),
                DialogueLine(speaker="B", ko="아메리카노를 주세요.", zh="请给我美式咖啡。"),
            ],
            roleplay_prompt=RoleplayPromptConfig(
                ai_role="店员",
                user_role="顾客",
                scenario_zh="巩固助词专项练习",
                goal_zh="正确使用宾语助词完成点单",
                key_vocab=["아메리카노", "주세요"],
                opening_ko="어서 오세요. 무엇을 드릴까요?",
                opening_zh="欢迎光临，请问需要点什么？",
            ),
        )

    async def generate_next_scene(
        self,
        stage: int,
        topic_hint: str = "",
        existing_titles: list[str] | None = None,
    ) -> GeneratedLessonPayload:
        return GeneratedLessonPayload(
            title_zh=f"自定义场景：{topic_hint or '日常对话'}",
            title_ko="맞춤 회화 연습",
            topic_tag=topic_hint or "custom_scene",
            level=2 if stage == 2 else 1,
            phonetic_focus="비음화(鼻音化)",
            chunks=[
                LessonChunk(
                    ko="잠시만 기다려 주세요.",
                    zh="请稍等一下。",
                    grammar_tag="-아/어 주세요",
                    note_zh="礼貌请求表达。",
                )
            ],
            dialogue=[
                DialogueLine(speaker="A", ko="지금 바로 가능해요?", zh="现在马上可以吗？"),
                DialogueLine(speaker="B", ko="잠시만 기다려 주세요.", zh="请稍等一下。"),
            ],
            roleplay_prompt=RoleplayPromptConfig(
                ai_role="服务员",
                user_role="客人",
                scenario_zh="自由扩展场景对话",
                goal_zh="用自然韩语表达需求",
                key_vocab=["잠시만", "기다리다"],
                opening_ko="안녕하세요, 무엇을 도와드릴까요?",
                opening_zh="您好，有什么可以帮您？",
            ),
        )


def _build_test_client(tmp_path: Path) -> tuple[TestClient, AppConfig, FakeDeepSeekCoach, AsrService]:
    data_dir = tmp_path / "data"
    cfg = AppConfig(
        project_root=Path(__file__).resolve().parent.parent,
        data_dir=data_dir,
        db_path=data_dir / "api_test.db",
        tts_cache_dir=data_dir / "tts_cache",
        recordings_dir=data_dir / "recordings",
        deepseek_api_key="",
        hf_endpoint="",
    )
    ensure_data_dirs(cfg)
    coach = FakeDeepSeekCoach()
    tts = FakeTtsService(cache_dir=cfg.tts_cache_dir)
    asr = AsrService(recordings_dir=cfg.recordings_dir, model_size="small", hf_endpoint="")
    asr._ensure_model = lambda: FakeWhisperModel()  # type: ignore[method-assign]
    app = create_app(config=cfg, coach=coach, tts_service=tts, asr_service=asr)
    return TestClient(app), cfg, coach, asr


class TestRepoAndSeeding:
    def test_required_repo_files_and_hygiene(self) -> None:
        root = Path(__file__).resolve().parent.parent
        for rel in (
            "pyproject.toml",
            "requirements.txt",
            ".env.example",
            ".gitignore",
            "run.py",
            "start.bat",
            "README.md",
            "frontend/index.html",
            "frontend/manifest.json",
            "frontend/css/style.css",
            "frontend/js/api.js",
            "frontend/js/audio.js",
            "frontend/js/state.js",
            "frontend/js/app.js",
        ):
            assert (root / rel).is_file(), f"Missing required file: {rel}"

        for view_name in (
            "today.js",
            "retest.js",
            "shadow.js",
            "roleplay.js",
            "closure.js",
            "errors.js",
            "roadmap.js",
            "settings.js",
        ):
            assert (root / "frontend" / "js" / "views" / view_name).is_file()

        env_example = (root / ".env.example").read_text(encoding="utf-8")
        assert "HF_ENDPOINT=\n" in env_example or env_example.endswith("HF_ENDPOINT=")
        assert "DEEPSEEK_API_KEY=\n" in env_example or "DEEPSEEK_API_KEY=" in env_example
        assert "hf-mirror.com" not in env_example

        gitignore = (root / ".gitignore").read_text(encoding="utf-8")
        for entry in (".env", "data/", "__pycache__/", ".pytest_cache/"):
            assert entry in gitignore

        run_py = (root / "run.py").read_text(encoding="utf-8")
        assert "--lan" in run_py

    def test_idempotent_seed_45_lessons(self, isolated_config: AppConfig) -> None:
        assert isolated_config.db_path is not None
        init_db(isolated_config.db_path, seed=True, config=isolated_config)
        init_db(isolated_config.db_path, seed=True, config=isolated_config)

        conn = get_connection(isolated_config.db_path)
        try:
            rows = conn.execute("SELECT stage, COUNT(*) AS cnt FROM lessons GROUP BY stage").fetchall()
            counts = {int(r["stage"]): int(r["cnt"]) for r in rows}
            assert counts == {0: 14, 1: 19, 2: 12}
            total = conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]
            assert total == 45
        finally:
            conn.close()


class TestEndToEndWorkflow:
    def test_full_4_step_workflow_and_endpoints(self, tmp_path: Path) -> None:
        client, cfg, coach, asr = _build_test_client(tmp_path)
        with client:
            # 0. Health + frontend serving
            health = client.get("/api/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok", "lessons_count": 45}

            root_html = client.get("/")
            assert root_html.status_code == 200
            assert "KoriLoop" in root_html.text

            # 1. GET /api/today
            today_resp = client.get("/api/today")
            assert today_resp.status_code == 200
            today_data = today_resp.json()
            assert today_data["lesson"]["id"] == "s0_01"
            assert today_data["closed_today_count"] == 0
            session_id = today_data["session"]["id"]

            # Empty-cluster drill should return 400 before errors exist
            empty_drill = client.post("/api/lessons/drill", json={"select_for_today": False})
            assert empty_drill.status_code == 400

            # 2. TTS synthesis + audio serving + cache hit
            tts_1 = client.post("/api/tts", json={"text": "한국어", "rate": "0.85x"})
            assert tts_1.status_code == 200
            tts_body_1 = tts_1.json()
            assert tts_body_1["cache_hit"] is False
            assert tts_body_1["audio_url"].startswith("/api/audio/tts/")
            assert tts_body_1["phonetics"]["pronounced"] == "한구거"

            audio_tts = client.get(tts_body_1["audio_url"])
            assert audio_tts.status_code == 200
            assert len(audio_tts.content) > 0

            tts_2 = client.post("/api/tts", json={"text": "한국어", "rate": "0.85x"})
            assert tts_2.status_code == 200
            assert tts_2.json()["cache_hit"] is True

            # 3. ASR with minimal 16kHz mono WAV + recording audio serving
            wav_bytes = make_minimal_wav_bytes()
            asr_resp = client.post(
                "/api/asr",
                data={"lesson_id": "s0_01", "engine": "faster_whisper", "initial_prompt": "한국어"},
                files={"audio": ("mic.wav", wav_bytes, "audio/wav")},
            )
            assert asr_resp.status_code == 200
            asr_data = asr_resp.json()
            assert asr_data["text"] == "한국어 커피를 주세요."
            assert asr_data["audio_url"].startswith("/api/audio/recordings/")
            assert asr_data["duration_sec"] > 0

            rec_resp = client.get(asr_data["audio_url"])
            assert rec_resp.status_code == 200
            assert rec_resp.content == wav_bytes

            # 4. Step 2 Shadowing complete
            shadow_resp = client.post("/api/shadow/complete", json={"session_id": session_id})
            assert shadow_resp.status_code == 200
            assert shadow_resp.json()["session"]["step_shadow_done"] is True

            # 5. Step 3 Roleplay start -> turn -> complete
            rp_start = client.post("/api/roleplay/start", json={"lesson_id": "s0_01", "level": 1})
            assert rp_start.status_code == 200
            rp_start_data = rp_start.json()
            assert len(rp_start_data["turns"]) >= 1
            assert rp_start_data["turns"][0]["role"] == "assistant"

            rp_turn = client.post(
                "/api/roleplay/turn",
                json={
                    "session_id": session_id,
                    "user_text": "아메리카노가 주세요.",
                    "user_audio_path": asr_data["audio_url"],
                },
            )
            assert rp_turn.status_code == 200
            rp_turn_data = rp_turn.json()
            assert rp_turn_data["success_score"] == pytest.approx(0.84)
            assert rp_turn_data["session"]["avg_success_score"] == pytest.approx(0.84)
            assert len(rp_turn_data["created_errors"]) == 1
            err_item = rp_turn_data["created_errors"][0]
            assert err_item["status"] == "open"
            assert err_item["column"] == "grammar_particle_honorific"
            assert err_item["user_audio_path"] == asr_data["audio_url"]
            error_id = err_item["id"]

            rp_complete = client.post("/api/roleplay/complete", json={"session_id": session_id})
            assert rp_complete.status_code == 200
            assert rp_complete.json()["session"]["step_roleplay_done"] is True
            assert rp_complete.json()["remaining_open_count"] == 1

            # 6. Step 4 same-day closure (mode="closure")
            closure_resp = client.post(
                "/api/retest/check",
                json={
                    "error_id": error_id,
                    "user_text": "아메리카노를 주세요.",
                    "mode": "closure",
                    "session_id": session_id,
                },
            )
            assert closure_resp.status_code == 200
            closure_data = closure_resp.json()
            assert closure_data["passed"] is True
            assert closure_data["error_item"]["status"] == "retested_today"
            assert closure_data["closed_errors_count"] == 1
            assert closure_data["remaining_open_count"] == 0

            # Verify today summary reflects step_closure_done & closed_today_count
            today_after_closure = client.get("/api/today").json()
            assert today_after_closure["session"]["step_closure_done"] is True
            assert today_after_closure["closed_today_count"] == 1

            # 7. Subsequent spaced retest transitions: retested_today -> scheduled -> mastered
            retest_2 = client.post(
                "/api/retest/check",
                json={"error_id": error_id, "user_text": "아메리카노를 주세요.", "mode": "retest"},
            )
            assert retest_2.status_code == 200
            assert retest_2.json()["error_item"]["status"] == "scheduled"
            assert retest_2.json()["error_item"]["consecutive_passes"] == 2

            # Explicit rating skips coach.evaluate_retest and advances to mastered on 3rd pass
            calls_before_explicit = coach.retest_eval_calls
            retest_3 = client.post(
                "/api/retest/check",
                json={"error_id": error_id, "mode": "retest", "rating": "good"},
            )
            assert retest_3.status_code == 200
            assert coach.retest_eval_calls == calls_before_explicit
            assert retest_3.json()["error_item"]["status"] == "mastered"
            assert retest_3.json()["error_item"]["consecutive_passes"] == 3

            # 8. Analytics endpoint
            analytics = client.get("/api/analytics")
            assert analytics.status_code == 200
            an_data = analytics.json()
            assert an_data["closed_today"] >= 1
            assert an_data["closed_total"] >= 1
            assert an_data["mastered_count"] >= 1
            assert "particle" in an_data["by_category"]
            assert "calibration" in an_data

            # 9. Lessons listing, selection, generation, and populated drill
            lessons_resp = client.get("/api/lessons")
            assert lessons_resp.status_code == 200
            assert len(lessons_resp.json()["lessons"]) == 45

            select_resp = client.post(
                "/api/lessons/select",
                json={"lesson_id": "s1_01", "level": 2},
            )
            assert select_resp.status_code == 200
            assert select_resp.json()["lesson"]["id"] == "s1_01"
            assert select_resp.json()["session"]["level"] == 2

            gen_resp = client.post(
                "/api/lessons/generate",
                json={"stage": 1, "topic_hint": "银行开户"},
            )
            assert gen_resp.status_code == 201
            assert gen_resp.json()["stage"] == 1
            assert gen_resp.json()["is_builtin"] is False

            drill_resp = client.post("/api/lessons/drill", json={"select_for_today": True})
            assert drill_resp.status_code == 200
            drill_data = drill_resp.json()
            assert drill_data["lesson"]["id"].startswith("drill_")
            assert len(drill_data["clusters"]) >= 1

            # 10. Error book browsing
            err_list = client.get("/api/errors", params={"category": "particle"})
            assert err_list.status_code == 200
            assert err_list.json()["total"] >= 1

            # 11. Settings GET & PUT (hf-mirror toggle + masked API key)
            settings_init = client.get("/api/settings")
            assert settings_init.status_code == 200
            assert settings_init.json()["use_hf_mirror"] is False
            assert settings_init.json()["hf_endpoint"] == ""

            settings_on = client.put(
                "/api/settings",
                json={"use_hf_mirror": True, "deepseek_api_key": "sk-secret-123456"},
            )
            assert settings_on.status_code == 200
            s_on_data = settings_on.json()
            assert s_on_data["use_hf_mirror"] is True
            assert s_on_data["hf_endpoint"] == "https://hf-mirror.com"
            assert s_on_data["has_deepseek_api_key"] is True
            assert "sk-secret-123456" not in s_on_data["deepseek_api_key_masked"]
            assert asr.hf_endpoint == "https://hf-mirror.com"
            assert coach.api_key == "sk-secret-123456"

            settings_off = client.put("/api/settings", json={"use_hf_mirror": False})
            assert settings_off.status_code == 200
            assert settings_off.json()["use_hf_mirror"] is False
            assert settings_off.json()["hf_endpoint"] == ""
            assert asr.hf_endpoint == ""

    def test_prior_day_open_errors_go_to_retest_queue_not_closure_queue(self, tmp_path: Path) -> None:
        client, cfg, _, _ = _build_test_client(tmp_path)
        with client:
            today = date.today()
            yesterday = (today - timedelta(days=1)).isoformat()
            assert cfg.db_path is not None
            conn = get_connection(cfg.db_path)
            try:
                create_error_item(
                    conn,
                    lesson_id="s0_02",
                    category="phonetics",
                    grammar_tag="비음화(鼻音化)",
                    user_said="합니따",
                    root_cause="未发生鼻音化",
                    minimal_fix_ko="합니다 [함니다]",
                    retest_prompt_zh="请朗读 합니다",
                    created_at=f"{yesterday}T10:00:00+00:00",
                    status="open",
                )
            finally:
                conn.close()

            today_data = client.get("/api/today", params={"date": today.isoformat()}).json()
            assert len(today_data["closure_queue"]) == 0
            assert len(today_data["retest_queue"]) == 1
            assert today_data["retest_queue"][0]["lesson_id"] == "s0_02"
