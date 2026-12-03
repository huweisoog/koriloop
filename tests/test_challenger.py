"""Empirical challenger regression tests covering edge cases, boundaries, and security."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
import pytest

from backend.api.routes import _enrich_lesson
from backend.app import create_app
from backend.config import AppConfig, ensure_data_dirs
from backend.curriculum.loader import load_seed_lessons
from backend.korean_phonetics import analyze_phonetics
from backend.schemas import LessonOut, RoleplayPromptConfig, RoleplayTurnAIResponse
from backend.services.asr_service import DEFAULT_HF_ENDPOINT, AsrService
from backend.services.deepseek_coach import DeepSeekCoach
from backend.services.tts_service import TtsService, normalize_rate
from backend.srs import (
    apply_srs_review,
    calibrate_difficulty,
    sample_interleaved_retest,
    top_fossilization_clusters,
)


def _sample_lesson_out() -> LessonOut:
    return LessonOut(
        id="s0_01",
        stage=0,
        order_idx=1,
        title_zh="测试课程",
        title_ko="테스트 수업",
        topic_tag="test",
        level=1,
        phonetic_focus="연음(连音)",
        chunks=[],
        dialogue=[],
        roleplay_prompt=RoleplayPromptConfig(
            ai_role="店员",
            user_role="顾客",
            scenario_zh="咖啡馆点单",
            goal_zh="礼貌点一杯咖啡",
            key_vocab=["커피", "주세요"],
            opening_ko="어서 오세요.",
            opening_zh="欢迎光临。",
        ),
        is_builtin=True,
        created_at="2026-01-01T00:00:00+00:00",
    )


class _ScriptedCompletions:
    def __init__(self, contents: list[str]) -> None:
        self._contents = list(contents)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        idx = min(len(self.calls) - 1, len(self._contents) - 1)
        content = self._contents[idx]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


class _ScriptedOpenAIClient:
    def __init__(self, contents: list[str]) -> None:
        self.completions = _ScriptedCompletions(contents)
        self.chat = SimpleNamespace(completions=self.completions)


class TestDeepSeekCoachRetryAndValidation:
    def test_empty_api_key_does_not_crash_init_and_raises_runtime_error_on_call(self) -> None:
        coach = DeepSeekCoach(api_key="")
        with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
            coach._get_client()

        with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
            asyncio.run(
                coach.roleplay_turn(
                    lesson=_sample_lesson_out(),
                    level=1,
                    history=[],
                    user_text="커피 주세요.",
                )
            )

    def test_configure_resets_client_when_not_custom(self) -> None:
        coach = DeepSeekCoach(api_key="sk-test-initial")
        fake_cached = object()
        coach._client = fake_cached
        coach.configure(api_key="sk-test-updated", base_url="https://example.com/v1", model="deepseek-chat")
        assert coach._client is None
        assert coach.api_key == "sk-test-updated"
        assert coach.base_url == "https://example.com/v1"

        coach.configure(api_key="")
        assert coach._client is None
        with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
            coach._get_client()

    def test_retry_succeeds_after_invalid_json(self) -> None:
        valid_json = (
            '```json\n'
            '{"reply_ko": "네, 주세요.", "reply_zh": "好的，给您。", "simpler_ko": "네.", '
            '"success_score": 0.85, "user_issues": [], "closure_trigger_ko": ""}'
            '\n```'
        )
        client = _ScriptedOpenAIClient(["{invalid json!!!", valid_json])
        coach = DeepSeekCoach(api_key="", client=client)

        result = asyncio.run(
            coach.roleplay_turn(
                lesson=_sample_lesson_out(),
                level=1,
                history=[],
                user_text="커피 주세요.",
            )
        )
        assert isinstance(result, RoleplayTurnAIResponse)
        assert result.reply_ko == "네, 주세요."
        assert result.success_score == pytest.approx(0.85)
        assert len(client.completions.calls) == 2
        retry_messages = client.completions.calls[1]["messages"]
        assert any("not valid JSON matching the required schema" in m["content"] for m in retry_messages)

    def test_retry_succeeds_after_invalid_schema(self) -> None:
        invalid_schema_json = '{"reply_ko": "네", "success_score": "not-a-float"}'
        valid_json = (
            '{"reply_ko": "잠시만요.", "reply_zh": "请稍等。", "simpler_ko": "잠시만요.", '
            '"success_score": 1.6, "user_issues": ['
            '{"column": "grammar_particle_honorific", "category": "particles", '
            '"grammar_tag": "-을/를", "user_said": "커피가 주세요", '
            '"root_cause": "宾语助词误用", "minimal_fix_ko": "커피를 주세요.", '
            '"natural_ko": "아이스 커피를 주세요.", "retest_prompt_zh": "请点一杯咖啡"}'
            '], "closure_trigger_ko": "커피를 주세요."}'
        )
        client = _ScriptedOpenAIClient([invalid_schema_json, valid_json])
        coach = DeepSeekCoach(api_key="", client=client)

        result = asyncio.run(
            coach.roleplay_turn(
                lesson=_sample_lesson_out(),
                level=1,
                history=[],
                user_text="커피가 주세요.",
            )
        )
        assert len(client.completions.calls) == 2
        assert result.success_score == 1.0  # clamped
        assert len(result.user_issues) == 1
        assert result.user_issues[0].category == "particle"

    def test_both_attempts_fail_raises_value_error(self) -> None:
        client = _ScriptedOpenAIClient(["not json", '{"missing_required": true}'])
        coach = DeepSeekCoach(api_key="", client=client)

        with pytest.raises(ValueError, match="DeepSeek JSON validation failed after retry"):
            asyncio.run(
                coach.roleplay_turn(
                    lesson=_sample_lesson_out(),
                    level=1,
                    history=[],
                    user_text="안녕하세요.",
                )
            )
        assert len(client.completions.calls) == 2


class TestAudioSecurityAndCorruptWav:
    def _client(self, tmp_path: Path) -> TestClient:
        data_dir = tmp_path / "data"
        cfg = AppConfig(
            project_root=Path(__file__).resolve().parent.parent,
            data_dir=data_dir,
            db_path=data_dir / "security_test.db",
            tts_cache_dir=data_dir / "tts_cache",
            recordings_dir=data_dir / "recordings",
        )
        ensure_data_dirs(cfg)
        app = create_app(config=cfg)
        return TestClient(app)

    def test_audio_path_traversal_and_unknown_kind_blocked(self, tmp_path: Path) -> None:
        with self._client(tmp_path) as client:
            for path in (
                "/api/audio/tts/../../.env",
                "/api/audio/tts/%2e%2e/%2e%2e/.env",
                "/api/audio/recordings/..\\secret",
                "/api/audio/recordings/..%5Csecret",
                "/api/audio/unknown/foo",
            ):
                resp = client.get(path)
                assert resp.status_code in (400, 404), f"Unexpected status for {path}: {resp.status_code}"
                assert resp.status_code != 500

            assert client.get("/api/audio/tts/%2e%2e/%2e%2e/.env").status_code == 400
            assert client.get("/api/audio/recordings/..\\secret").status_code == 400
            assert client.get("/api/audio/recordings/..%5Csecret").status_code == 400
            assert client.get("/api/audio/unknown/foo").status_code == 400
            assert client.get("/api/audio/tts/nonexistent.mp3").status_code == 404

    @pytest.mark.parametrize(
        "payload",
        [
            b"",
            b"not-a-wav-payload",
            b"RIFF\x00\x00\x00\x00WAVE",
            b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00",
            (
                b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00"
                b"\x01\x00\x01\x00\x80\x3e\x00\x00\x00\x7d\x00\x00\x02\x00\x10\x00"
                b"data\x00\x00\x00\x00"
            ),
        ],
    )
    def test_asr_corrupt_or_empty_wav_returns_400_cleanly(self, tmp_path: Path, payload: bytes) -> None:
        with self._client(tmp_path) as client:
            resp = client.post(
                "/api/asr",
                data={"engine": "faster_whisper"},
                files={"audio": ("bad.wav", payload, "audio/wav")},
            )
            assert resp.status_code == 400

    def test_tts_empty_text_returns_400_and_rates_normalize(self, tmp_path: Path) -> None:
        assert normalize_rate("0.8x") == "-20%"
        assert normalize_rate("0.85x") == "-15%"
        assert normalize_rate("1.0x") == "+0%"
        assert normalize_rate("1.1x") == "+10%"
        svc = TtsService(cache_dir=tmp_path / "tts_cache")
        with pytest.raises(ValueError, match="empty"):
            asyncio.run(svc.synthesize("   "))


class TestHfEndpointPostImportSync:
    def test_hf_endpoint_syncs_after_huggingface_hub_imported(self, tmp_path: Path) -> None:
        huggingface_hub = pytest.importorskip("huggingface_hub")
        import huggingface_hub.constants as hf_constants

        prev_env = os.environ.get("HF_ENDPOINT")
        prev_const = getattr(hf_constants, "ENDPOINT", DEFAULT_HF_ENDPOINT)
        assert hasattr(huggingface_hub, "__version__")

        try:
            svc = AsrService(recordings_dir=tmp_path / "rec", model_size="small", hf_endpoint="")
            svc.configure(hf_endpoint="https://hf-mirror.com")
            assert os.environ.get("HF_ENDPOINT") == "https://hf-mirror.com"
            assert hf_constants.ENDPOINT == "https://hf-mirror.com"

            svc.configure(hf_endpoint="")
            assert "HF_ENDPOINT" not in os.environ
            assert hf_constants.ENDPOINT == DEFAULT_HF_ENDPOINT

            svc._model = object()
            svc._loaded_model_size = "small"
            svc.configure(model_size="tiny")
            assert svc._model is None
            assert svc._loaded_model_size is None
        finally:
            if prev_env is not None:
                os.environ["HF_ENDPOINT"] = prev_env
            else:
                os.environ.pop("HF_ENDPOINT", None)
            hf_constants.ENDPOINT = prev_const


class TestPhoneticsCurriculumAndSrsBoundaries:
    @pytest.mark.parametrize(
        ("surface", "expected_pronounced"),
        [
            # Double batchim neutralization & liaison
            ("닭", "닥"),
            ("삶", "삼"),
            ("값", "갑"),
            ("여덟", "여덜"),
            ("흙", "흑"),
            ("없다", "업따"),
            ("없어요", "업써요"),
            ("읽고", "익꼬"),
            ("읽어", "일거"),
            ("앉아", "안자"),
            # ㅎ-deletion / aspiration / tensification / nasalization
            ("좋아", "조아"),
            ("많아", "마나"),
            ("싫어", "시러"),
            ("좋다", "조타"),
            ("많다", "만타"),
            ("축하", "추카"),
            ("입학", "이팍"),
            ("좋소", "조쏘"),
            ("좋네요", "존네요"),
            ("괜찮아요", "괜차나요"),
            # Palatalization
            ("굳이", "구지"),
            ("같이", "가치"),
            ("붙여", "부쳐"),
            ("훑이", "훌치"),
            ("해돋이", "해도지"),
            # Liquidization & nasalization
            ("신라", "실라"),
            ("설날", "설랄"),
            ("한라산", "할라산"),
            ("칼날", "칼랄"),
            ("국물", "궁물"),
            ("작년", "장년"),
            ("있는", "인는"),
            ("합니다", "함니다"),
            ("종로", "종노"),
            ("음료", "음뇨"),
            ("국립", "궁닙"),
            ("합리", "함니"),
            # Spaces, punctuation, empty, ASCII/emoji mixed
            ("", ""),
            ("   ", "   "),
            ("Hello 😀 123", "Hello 😀 123"),
            ("한국어! 😀 OK?", "한구거! 😀 OK?"),
            ("안녕하세요, 한국어입니다!", "안녕하세요, 한구거임니다!"),
        ],
    )
    def test_tricky_korean_phonetics(self, surface: str, expected_pronounced: str) -> None:
        result = analyze_phonetics(surface)
        assert result.surface == surface
        assert result.pronounced == expected_pronounced

    def test_all_32_seed_lessons_pass_lesson_out_enrichment(self) -> None:
        lessons = load_seed_lessons()
        assert len(lessons) == 32
        ids = [item["id"] for item in lessons]
        assert len(set(ids)) == 32

        for raw in lessons:
            enriched_input = dict(raw)
            enriched_input["created_at"] = "2026-01-01T00:00:00+00:00"
            lesson = _enrich_lesson(enriched_input)
            assert isinstance(lesson, LessonOut)
            assert 4 <= len(lesson.chunks) <= 6
            assert 4 <= len(lesson.dialogue) <= 6
            assert lesson.roleplay_prompt.opening_ko.strip() != ""
            assert lesson.roleplay_prompt.ai_role.strip() != ""
            assert lesson.roleplay_prompt.user_role.strip() != ""
            assert all(c.phonetics is not None for c in lesson.chunks)
            assert all(d.phonetics is not None for d in lesson.dialogue)

    def test_srs_again_from_mastered_and_ease_factor_floor(self) -> None:
        today = date(2026, 5, 1)
        mastered = {
            "status": "mastered",
            "ease_factor": 1.35,
            "interval_days": 16,
            "repetitions": 4,
            "consecutive_passes": 4,
            "closed_at": "2026-04-01T00:00:00+00:00",
        }
        after_again = apply_srs_review(mastered, "again", today=today)
        assert after_again["status"] == "scheduled"
        assert after_again["consecutive_passes"] == 0
        assert after_again["repetitions"] == 0
        assert after_again["interval_days"] == 1
        assert after_again["ease_factor"] == 1.3
        assert after_again["closed_at"] == "2026-04-01T00:00:00+00:00"

        after_hard = apply_srs_review(after_again, "hard", today=today)
        assert after_hard["ease_factor"] == 1.3

    def test_fossilization_14_day_exact_boundary(self) -> None:
        today = date(2026, 5, 15)
        day_13_ago = (today - timedelta(days=13)).isoformat()
        day_14_ago = (today - timedelta(days=14)).isoformat()

        items = [
            {
                "id": 1,
                "category": "particle",
                "grammar_tag": "-을/를",
                "minimal_fix_ko": "커피를 주세요.",
                "status": "open",
                "created_at": f"{day_13_ago}T09:00:00+00:00",
            },
            {
                "id": 2,
                "category": "particle",
                "grammar_tag": "-을/를",
                "minimal_fix_ko": "물을 주세요.",
                "status": "open",
                "created_at": f"{day_14_ago}T23:59:59+00:00",
            },
        ]
        clusters = top_fossilization_clusters(items, today=today, window_days=14, top_k=2)
        assert len(clusters) == 1
        assert clusters[0].count == 1
        assert clusters[0].sample_error_ids == [1]

    def test_interleaving_when_one_category_dominates(self) -> None:
        today = date(2026, 5, 15)
        items = [
            {
                "id": i,
                "lesson_id": f"s1_0{(i % 3) + 1}",
                "category": "particle" if i < 6 else "phonetics",
                "status": "scheduled",
                "next_review_at": "2026-05-14",
                "created_at": f"2026-05-10T0{i}:00:00+00:00",
            }
            for i in range(7)
        ]
        sampled = sample_interleaved_retest(items, today=today, limit=7)
        assert len(sampled) == 7
        for prev, curr in zip(sampled, sampled[1:]):
            assert prev["lesson_id"] != curr["lesson_id"] or prev["category"] != curr["category"]

    def test_calibrate_difficulty_exact_boundaries(self) -> None:
        low_edge = calibrate_difficulty([0.72, 0.72, 0.72], current_level=2, current_rate="1.0x")
        assert low_edge.action == "hold"
        assert low_edge.zone == "optimal"

        high_edge = calibrate_difficulty([0.90, 0.90, 0.90], current_level=2, current_rate="1.0x")
        assert high_edge.action == "hold"
        assert high_edge.zone == "optimal"

        l3_upgrade = calibrate_difficulty([0.95, 0.96, 0.94], current_level=3, current_rate="1.0x")
        assert l3_upgrade.action == "upgrade"
        assert l3_upgrade.recommended_level == 3
        assert l3_upgrade.recommended_rate == "1.1x"

        l1_downgrade = calibrate_difficulty([0.60, 0.65, 0.62], current_level=1, current_rate="0.85x")
        assert l1_downgrade.action == "downgrade"
        assert l1_downgrade.recommended_level == 1
        assert l1_downgrade.recommended_rate == "0.8x"


class TestCliAndAppSmoke:
    def test_run_py_help_exits_cleanly(self) -> None:
        root = Path(__file__).resolve().parent.parent
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", "run.py", "--help"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert proc.returncode == 0
        for flag in ("--lan", "--host", "--port", "--no-browser", "--reload"):
            assert flag in proc.stdout

    def test_create_app_lifespan_startup_shutdown_and_static_assets(self, isolated_config: AppConfig) -> None:
        app = create_app(config=isolated_config)
        with TestClient(app) as client:
            health = client.get("/api/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok", "lessons_count": 32}
            assert client.get("/").status_code == 200
            assert client.get("/manifest.json").status_code == 200
            assert client.get("/css/style.css").status_code == 200
            assert client.get("/js/app.js").status_code == 200
