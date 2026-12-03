"""FastAPI REST endpoints for KoriLoop."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from datetime import date, datetime, timezone
import hmac
import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend import db, srs
from backend.auth import (
    SESSION_COOKIE_NAME,
    is_https_request,
    is_request_authenticated,
    make_session_cookie_value,
)
from backend.config import AppConfig
from backend.korean_phonetics import analyze_phonetics
from backend.schemas import (
    AsrEngine,
    AsrResponse,
    DailySessionOut,
    DialogueLine,
    ErrorItemOut,
    LessonChunk,
    LessonOut,
    PhoneticResult,
    RetestCheckRequest,
    RetestCheckResponse,
    RoleplayStartRequest,
    RoleplayTurnRequest,
    SettingsOut,
    SettingsUpdateRequest,
    TodayResponse,
    TtsRequest,
    TtsResponse,
    normalize_recording_url,
)
from backend.services.tts_service import normalize_rate_label

router = APIRouter()

_VALID_ASR_ENGINES = {"faster_whisper", "web_speech", "manual"}
_HF_MIRROR_URL = "https://hf-mirror.com"


class SelectLessonRequest(BaseModel):
    lesson_id: str
    level: int | None = Field(default=None, ge=1, le=3)
    date: str | None = None


class GenerateLessonRequest(BaseModel):
    stage: int = Field(ge=1, le=2)
    topic_hint: str = ""


class GenerateDrillRequest(BaseModel):
    select_for_today: bool = True
    stage: int | None = Field(default=None, ge=0, le=2)
    date: str | None = None


class PhoneticsRequest(BaseModel):
    text: str


class SessionActionRequest(BaseModel):
    session_id: int


def get_config_dep(request: Request) -> AppConfig:
    return request.app.state.config


def get_db(request: Request) -> Generator[sqlite3.Connection, None, None]:
    cfg: AppConfig = request.app.state.config
    conn = db.get_connection(cfg.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_coach(request: Request) -> Any:
    return request.app.state.coach


def get_tts_service(request: Request) -> Any:
    return request.app.state.tts_service


def get_asr_service(request: Request) -> Any:
    return request.app.state.asr_service


def _parse_target_date(date_str: str | None) -> date:
    if not date_str:
        return date.today()
    try:
        return date.fromisoformat(date_str.strip()[:10])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid date format: {date_str!r}") from exc


def _enrich_lesson(lesson_dict: dict[str, Any]) -> LessonOut:
    chunks = [
        LessonChunk(
            ko=ch["ko"],
            zh=ch["zh"],
            grammar_tag=ch["grammar_tag"],
            note_zh=ch.get("note_zh", ""),
            phonetics=analyze_phonetics(ch["ko"]),
        )
        for ch in lesson_dict.get("chunks", [])
    ]
    dialogue = [
        DialogueLine(
            speaker=dl["speaker"],
            ko=dl["ko"],
            zh=dl["zh"],
            phonetics=analyze_phonetics(dl["ko"]),
        )
        for dl in lesson_dict.get("dialogue", [])
    ]
    return LessonOut(
        id=lesson_dict["id"],
        stage=lesson_dict["stage"],
        order_idx=lesson_dict["order_idx"],
        title_zh=lesson_dict["title_zh"],
        title_ko=lesson_dict["title_ko"],
        topic_tag=lesson_dict["topic_tag"],
        level=lesson_dict["level"],
        phonetic_focus=lesson_dict.get("phonetic_focus", ""),
        chunks=chunks,
        dialogue=dialogue,
        roleplay_prompt=lesson_dict["roleplay_prompt"],
        is_builtin=bool(lesson_dict["is_builtin"]),
        created_at=lesson_dict["created_at"],
    )


def _mask_api_key(api_key: str) -> str:
    key = (api_key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}...{key[-4:]}"


def _build_settings_out(settings: dict[str, Any], asr_service: Any) -> SettingsOut:
    api_key = str(settings.get("deepseek_api_key", "") or "")
    hf_endpoint = str(settings.get("hf_endpoint", "") or "").strip().rstrip("/")
    asr_engine_raw = str(settings.get("asr_engine", "faster_whisper"))
    asr_engine: AsrEngine = (
        asr_engine_raw if asr_engine_raw in _VALID_ASR_ENGINES else "faster_whisper"  # type: ignore[assignment]
    )
    return SettingsOut(
        has_deepseek_api_key=bool(api_key),
        deepseek_api_key_masked=_mask_api_key(api_key),
        deepseek_base_url=str(settings.get("deepseek_base_url", "https://api.deepseek.com")),
        deepseek_model=str(settings.get("deepseek_model", "deepseek-chat")),
        tts_voice=str(settings.get("tts_voice", "ko-KR-SunHiNeural")),
        tts_rate=str(settings.get("tts_rate", "1.0x")),
        asr_engine=asr_engine,
        whisper_model=str(settings.get("whisper_model", "small")),
        hf_endpoint=hf_endpoint,
        use_hf_mirror=(hf_endpoint == _HF_MIRROR_URL),
        daily_goal_minutes=int(settings.get("daily_goal_minutes", 60)),
        current_stage=int(settings.get("current_stage", 0)),
        current_lesson_id=str(settings.get("current_lesson_id", "s0_01")),
        current_level=int(settings.get("current_level", 1)),
        asr_model_loaded=bool(getattr(asr_service, "is_model_loaded", False)),
    )


def _hydrate_turn_for_api(turn: dict[str, Any]) -> dict[str, Any]:
    out = dict(turn)
    if out.get("role") == "assistant" and out.get("feedback_json"):
        try:
            meta = json.loads(out["feedback_json"])
            if isinstance(meta, dict):
                if "simpler_ko" in meta:
                    out["simpler_ko"] = meta["simpler_ko"]
                if "closure_trigger_ko" in meta:
                    out["closure_trigger_ko"] = meta["closure_trigger_ko"]
        except (TypeError, ValueError):
            pass
    return out


def _get_or_init_today_session(
    conn: sqlite3.Connection,
    cfg: AppConfig,
    target_date: date,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    today_str = target_date.isoformat()
    settings = db.get_settings_dict(conn, cfg)
    session = db.get_latest_session_for_date(conn, today_str)
    if session is None:
        lesson = db.get_lesson(conn, settings["current_lesson_id"])
        if lesson is None:
            lessons = db.list_lessons(conn)
            if not lessons:
                raise HTTPException(status_code=500, detail="Curriculum is empty.")
            lesson = lessons[0]
        level = max(1, min(3, int(settings.get("current_level") or lesson["level"])))
        session = db.get_or_create_daily_session(conn, today_str, lesson["id"], level=level)
    else:
        lesson = db.get_lesson(conn, session["lesson_id"])
        if lesson is None:
            raise HTTPException(status_code=404, detail=f"Lesson {session['lesson_id']!r} not found.")
    return settings, session, lesson


@router.get("/health")
def health_check(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    row = conn.execute("SELECT COUNT(*) AS cnt FROM lessons").fetchone()
    count = int(row["cnt"]) if row is not None else 0
    return {"status": "ok", "lessons_count": count}


@router.get("/today", response_model=TodayResponse)
def get_today(
    date_param: str | None = Query(default=None, alias="date"),
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
) -> TodayResponse:
    target_date = _parse_target_date(date_param)
    today_str = target_date.isoformat()

    settings, session, lesson_dict = _get_or_init_today_session(conn, cfg, target_date)
    all_errors = db.list_error_items(conn)
    all_sessions = db.list_daily_sessions(conn)

    all_due = srs.sample_interleaved_retest(
        all_errors,
        today=target_date,
        limit=max(len(all_errors), 1),
    )
    retest_queue_dicts = all_due[:8]
    closure_queue_dicts = [
        err
        for err in all_errors
        if err["status"] == "open" and str(err["created_at"])[:10] == today_str
    ]

    analytics = srs.compute_analytics(all_errors, all_sessions, today=target_date)
    recent_scores = db.list_recent_user_scores(conn, limit=15)
    calibration = srs.calibrate_difficulty(
        recent_scores,
        current_level=int(session["level"]),
        current_rate=str(settings["tts_rate"]),
    )
    top_clusters = srs.top_fossilization_clusters(
        all_errors,
        today=target_date,
        window_days=14,
        top_k=2,
    )
    recommend_drill = srs.should_recommend_drill(top_clusters)

    return TodayResponse(
        date=today_str,
        session=DailySessionOut.model_validate(session),
        lesson=_enrich_lesson(lesson_dict),
        retest_queue=[ErrorItemOut.model_validate(e) for e in retest_queue_dicts],
        retest_due_count=len(all_due),
        closure_queue=[ErrorItemOut.model_validate(e) for e in closure_queue_dicts],
        closed_today_count=int(analytics["closed_today_count"]),
        closed_7d_count=int(analytics["closed_7d_count"]),
        closed_total_count=int(analytics["closed_total_count"]),
        streak_days=int(analytics["streak_days"]),
        calibration=calibration,
        top_clusters=top_clusters,
        recommend_drill=recommend_drill,
    )


@router.get("/lessons")
def list_lessons_route(
    stage: int | None = Query(default=None, ge=0, le=2),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, list[LessonOut]]:
    lessons = [_enrich_lesson(item) for item in db.list_lessons(conn, stage=stage)]
    return {"lessons": lessons}


@router.post("/lessons/select")
def select_lesson(
    req: SelectLessonRequest,
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
) -> dict[str, Any]:
    lesson = db.get_lesson(conn, req.lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail=f"Lesson {req.lesson_id!r} not found.")

    target_date = _parse_target_date(req.date)
    today_str = target_date.isoformat()
    target_level = req.level if req.level is not None else int(lesson["level"])

    session = db.get_or_create_daily_session(
        conn,
        today_str,
        lesson["id"],
        level=target_level,
    )
    session_level = req.level if req.level is not None else int(session["level"])
    session = db.update_session_fields(conn, session["id"], level=session_level)
    assert session is not None

    db.update_settings_dict(
        conn,
        {
            "current_lesson_id": lesson["id"],
            "current_stage": str(lesson["stage"]),
            "current_level": str(session_level),
        },
        cfg,
    )

    return {
        "session": DailySessionOut.model_validate(session),
        "lesson": _enrich_lesson(lesson),
    }


@router.post("/lessons/generate", response_model=LessonOut, status_code=201)
async def generate_lesson(
    req: GenerateLessonRequest,
    conn: sqlite3.Connection = Depends(get_db),
    coach: Any = Depends(get_coach),
) -> LessonOut:
    existing_titles = [item["title_zh"] for item in db.list_lessons(conn, stage=req.stage)]
    try:
        payload = await coach.generate_next_scene(
            stage=req.stage,
            topic_hint=req.topic_hint,
            existing_titles=existing_titles,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    created = db.insert_lesson(
        conn,
        payload,
        stage=req.stage,
        is_builtin=False,
        id_prefix=f"gen_s{req.stage}",
    )
    return _enrich_lesson(created)


@router.post("/lessons/drill")
async def generate_drill(
    req: GenerateDrillRequest,
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
    coach: Any = Depends(get_coach),
) -> dict[str, Any]:
    target_date = _parse_target_date(req.date)
    all_errors = db.list_error_items(conn)
    clusters = srs.top_fossilization_clusters(
        all_errors,
        today=target_date,
        window_days=14,
        top_k=2,
    )
    if not clusters:
        raise HTTPException(
            status_code=400,
            detail="No recent error clusters found in the last 14 days to build a drill lesson.",
        )

    cluster_keys = {(c.category, c.grammar_tag) for c in clusters}
    sample_errors = [
        err
        for err in all_errors
        if (err["category"], err["grammar_tag"]) in cluster_keys
    ][:6]

    settings = db.get_settings_dict(conn, cfg)
    raw_stage = req.stage if req.stage is not None else int(settings.get("current_stage", 0))
    target_stage = max(0, min(2, raw_stage))

    try:
        payload = await coach.generate_drill_lesson(
            clusters=clusters,
            sample_errors=sample_errors,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    created = db.insert_lesson(
        conn,
        payload,
        stage=target_stage,
        is_builtin=False,
        id_prefix="drill",
    )

    if req.select_for_today:
        today_str = target_date.isoformat()
        sess = db.get_or_create_daily_session(
            conn,
            today_str,
            created["id"],
            level=int(created["level"]),
            mode="drill",
        )
        db.update_session_fields(
            conn,
            sess["id"],
            level=int(created["level"]),
            mode="drill",
        )
        db.update_settings_dict(
            conn,
            {
                "current_lesson_id": created["id"],
                "current_stage": str(created["stage"]),
                "current_level": str(created["level"]),
            },
            cfg,
        )

    return {
        "lesson": _enrich_lesson(created),
        "clusters": clusters,
    }


@router.get("/lessons/{lesson_id}", response_model=LessonOut)
def get_lesson_detail(
    lesson_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> LessonOut:
    lesson = db.get_lesson(conn, lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail=f"Lesson {lesson_id!r} not found.")
    return _enrich_lesson(lesson)


@router.post("/phonetics", response_model=PhoneticResult)
def preview_phonetics(req: PhoneticsRequest) -> PhoneticResult:
    return analyze_phonetics(req.text)


@router.post("/tts", response_model=TtsResponse)
async def synthesize_tts(
    req: TtsRequest,
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
    tts_service: Any = Depends(get_tts_service),
) -> TtsResponse:
    settings = db.get_settings_dict(conn, cfg)
    voice = req.voice or str(settings["tts_voice"])
    rate = req.rate or str(settings["tts_rate"])
    try:
        return await tts_service.synthesize(req.text, voice=voice, rate=rate)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"TTS synthesis failed: {exc}") from exc


@router.post("/asr", response_model=AsrResponse)
async def recognize_speech(
    audio: UploadFile | None = File(default=None),
    lesson_id: str = Form(default=""),
    initial_prompt: str = Form(default=""),
    transcript: str = Form(default=""),
    engine: str = Form(default=""),
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
    asr_service: Any = Depends(get_asr_service),
) -> AsrResponse:
    del lesson_id
    settings = db.get_settings_dict(conn, cfg)
    eff_engine = engine.strip() or str(settings.get("asr_engine", "faster_whisper"))
    if eff_engine not in _VALID_ASR_ENGINES:
        raise HTTPException(status_code=400, detail=f"Unsupported ASR engine: {eff_engine!r}")

    wav_bytes: bytes | None = None
    if audio is not None:
        wav_bytes = await audio.read()

    try:
        return await asr_service.transcribe(
            wav_bytes=wav_bytes,
            engine=eff_engine,
            initial_prompt=initial_prompt,
            transcript_override=transcript,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/audio/{kind}/{subpath:path}")
def serve_audio_file(
    kind: str,
    subpath: str,
    cfg: AppConfig = Depends(get_config_dep),
) -> FileResponse:
    if kind not in ("tts", "recordings"):
        raise HTTPException(status_code=400, detail=f"Unsupported audio kind: {kind!r}")

    if not subpath or "\\" in subpath or subpath.startswith("/"):
        raise HTTPException(status_code=400, detail="Invalid audio path.")
    parts = [p for p in subpath.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise HTTPException(status_code=400, detail="Invalid audio path.")

    base_dir = (cfg.tts_cache_dir if kind == "tts" else cfg.recordings_dir).resolve()  # type: ignore[union-attr]
    target = (base_dir / Path(*parts)).resolve()
    if target == base_dir or not target.is_relative_to(base_dir):
        raise HTTPException(status_code=400, detail="Invalid audio path.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found.")

    suffix = target.suffix.lower()
    if suffix == ".mp3":
        media_type = "audio/mpeg"
    elif suffix == ".wav":
        media_type = "audio/wav"
    else:
        media_type = "application/octet-stream"

    return FileResponse(target, media_type=media_type)


@router.post("/shadow/complete")
def complete_shadow(
    req: SessionActionRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, DailySessionOut]:
    session = db.get_session(conn, req.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session {req.session_id} not found.")
    updated = db.update_session_fields(conn, req.session_id, step_shadow_done=True)
    assert updated is not None
    return {"session": DailySessionOut.model_validate(updated)}


@router.post("/retest/complete")
def complete_retest(
    req: SessionActionRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, DailySessionOut]:
    session = db.get_session(conn, req.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session {req.session_id} not found.")
    updated = db.update_session_fields(conn, req.session_id, step_retest_done=True)
    assert updated is not None
    return {"session": DailySessionOut.model_validate(updated)}


@router.post("/retest/check", response_model=RetestCheckResponse)
async def check_retest(
    req: RetestCheckRequest,
    conn: sqlite3.Connection = Depends(get_db),
    coach: Any = Depends(get_coach),
) -> RetestCheckResponse:
    error_item = db.get_error_item(conn, req.error_id)
    if error_item is None:
        raise HTTPException(status_code=404, detail=f"Error item {req.error_id} not found.")

    sess: dict[str, Any] | None = None
    if req.session_id is not None:
        sess = db.get_session(conn, req.session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail=f"Session {req.session_id} not found.")

    target_date = _parse_target_date(sess["date"]) if sess is not None else date.today()
    today_str = target_date.isoformat()

    if sess is None:
        sess = db.get_latest_session_for_date(conn, today_str)

    if req.rating is not None:
        effective_rating = req.rating
        passed = req.rating != "again"
        feedback_zh = ""
        corrected_ko = str(error_item["minimal_fix_ko"])
    else:
        if not req.user_text.strip():
            raise HTTPException(
                status_code=400,
                detail="user_text is required when rating is not provided.",
            )
        try:
            eval_res = await coach.evaluate_retest(
                error_item=error_item,
                user_text=req.user_text,
                mode=req.mode,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        passed = bool(eval_res.passed)
        effective_rating = eval_res.suggested_rating
        if not passed:
            effective_rating = "again"
        elif effective_rating == "again":
            effective_rating = "good"
        feedback_zh = eval_res.feedback_zh
        corrected_ko = eval_res.corrected_ko or str(error_item["minimal_fix_ko"])

    prev_status = error_item["status"]
    srs_updates = srs.apply_srs_review(error_item, effective_rating, today=target_date)
    if req.user_audio_path and not error_item.get("user_audio_path"):
        srs_updates["user_audio_path"] = req.user_audio_path

    updated_item = db.update_error_item_srs(conn, error_item["id"], srs_updates)
    assert updated_item is not None

    all_errors = db.list_error_items(conn)
    remaining_open_count = sum(
        1
        for err in all_errors
        if err["status"] == "open" and str(err["created_at"])[:10] == today_str
    )

    closed_errors_count = int(sess["closed_errors_count"]) if sess is not None else 0
    if req.mode == "closure":
        if passed and prev_status == "open" and updated_item["status"] == "retested_today":
            closed_errors_count += 1
            if sess is not None:
                sess = db.update_session_fields(
                    conn,
                    sess["id"],
                    closed_errors_count=closed_errors_count,
                )
        if remaining_open_count == 0 and sess is not None:
            sess = db.update_session_fields(conn, sess["id"], step_closure_done=True)
    elif req.mode == "retest" and passed:
        due_remaining = srs.sample_interleaved_retest(all_errors, today=target_date, limit=1)
        if not due_remaining and sess is not None:
            sess = db.update_session_fields(conn, sess["id"], step_retest_done=True)

    return RetestCheckResponse(
        passed=passed,
        rating=effective_rating,
        feedback_zh=feedback_zh,
        corrected_ko=corrected_ko,
        error_item=ErrorItemOut.model_validate(updated_item),
        closed_errors_count=closed_errors_count,
        remaining_open_count=remaining_open_count,
    )


@router.post("/roleplay/start")
def start_roleplay(
    req: RoleplayStartRequest,
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
) -> dict[str, Any]:
    target_date = _parse_target_date(req.date)
    today_str = target_date.isoformat()
    settings = db.get_settings_dict(conn, cfg)

    lesson_id = req.lesson_id or str(settings["current_lesson_id"])
    lesson = db.get_lesson(conn, lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail=f"Lesson {lesson_id!r} not found.")

    if req.level is not None:
        target_level = max(1, min(3, int(req.level)))
    else:
        target_level = max(1, min(3, int(settings.get("current_level") or lesson["level"])))

    session = db.get_or_create_daily_session(
        conn,
        today_str,
        lesson["id"],
        level=target_level,
    )
    if req.level is not None and int(session["level"]) != target_level:
        session = db.update_session_fields(conn, session["id"], level=target_level)
        assert session is not None

    turns = db.list_roleplay_turns(conn, session["id"])
    if not turns:
        rp = lesson["roleplay_prompt"]
        opening_ko = str(rp["opening_ko"])
        opening_zh = str(rp.get("opening_zh", ""))
        opening_pron = analyze_phonetics(opening_ko).pronounced
        first_turn = db.add_roleplay_turn(
            conn,
            session_id=session["id"],
            role="assistant",
            text_ko=opening_ko,
            pronunciation_ko=opening_pron,
            text_zh=opening_zh,
            turn_index=0,
        )
        turns = [first_turn]

    hydrated_turns = [_hydrate_turn_for_api(t) for t in turns]
    recent_scores = db.list_recent_user_scores(conn, limit=15)
    calibration = srs.calibrate_difficulty(
        recent_scores,
        current_level=int(session["level"]),
        current_rate=str(settings["tts_rate"]),
    )

    return {
        "session": DailySessionOut.model_validate(session),
        "lesson": _enrich_lesson(lesson),
        "turns": hydrated_turns,
        "calibration": calibration,
    }


@router.post("/roleplay/turn")
async def submit_roleplay_turn(
    req: RoleplayTurnRequest,
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
    coach: Any = Depends(get_coach),
) -> dict[str, Any]:
    session = db.get_session(conn, req.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session {req.session_id} not found.")

    lesson_dict = db.get_lesson(conn, session["lesson_id"])
    if lesson_dict is None:
        raise HTTPException(status_code=404, detail=f"Lesson {session['lesson_id']!r} not found.")

    lesson_out = _enrich_lesson(lesson_dict)
    history = db.list_roleplay_turns(conn, session["id"])

    try:
        ai_res = await coach.roleplay_turn(
            lesson=lesson_out,
            level=int(session["level"]),
            history=history,
            user_text=req.user_text,
            simpler_mode=req.simpler_mode,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    issues_payload = [issue.model_dump() for issue in ai_res.user_issues]
    norm_audio = normalize_recording_url(req.user_audio_path)
    user_pron = analyze_phonetics(req.user_text).pronounced

    user_turn = db.add_roleplay_turn(
        conn,
        session_id=session["id"],
        role="user",
        text_ko=req.user_text,
        pronunciation_ko=user_pron,
        audio_path=norm_audio,
        feedback_json=issues_payload,
        success_score=ai_res.success_score,
    )

    error_created_at = f"{session['date']}T{datetime.now(timezone.utc).strftime('%H:%M:%S.%f')}+00:00"
    created_errors: list[ErrorItemOut] = []
    for issue in ai_res.user_issues:
        created = db.create_error_item(
            conn,
            lesson_id=session["lesson_id"],
            session_id=session["id"],
            category=issue.category,
            grammar_tag=issue.grammar_tag,
            user_said=issue.user_said,
            root_cause=issue.root_cause,
            minimal_fix_ko=issue.minimal_fix_ko,
            natural_ko=issue.natural_ko,
            retest_prompt_zh=issue.retest_prompt_zh,
            user_audio_path=norm_audio,
            created_at=error_created_at,
            status="open",
        )
        created_errors.append(ErrorItemOut.model_validate(created))

    assistant_pron = analyze_phonetics(ai_res.reply_ko).pronounced
    assistant_turn = db.add_roleplay_turn(
        conn,
        session_id=session["id"],
        role="assistant",
        text_ko=ai_res.reply_ko,
        pronunciation_ko=assistant_pron,
        text_zh=ai_res.reply_zh,
        feedback_json={
            "simpler_ko": ai_res.simpler_ko,
            "closure_trigger_ko": ai_res.closure_trigger_ko,
        },
    )
    assistant_turn_out = _hydrate_turn_for_api(assistant_turn)

    score_rows = conn.execute(
        """
        SELECT success_score
        FROM roleplay_turns
        WHERE session_id = ? AND role = 'user' AND success_score IS NOT NULL
        """,
        (int(session["id"]),),
    ).fetchall()
    session_scores = [float(r["success_score"]) for r in score_rows]
    avg_score = round(sum(session_scores) / len(session_scores), 4) if session_scores else None

    updated_session = db.update_session_fields(
        conn,
        session["id"],
        avg_success_score=avg_score,
        step_roleplay_done=True,
    )
    assert updated_session is not None

    settings = db.get_settings_dict(conn, cfg)
    recent_scores = db.list_recent_user_scores(conn, limit=15)
    calibration = srs.calibrate_difficulty(
        recent_scores,
        current_level=int(updated_session["level"]),
        current_rate=str(settings["tts_rate"]),
    )

    return {
        "assistant_turn": assistant_turn_out,
        "user_turn": user_turn,
        "user_issues": ai_res.user_issues,
        "created_errors": created_errors,
        "success_score": ai_res.success_score,
        "calibration": calibration,
        "session": DailySessionOut.model_validate(updated_session),
    }


@router.post("/roleplay/complete")
def complete_roleplay(
    req: SessionActionRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    session = db.get_session(conn, req.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session {req.session_id} not found.")

    all_errors = db.list_error_items(conn)
    session_open = [
        err
        for err in all_errors
        if err["status"] == "open"
        and (
            err["session_id"] == req.session_id
            or (err["session_id"] is None and str(err["created_at"])[:10] == session["date"])
        )
    ]
    remaining_open_count = len(session_open)

    updates: dict[str, Any] = {"step_roleplay_done": True}
    if remaining_open_count == 0:
        updates["step_closure_done"] = True

    updated = db.update_session_fields(conn, req.session_id, updates)
    assert updated is not None
    return {
        "session": DailySessionOut.model_validate(updated),
        "remaining_open_count": remaining_open_count,
    }


@router.get("/errors")
def list_errors_route(
    status: str | None = Query(default=None),
    category: str | None = Query(default=None),
    lesson_id: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    raw_items = db.list_error_items(
        conn,
        status=status.strip() if status else None,
        category=category.strip() if category else None,
        lesson_id=lesson_id.strip() if lesson_id else None,
    )
    items = [ErrorItemOut.model_validate(item) for item in raw_items]
    return {"items": items, "total": len(items)}


@router.get("/analytics")
def get_analytics(
    date_param: str | None = Query(default=None, alias="date"),
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
) -> dict[str, Any]:
    target_date = _parse_target_date(date_param)
    today_str = target_date.isoformat()

    all_errors = db.list_error_items(conn)
    all_sessions = db.list_daily_sessions(conn)
    analytics = srs.compute_analytics(all_errors, all_sessions, today=target_date)

    settings = db.get_settings_dict(conn, cfg)
    latest_sess = db.get_latest_session_for_date(conn, today_str)
    curr_level = int(latest_sess["level"]) if latest_sess is not None else int(settings.get("current_level", 1))
    recent_scores = db.list_recent_user_scores(conn, limit=15)
    calibration = srs.calibrate_difficulty(
        recent_scores,
        current_level=curr_level,
        current_rate=str(settings["tts_rate"]),
    )
    top_clusters = srs.top_fossilization_clusters(
        all_errors,
        today=target_date,
        window_days=14,
        top_k=2,
    )

    return {
        **analytics,
        "calibration": calibration,
        "top_clusters": top_clusters,
    }


@router.get("/settings", response_model=SettingsOut)
def get_settings_route(
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
    asr_service: Any = Depends(get_asr_service),
) -> SettingsOut:
    settings = db.get_settings_dict(conn, cfg)
    return _build_settings_out(settings, asr_service)


@router.put("/settings", response_model=SettingsOut)
def update_settings_route(
    req: SettingsUpdateRequest,
    conn: sqlite3.Connection = Depends(get_db),
    cfg: AppConfig = Depends(get_config_dep),
    coach: Any = Depends(get_coach),
    tts_service: Any = Depends(get_tts_service),
    asr_service: Any = Depends(get_asr_service),
) -> SettingsOut:
    patch: dict[str, Any] = {}

    if req.deepseek_api_key is not None and req.deepseek_api_key.strip():
        patch["deepseek_api_key"] = req.deepseek_api_key.strip()
    if req.deepseek_base_url is not None and req.deepseek_base_url.strip():
        patch["deepseek_base_url"] = req.deepseek_base_url.strip()
    if req.deepseek_model is not None and req.deepseek_model.strip():
        patch["deepseek_model"] = req.deepseek_model.strip()
    if req.tts_voice is not None and req.tts_voice.strip():
        patch["tts_voice"] = req.tts_voice.strip()
    if req.tts_rate is not None and req.tts_rate.strip():
        try:
            patch["tts_rate"] = normalize_rate_label(req.tts_rate)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if req.asr_engine is not None:
        patch["asr_engine"] = req.asr_engine
    if req.whisper_model is not None and req.whisper_model.strip():
        patch["whisper_model"] = req.whisper_model.strip()

    explicit_hf = req.hf_endpoint.strip().rstrip("/") if req.hf_endpoint is not None else None
    if req.use_hf_mirror is True:
        patch["hf_endpoint"] = explicit_hf if explicit_hf else _HF_MIRROR_URL
    elif req.use_hf_mirror is False:
        patch["hf_endpoint"] = explicit_hf if explicit_hf else ""
    elif explicit_hf is not None:
        patch["hf_endpoint"] = explicit_hf

    if req.daily_goal_minutes is not None:
        patch["daily_goal_minutes"] = str(max(1, int(req.daily_goal_minutes)))
    if req.current_stage is not None:
        patch["current_stage"] = str(max(0, min(2, int(req.current_stage))))
    if req.current_lesson_id is not None and req.current_lesson_id.strip():
        patch["current_lesson_id"] = req.current_lesson_id.strip()
    if req.current_level is not None:
        patch["current_level"] = str(max(1, min(3, int(req.current_level))))

    updated = db.update_settings_dict(conn, patch, cfg)

    if hasattr(coach, "configure"):
        coach.configure(
            api_key=updated["deepseek_api_key"],
            base_url=updated["deepseek_base_url"],
            model=updated["deepseek_model"],
        )
    if hasattr(tts_service, "configure"):
        tts_service.configure(
            default_voice=updated["tts_voice"],
            default_rate=updated["tts_rate"],
        )
    if hasattr(asr_service, "configure"):
        asr_service.configure(
            model_size=updated["whisper_model"],
            hf_endpoint=updated["hf_endpoint"],
        )

    return _build_settings_out(updated, asr_service)


@router.post("/settings/warmup-asr")
async def warmup_asr(
    asr_service: Any = Depends(get_asr_service),
) -> dict[str, Any]:
    return await asyncio.to_thread(asr_service.warmup)


class AuthLoginRequest(BaseModel):
    token: str


@router.get("/auth/status")
def auth_status(
    request: Request,
    cfg: AppConfig = Depends(get_config_dep),
) -> dict[str, bool]:
    required = bool(cfg.access_token)
    authenticated = is_request_authenticated(request, cfg.access_token)
    return {"auth_required": required, "authenticated": authenticated}


@router.post("/auth/login")
def auth_login(
    req: AuthLoginRequest,
    request: Request,
    response: Response,
    cfg: AppConfig = Depends(get_config_dep),
) -> dict[str, bool]:
    if not cfg.access_token:
        return {"auth_required": False, "authenticated": True}
    provided = (req.token or "").strip()
    if not provided or not hmac.compare_digest(provided, cfg.access_token):
        raise HTTPException(status_code=401, detail="访问口令不正确")
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=make_session_cookie_value(cfg.access_token),
        max_age=30 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=is_https_request(request),
        path="/",
    )
    return {"auth_required": True, "authenticated": True}


@router.post("/auth/logout")
def auth_logout(
    response: Response,
    cfg: AppConfig = Depends(get_config_dep),
) -> dict[str, bool]:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"auth_required": bool(cfg.access_token), "authenticated": not bool(cfg.access_token)}


@router.get("/backup/export")
def export_backup_route(
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return db.export_backup(conn)


@router.post("/backup/import")
def import_backup_route(
    payload: dict[str, Any],
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    try:
        counts = db.import_backup(conn, payload)
    except (ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        raise HTTPException(status_code=400, detail=f"导入备份失败：{exc}") from exc
    return {"ok": True, "imported": counts}
