"""DeepSeek AI Coach service with lazy OpenAI client initialization and strict JSON retry."""

from __future__ import annotations

import json
import re
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ValidationError

from backend.schemas import (
    FossilizationCluster,
    GeneratedLessonPayload,
    LessonOut,
    RetestEvalAIResponse,
    RoleplayTurnAIResponse,
    column_for_category,
    normalize_category_for_column,
)

T = TypeVar("T", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)


def _strip_json_fences(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = _CODE_FENCE_RE.sub("", text).strip()
    return text


def _normalize_roleplay_payload(data: Any) -> Any:
    """Normalize slightly off-schema LLM attribution fields before Pydantic validation."""
    if not isinstance(data, dict):
        return data
    payload = dict(data)
    raw_issues = payload.get("user_issues")
    if raw_issues is None:
        payload["user_issues"] = []
        return payload
    if not isinstance(raw_issues, list):
        return payload

    normalized_issues: list[Any] = []
    for item in raw_issues:
        if not isinstance(item, dict):
            normalized_issues.append(item)
            continue
        issue = dict(item)
        raw_col = str(issue.get("column") or "").strip()
        raw_cat = issue.get("category")
        grammar_tag = str(issue.get("grammar_tag") or "")
        root_cause = str(issue.get("root_cause") or "")

        norm_cat = normalize_category_for_column(
            str(raw_cat) if raw_cat is not None else None,
            raw_col or None,
            grammar_tag=grammar_tag,
            root_cause=root_cause,
        )
        issue["category"] = norm_cat
        if raw_col not in ("phonetics", "grammar_particle_honorific", "naturalness"):
            issue["column"] = column_for_category(norm_cat)
        normalized_issues.append(issue)

    payload["user_issues"] = normalized_issues
    return payload


class DeepSeekCoach:
    """DeepSeek-powered Korean speaking coach using OpenAI-compatible JSON mode."""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-chat",
        client: Any | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or "https://api.deepseek.com").strip()
        self.model = (model or "deepseek-chat").strip()
        self._client = client
        self._has_custom_client = client is not None

    def configure(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        client: Any | None = None,
    ) -> None:
        """Update credentials/model at runtime and reset lazy client when appropriate."""
        if api_key is not None:
            self.api_key = api_key.strip()
        if base_url is not None and base_url.strip():
            self.base_url = base_url.strip()
        if model is not None and model.strip():
            self.model = model.strip()

        if client is not None:
            self._client = client
            self._has_custom_client = True
        elif not self._has_custom_client:
            self._client = None

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.api_key:
            raise RuntimeError(
                "DEEPSEEK_API_KEY is not configured. Please set it in Settings or .env."
            )
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)
        return self._client

    async def _call_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_cls: type[T],
    ) -> T:
        """Invoke DeepSeek JSON mode and validate output with 1 automatic retry."""
        client = self._get_client()
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        last_exc: Exception | None = None
        for attempt in range(2):
            response = await client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0.3,
            )
            raw_content = response.choices[0].message.content or ""
            cleaned = _strip_json_fences(raw_content)

            try:
                parsed = json.loads(cleaned)
                if schema_cls is RoleplayTurnAIResponse:
                    parsed = _normalize_roleplay_payload(parsed)
                return schema_cls.model_validate(parsed)
            except (json.JSONDecodeError, ValidationError, TypeError) as exc:
                last_exc = exc
                if attempt == 0:
                    messages.append({"role": "assistant", "content": raw_content})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Your previous response was not valid JSON matching the required schema. "
                                f"Validation error: {exc}. "
                                "Please return ONLY a single strictly valid JSON object matching every required field."
                            ),
                        }
                    )
                    continue
                raise ValueError(
                    f"DeepSeek JSON validation failed after retry for {schema_cls.__name__}: {exc}"
                ) from exc

        raise ValueError(f"DeepSeek JSON validation failed: {last_exc}")  # pragma: no cover

    async def roleplay_turn(
        self,
        lesson: LessonOut,
        level: int,
        history: list[dict[str, Any]],
        user_text: str,
        simpler_mode: bool = False,
    ) -> RoleplayTurnAIResponse:
        """Conduct one roleplay turn with level calibration and 3-column error attribution."""
        rp = lesson.roleplay_prompt
        level_guidance = {
            1: "L1 (Gentle Scaffolding): Use short, clear polite Korean (-아/어요), basic everyday words, and 1 simple follow-up question.",
            2: "L2 (Natural Daily): Use natural everyday conversational Korean with common connectors (-아서/어서, -고, -(으)려고) and practical follow-ups.",
            3: "L3 (TOPIK 3 Negotiation): Use richer natural Korean with TOPIK 3 connectors (-기 때문에, -는데, -(으)면 좋겠어요) and polite nuance/follow-up questions.",
        }.get(level, "L1 (Gentle Scaffolding): Keep Korean clear and concise.")

        recent_history = [
            {
                "role": t.get("role", "assistant"),
                "text_ko": t.get("text_ko", ""),
            }
            for t in history[-8:]
        ]

        system_prompt = (
            "You are a Korean speaking coach conducting an immersive roleplay with a Chinese-speaking learner "
            "who already knows Hangul. Always stay in character in `reply_ko` (NEVER switch to Chinese in `reply_ko`).\n"
            "Analyze the learner's latest Korean utterance across 3 attribution columns:\n"
            "1. column='phonetics' -> category='phonetics' (spoken phonological issues like liaison/연음, nasalization/비음화, aspiration, spelling reflecting mispronunciation)\n"
            "2. column='grammar_particle_honorific' -> category in ('particle', 'ending_honorific', 'grammar')\n"
            "3. column='naturalness' -> category='naturalness'\n"
            "Keep `user_issues` focused (0 to 3 high-impact issues; empty list if the learner's Korean is accurate and natural).\n"
            "Return strictly valid JSON with keys:\n"
            "{\n"
            '  "reply_ko": "string (natural Korean in-role reply)",\n'
            '  "reply_zh": "string (Chinese translation of reply_ko)",\n'
            '  "simpler_ko": "string (simpler Korean version of reply_ko)",\n'
            '  "success_score": 0.0 to 1.0,\n'
            '  "user_issues": [\n'
            "    {\n"
            '      "column": "phonetics | grammar_particle_honorific | naturalness",\n'
            '      "category": "phonetics | particle | ending_honorific | grammar | naturalness",\n'
            '      "grammar_tag": "short tag e.g. 助词 에/에서 or 연음",\n'
            '      "user_said": "exact problematic phrase or full utterance",\n'
            '      "root_cause": "concise Chinese explanation of why it is wrong/unnatural",\n'
            '      "minimal_fix_ko": "minimal corrected Korean sentence/phrase",\n'
            '      "natural_ko": "more idiomatic native Korean expression",\n'
            '      "retest_prompt_zh": "Chinese prompt asking the learner to re-express this correctly"\n'
            "    }\n"
            "  ],\n"
            '  "closure_trigger_ko": "short Korean cue for immediate repair if needed, else empty string"\n'
            "}"
        )

        user_prompt = json.dumps(
            {
                "lesson_title_zh": lesson.title_zh,
                "lesson_title_ko": lesson.title_ko,
                "phonetic_focus": lesson.phonetic_focus,
                "ai_role": rp.ai_role,
                "user_role": rp.user_role,
                "scenario_zh": rp.scenario_zh,
                "goal_zh": rp.goal_zh,
                "key_vocab": rp.key_vocab,
                "difficulty_guidance": level_guidance,
                "simpler_mode": simpler_mode,
                "recent_history": recent_history,
                "learner_utterance": user_text,
            },
            ensure_ascii=False,
        )

        return await self._call_json(system_prompt, user_prompt, RoleplayTurnAIResponse)

    async def evaluate_retest(
        self,
        error_item: dict[str, Any],
        user_text: str,
        mode: Literal["retest", "closure"] = "retest",
    ) -> RetestEvalAIResponse:
        """Evaluate whether a learner's retest/closure utterance resolves the target error."""
        system_prompt = (
            "You are a Korean speaking coach grading a learner's oral/text retest attempt.\n"
            "Evaluate semantic adequacy AND whether the learner resolved the target root cause/grammar point "
            "(do NOT require brittle character-for-character equality with minimal_fix_ko if another polite, accurate Korean expression resolves the target error).\n"
            "Return strictly valid JSON with keys:\n"
            "{\n"
            '  "passed": true or false,\n'
            '  "suggested_rating": "again | hard | good | easy",\n'
            '  "feedback_zh": "concise Chinese feedback explaining pass or exact remaining gap",\n'
            '  "corrected_ko": "recommended Korean sentence"\n'
            "}"
        )

        user_prompt = json.dumps(
            {
                "mode": mode,
                "category": error_item.get("category", ""),
                "grammar_tag": error_item.get("grammar_tag", ""),
                "retest_prompt_zh": error_item.get("retest_prompt_zh", ""),
                "original_user_said": error_item.get("user_said", ""),
                "root_cause": error_item.get("root_cause", ""),
                "minimal_fix_ko": error_item.get("minimal_fix_ko", ""),
                "natural_ko": error_item.get("natural_ko", ""),
                "learner_attempt": user_text,
            },
            ensure_ascii=False,
        )

        return await self._call_json(system_prompt, user_prompt, RetestEvalAIResponse)

    async def generate_drill_lesson(
        self,
        clusters: list[FossilizationCluster],
        sample_errors: list[dict[str, Any]],
    ) -> GeneratedLessonPayload:
        """Generate a 15-minute targeted anti-fossilization drill lesson from Top-2 clusters."""
        system_prompt = (
            "You are a Korean curriculum designer creating a 15-minute targeted anti-fossilization drill lesson "
            "for a Chinese learner.\n"
            "Focus specifically on fixing the Top-2 recurring error clusters provided.\n"
            "Return strictly valid JSON matching this schema:\n"
            "{\n"
            '  "title_zh": "string (starting with 专项纠偏：...)",\n'
            '  "title_ko": "string",\n'
            '  "topic_tag": "drill",\n'
            '  "level": 1 | 2 | 3,\n'
            '  "phonetic_focus": "string",\n'
            '  "chunks": [{"ko": "...", "zh": "...", "grammar_tag": "...", "note_zh": "..."}] (4 to 6 items),\n'
            '  "dialogue": [{"speaker": "A"|"B", "ko": "...", "zh": "..."}] (4 to 6 lines),\n'
            '  "roleplay_prompt": {\n'
            '    "ai_role": "...",\n'
            '    "user_role": "...",\n'
            '    "scenario_zh": "...",\n'
            '    "goal_zh": "...",\n'
            '    "key_vocab": ["..."],\n'
            '    "opening_ko": "...",\n'
            '    "opening_zh": "..."\n'
            "  }\n"
            "}"
        )

        user_prompt = json.dumps(
            {
                "top_clusters": [c.model_dump() for c in clusters],
                "sample_errors": [
                    {
                        "category": e.get("category"),
                        "grammar_tag": e.get("grammar_tag"),
                        "user_said": e.get("user_said"),
                        "root_cause": e.get("root_cause"),
                        "minimal_fix_ko": e.get("minimal_fix_ko"),
                        "natural_ko": e.get("natural_ko"),
                    }
                    for e in sample_errors[:6]
                ],
            },
            ensure_ascii=False,
        )

        return await self._call_json(system_prompt, user_prompt, GeneratedLessonPayload)

    async def generate_next_scene(
        self,
        stage: int,
        topic_hint: str = "",
        existing_titles: list[str] | None = None,
    ) -> GeneratedLessonPayload:
        """Generate a new Stage 1 (daily conversation) or Stage 2 (TOPIK 3) lesson."""
        stage_desc = (
            "Stage 1: Practical daily survival conversation in Korea (cafes, errands, clinic, work, friends), level 1 or 2."
            if stage == 1
            else "Stage 2: TOPIK 3 intermediate speaking (past experience narration, comparing two options with reasons, polite negotiation/requests), level 2 or 3."
        )

        system_prompt = (
            "You are a Korean curriculum designer creating a fresh speaking lesson for a Chinese learner.\n"
            f"Target stage specification: {stage_desc}\n"
            "Do NOT duplicate any title in existing_titles.\n"
            "Return strictly valid JSON matching this schema:\n"
            "{\n"
            '  "title_zh": "string",\n'
            '  "title_ko": "string",\n'
            '  "topic_tag": "string",\n'
            '  "level": 1 | 2 | 3,\n'
            '  "phonetic_focus": "string",\n'
            '  "chunks": [{"ko": "...", "zh": "...", "grammar_tag": "...", "note_zh": "..."}] (4 to 6 items),\n'
            '  "dialogue": [{"speaker": "A"|"B", "ko": "...", "zh": "..."}] (4 to 6 lines),\n'
            '  "roleplay_prompt": {\n'
            '    "ai_role": "...",\n'
            '    "user_role": "...",\n'
            '    "scenario_zh": "...",\n'
            '    "goal_zh": "...",\n'
            '    "key_vocab": ["..."],\n'
            '    "opening_ko": "...",\n'
            '    "opening_zh": "..."\n'
            "  }\n"
            "}"
        )

        user_prompt = json.dumps(
            {
                "stage": stage,
                "topic_hint": topic_hint.strip(),
                "existing_titles": existing_titles or [],
            },
            ensure_ascii=False,
        )

        return await self._call_json(system_prompt, user_prompt, GeneratedLessonPayload)
