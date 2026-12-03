"""Canonical Pydantic v2 schemas and 3-column attribution helpers for KoriLoop."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ErrorCategory = Literal["phonetics", "particle", "ending_honorific", "grammar", "naturalness"]
AttributionColumn = Literal["phonetics", "grammar_particle_honorific", "naturalness"]
ErrorStatus = Literal["open", "retested_today", "scheduled", "mastered"]
Rating = Literal["again", "hard", "good", "easy"]
AsrEngine = Literal["faster_whisper", "web_speech", "manual"]

_GRAMMAR_CATEGORIES: tuple[str, ...] = ("particle", "ending_honorific", "grammar")
_VALID_CATEGORIES: set[str] = {"phonetics", "particle", "ending_honorific", "grammar", "naturalness"}
_VALID_COLUMNS: set[str] = {"phonetics", "grammar_particle_honorific", "naturalness"}


def column_for_category(category: ErrorCategory | str) -> AttributionColumn:
    """Map canonical ErrorCategory to one of the 3 UI/feedback attribution columns."""
    if category == "phonetics":
        return "phonetics"
    if category == "naturalness":
        return "naturalness"
    return "grammar_particle_honorific"


def normalize_category_for_column(
    category: str | None,
    column: str | None = None,
    *,
    grammar_tag: str = "",
    root_cause: str = "",
) -> ErrorCategory:
    """Normalize slightly mismatched LLM category strings cleanly for the target column."""
    cat = (category or "").strip().lower()
    col = (column or "").strip().lower()
    cat_for_hint = "" if cat == "grammar_particle_honorific" else cat
    hint = f"{cat_for_hint} {grammar_tag} {root_cause}".lower()

    if col == "phonetics":
        return "phonetics"
    if col == "naturalness":
        return "naturalness"

    if col == "grammar_particle_honorific":
        if cat in _GRAMMAR_CATEGORIES:
            return cat  # type: ignore[return-value]
        if any(tok in hint for tok in ("particle", "particles", "조사", "助词", "은/는", "이/가", "을/를", "에서", "에게")):
            return "particle"
        if any(
            tok in hint
            for tok in ("honorific", "ending", "敬语", "语尾", "终结", "존댓말", "높임", "어미", "반말", "요체", "습니다")
        ):
            return "ending_honorific"
        return "grammar"

    if cat in _VALID_CATEGORIES:
        return cat  # type: ignore[return-value]
    if any(tok in hint for tok in ("phonetic", "pronunciation", "发音", "音变", "연음", "비음화", "경음화")):
        return "phonetics"
    if any(tok in hint for tok in ("natural", "idiomatic", "地道", "自然", "어색")):
        return "naturalness"
    if any(tok in hint for tok in ("particle", "particles", "조사", "助词")):
        return "particle"
    if any(tok in hint for tok in ("honorific", "ending", "敬语", "语尾", "존댓말", "어미")):
        return "ending_honorific"
    return "grammar"


def normalize_recording_url(path: str | None) -> str | None:
    """Normalize stored user recording paths into playable /api/audio/recordings/... URLs."""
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


class PhoneticResult(BaseModel):
    surface: str
    pronounced: str
    rules: list[str] = Field(default_factory=list)


class LessonChunk(BaseModel):
    ko: str
    zh: str
    grammar_tag: str
    note_zh: str = ""
    phonetics: PhoneticResult | None = None


class DialogueLine(BaseModel):
    speaker: str
    ko: str
    zh: str
    phonetics: PhoneticResult | None = None


class RoleplayPromptConfig(BaseModel):
    ai_role: str
    user_role: str
    scenario_zh: str
    goal_zh: str
    key_vocab: list[str] = Field(default_factory=list)
    opening_ko: str
    opening_zh: str


class LessonOut(BaseModel):
    id: str
    stage: int = Field(ge=0, le=2)
    order_idx: int
    title_zh: str
    title_ko: str
    topic_tag: str
    level: int = Field(ge=1, le=3)
    phonetic_focus: str = ""
    chunks: list[LessonChunk]
    dialogue: list[DialogueLine]
    roleplay_prompt: RoleplayPromptConfig
    is_builtin: bool
    created_at: str


class ErrorItemOut(BaseModel):
    id: int
    lesson_id: str
    session_id: int | None = None
    category: ErrorCategory
    column: AttributionColumn
    grammar_tag: str
    user_said: str
    root_cause: str
    minimal_fix_ko: str
    natural_ko: str = ""
    retest_prompt_zh: str
    user_audio_path: str | None = None
    status: ErrorStatus = "open"
    ease_factor: float = 2.5
    interval_days: int = 0
    repetitions: int = 0
    consecutive_passes: int = 0
    last_rating: Rating | None = None
    next_review_at: str | None = None
    created_at: str
    last_reviewed_at: str | None = None
    closed_at: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _fill_column(cls, data: Any) -> Any:
        if isinstance(data, dict):
            payload = dict(data)
            if not payload.get("column") and payload.get("category"):
                payload["column"] = column_for_category(str(payload["category"]))
            return payload
        return data

    @field_validator("user_audio_path", mode="before")
    @classmethod
    def _normalize_audio_url(cls, value: Any) -> str | None:
        return normalize_recording_url(value)


class DifficultyCalibration(BaseModel):
    sample_size: int
    avg_success_score: float | None = None
    current_level: int
    recommended_level: int
    current_rate: str
    recommended_rate: str
    action: Literal["upgrade", "hold", "downgrade"]
    zone: Literal["warming_up", "too_easy", "optimal", "too_hard"]
    reason_zh: str


class FossilizationCluster(BaseModel):
    category: ErrorCategory
    grammar_tag: str
    count: int
    open_count: int
    sample_error_ids: list[int] = Field(default_factory=list)
    sample_fixes: list[str] = Field(default_factory=list)


class RoleplayIssue(BaseModel):
    column: AttributionColumn
    category: ErrorCategory
    grammar_tag: str
    user_said: str
    root_cause: str
    minimal_fix_ko: str
    natural_ko: str = ""
    retest_prompt_zh: str

    @model_validator(mode="before")
    @classmethod
    def _normalize_attribution(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        raw_col = str(payload.get("column") or "").strip()
        raw_cat = payload.get("category")
        grammar_tag = str(payload.get("grammar_tag") or "")
        root_cause = str(payload.get("root_cause") or "")

        if not raw_col and isinstance(raw_cat, str) and raw_cat.strip() in _VALID_CATEGORIES:
            raw_col = column_for_category(raw_cat.strip())
            payload["column"] = raw_col

        if raw_col in _VALID_COLUMNS:
            payload["category"] = normalize_category_for_column(
                str(raw_cat) if raw_cat is not None else None,
                raw_col,
                grammar_tag=grammar_tag,
                root_cause=root_cause,
            )
        return payload


class RoleplayTurnAIResponse(BaseModel):
    reply_ko: str
    reply_zh: str
    simpler_ko: str = ""
    success_score: float
    user_issues: list[RoleplayIssue] = Field(default_factory=list)
    closure_trigger_ko: str = ""

    @field_validator("success_score", mode="before")
    @classmethod
    def _clamp_score(cls, value: Any) -> float:
        score = float(value)
        return max(0.0, min(1.0, score))


class RetestEvalAIResponse(BaseModel):
    passed: bool
    suggested_rating: Rating
    feedback_zh: str
    corrected_ko: str = ""


class GeneratedLessonPayload(BaseModel):
    title_zh: str
    title_ko: str
    topic_tag: str
    level: int = Field(ge=1, le=3)
    phonetic_focus: str = ""
    chunks: list[LessonChunk]
    dialogue: list[DialogueLine]
    roleplay_prompt: RoleplayPromptConfig


class DailySessionOut(BaseModel):
    id: int
    date: str
    lesson_id: str
    level: int
    step_retest_done: bool
    step_shadow_done: bool
    step_roleplay_done: bool
    step_closure_done: bool
    closed_errors_count: int
    avg_success_score: float | None = None
    duration_sec: int = 0
    mode: str = "normal"


class TodayResponse(BaseModel):
    date: str
    session: DailySessionOut
    lesson: LessonOut
    retest_queue: list[ErrorItemOut]
    retest_due_count: int
    closure_queue: list[ErrorItemOut]
    closed_today_count: int
    closed_7d_count: int
    closed_total_count: int
    streak_days: int
    calibration: DifficultyCalibration
    top_clusters: list[FossilizationCluster]
    recommend_drill: bool


class TtsRequest(BaseModel):
    text: str
    voice: str | None = None
    rate: str | None = None


class TtsResponse(BaseModel):
    audio_url: str
    cache_hit: bool
    voice: str
    rate: str
    phonetics: PhoneticResult


class AsrResponse(BaseModel):
    text: str
    audio_url: str | None = None
    audio_path: str | None = None
    duration_sec: float = 0.0
    engine: AsrEngine
    warning: str | None = None


class RetestCheckRequest(BaseModel):
    error_id: int
    user_text: str = ""
    user_audio_path: str | None = None
    mode: Literal["retest", "closure"] = "retest"
    rating: Rating | None = None
    session_id: int | None = None


class RetestCheckResponse(BaseModel):
    passed: bool
    rating: Rating
    feedback_zh: str
    corrected_ko: str
    error_item: ErrorItemOut
    closed_errors_count: int
    remaining_open_count: int


class RoleplayStartRequest(BaseModel):
    lesson_id: str | None = None
    level: int | None = None
    date: str | None = None


class RoleplayTurnRequest(BaseModel):
    session_id: int
    user_text: str
    user_audio_path: str | None = None
    simpler_mode: bool = False


class SettingsOut(BaseModel):
    has_deepseek_api_key: bool
    deepseek_api_key_masked: str
    deepseek_base_url: str
    deepseek_model: str
    tts_voice: str
    tts_rate: str
    asr_engine: AsrEngine
    whisper_model: str
    hf_endpoint: str
    use_hf_mirror: bool
    daily_goal_minutes: int
    current_stage: int
    current_lesson_id: str
    current_level: int
    asr_model_loaded: bool


class SettingsUpdateRequest(BaseModel):
    deepseek_api_key: str | None = None
    deepseek_base_url: str | None = None
    deepseek_model: str | None = None
    tts_voice: str | None = None
    tts_rate: str | None = None
    asr_engine: AsrEngine | None = None
    whisper_model: str | None = None
    hf_endpoint: str | None = None
    use_hf_mirror: bool | None = None
    daily_goal_minutes: int | None = None
    current_stage: int | None = None
    current_lesson_id: str | None = None
    current_level: int | None = None
