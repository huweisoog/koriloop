"""Learning science engine: SM-2/FSRS SRS scheduling, interleaving, 85% calibration, and anti-fossilization."""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from backend.schemas import (
    DifficultyCalibration,
    ErrorCategory,
    FossilizationCluster,
    Rating,
)

GOOD_INTERVALS: list[int] = [1, 3, 7, 16, 35]
_ALL_CATEGORIES: tuple[ErrorCategory, ...] = (
    "phonetics",
    "particle",
    "ending_honorific",
    "grammar",
    "naturalness",
)


def apply_srs_review(
    item: dict[str, Any],
    rating: Rating,
    today: date | None = None,
) -> dict[str, Any]:
    """Compute next SRS state for an error item without mutating the input dict."""
    today = today or date.today()
    now_iso = datetime.now(timezone.utc).isoformat()
    ef = float(item.get("ease_factor", 2.5))
    prev_interval = int(item.get("interval_days", 0))
    curr_status = str(item.get("status", "open"))

    if rating == "again":
        consecutive_passes = 0
        repetitions = 0
        ease_factor = round(max(1.3, ef - 0.20), 2)
        if curr_status == "open":
            new_status = "open"
            interval_days = 0
            next_review_at = today.isoformat()
        else:
            new_status = "scheduled"
            interval_days = 1
            next_review_at = (today + timedelta(days=1)).isoformat()
        closed_at = item.get("closed_at")
    elif rating in ("hard", "good", "easy"):
        consecutive_passes = int(item.get("consecutive_passes", 0)) + 1
        repetitions = int(item.get("repetitions", 0)) + 1

        if rating == "hard":
            ease_factor = round(max(1.3, ef - 0.15), 2)
        elif rating == "easy":
            ease_factor = round(min(3.0, ef + 0.15), 2)
        else:
            ease_factor = round(ef, 2)

        if curr_status == "open":
            new_status = "retested_today"
        elif curr_status == "retested_today" and consecutive_passes < 3:
            new_status = "scheduled"
        elif consecutive_passes >= 3:
            new_status = "mastered"
        else:
            new_status = "scheduled"

        idx = min(repetitions - 1, len(GOOD_INTERVALS) - 1)
        base_good = (
            GOOD_INTERVALS[idx]
            if repetitions <= len(GOOD_INTERVALS)
            else max(1, round(prev_interval * ef))
        )
        if rating == "hard":
            interval_days = 1 if repetitions == 1 else max(2, round(base_good * 0.65))
        elif rating == "easy":
            interval_days = (
                max(3, round(base_good * 1.5))
                if repetitions == 1
                else round(base_good * 1.4)
            )
        else:
            interval_days = base_good

        next_review_at = (today + timedelta(days=interval_days)).isoformat()
        closed_at = item.get("closed_at") or now_iso
    else:
        raise ValueError(f"Unsupported rating: {rating!r}")

    return {
        "status": new_status,
        "ease_factor": ease_factor,
        "interval_days": interval_days,
        "repetitions": repetitions,
        "consecutive_passes": consecutive_passes,
        "last_rating": rating,
        "next_review_at": next_review_at,
        "last_reviewed_at": now_iso,
        "closed_at": closed_at,
    }


def sample_interleaved_retest(
    items: list[dict[str, Any]],
    today: date | None = None,
    limit: int = 8,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Select due retest items with greedy cross-lesson and cross-category interleaving."""
    if limit <= 0:
        return []
    today = today or date.today()
    today_str = today.isoformat()

    eligible: list[dict[str, Any]] = []
    for item in items:
        status = str(item.get("status", "open"))
        if status in ("retested_today", "scheduled"):
            due = item.get("next_review_at")
            if due is not None and str(due)[:10] <= today_str:
                eligible.append(item)
        elif status == "open":
            created_day = str(item.get("created_at", ""))[:10]
            if created_day and created_day < today_str:
                eligible.append(item)

    if not eligible:
        return []

    def _due_key(it: dict[str, Any]) -> str:
        if it.get("status") == "open":
            return str(it.get("created_at", ""))[:10]
        return str(it.get("next_review_at") or "")[:10]

    if seed is not None:
        rng = random.Random(seed)
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for it in eligible:
            buckets[_due_key(it)].append(it)
        ordered: list[dict[str, Any]] = []
        for key in sorted(buckets.keys()):
            bucket = buckets[key]
            rng.shuffle(bucket)
            ordered.extend(bucket)
    else:
        ordered = sorted(
            eligible,
            key=lambda it: (
                _due_key(it),
                0 if it.get("status") == "open" else 1,
                str(it.get("created_at", "")),
                int(it.get("id", 0)),
            ),
        )

    remaining = list(ordered)
    selected: list[dict[str, Any]] = [remaining.pop(0)]

    while remaining and len(selected) < limit:
        last = selected[-1]
        last_lesson = last.get("lesson_id")
        last_cat = last.get("category")

        chosen_idx: int | None = None
        for idx, cand in enumerate(remaining):
            if cand.get("lesson_id") != last_lesson and cand.get("category") != last_cat:
                chosen_idx = idx
                break
        if chosen_idx is None:
            for idx, cand in enumerate(remaining):
                if cand.get("lesson_id") != last_lesson or cand.get("category") != last_cat:
                    chosen_idx = idx
                    break
        if chosen_idx is None:
            chosen_idx = 0

        selected.append(remaining.pop(chosen_idx))

    return selected


def calibrate_difficulty(
    recent_scores: list[float],
    current_level: int = 1,
    current_rate: str = "1.0x",
    window: int = 15,
) -> DifficultyCalibration:
    """Apply the 85%-rule difficulty calibrator over recent roleplay user turn scores."""
    tail = recent_scores[-window:] if window > 0 else []
    scores = [max(0.0, min(1.0, float(s))) for s in tail]
    n = len(scores)

    if n < 3:
        avg_warm = round(sum(scores) / n, 3) if n > 0 else None
        return DifficultyCalibration(
            sample_size=n,
            avg_success_score=avg_warm,
            current_level=current_level,
            recommended_level=current_level,
            current_rate=current_rate,
            recommended_rate=current_rate,
            action="hold",
            zone="warming_up",
            reason_zh=f"近期有效轮次不足 3 轮（当前 {n} 轮），先维持当前难度继续热身。",
        )

    avg = round(sum(scores) / n, 4)

    if avg > 0.90:
        if current_level < 3:
            rec_level = current_level + 1
            rec_rate = current_rate
            reason = f"近期平均成功率 {round(avg * 100)}%，高于 90% 舒适区，建议升至 L{rec_level}。"
        else:
            rec_level = 3
            rec_rate = "1.1x"
            reason = f"近期平均成功率 {round(avg * 100)}%，已达 L3 且高于 90%，建议提速至 1.1x。"
        return DifficultyCalibration(
            sample_size=n,
            avg_success_score=avg,
            current_level=current_level,
            recommended_level=rec_level,
            current_rate=current_rate,
            recommended_rate=rec_rate,
            action="upgrade",
            zone="too_easy",
            reason_zh=reason,
        )

    if avg < 0.72:
        if current_level > 1:
            rec_level = current_level - 1
            rec_rate = "0.85x"
            reason = f"近期平均成功率 {round(avg * 100)}%，低于 72% 阈值，建议降至 L{rec_level} 并放慢至 0.85x。"
        else:
            rec_level = 1
            rec_rate = "0.8x" if current_rate == "0.85x" else "0.85x"
            reason = f"近期平均成功率 {round(avg * 100)}%，当前为 L1，建议放慢语速至 {rec_rate}。"
        return DifficultyCalibration(
            sample_size=n,
            avg_success_score=avg,
            current_level=current_level,
            recommended_level=rec_level,
            current_rate=current_rate,
            recommended_rate=rec_rate,
            action="downgrade",
            zone="too_hard",
            reason_zh=reason,
        )

    return DifficultyCalibration(
        sample_size=n,
        avg_success_score=avg,
        current_level=current_level,
        recommended_level=current_level,
        current_rate=current_rate,
        recommended_rate=current_rate,
        action="hold",
        zone="optimal",
        reason_zh=f"近期平均成功率 {round(avg * 100)}%，处于 72%–90% 最佳挑战区（85% 法则）。",
    )


def top_fossilization_clusters(
    items: list[dict[str, Any]],
    today: date | None = None,
    window_days: int = 14,
    top_k: int = 2,
) -> list[FossilizationCluster]:
    """Group recent errors by (category, grammar_tag) within window_days to spot fossilization."""
    today = today or date.today()
    cutoff = (today - timedelta(days=window_days - 1)).isoformat()

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        created_day = str(item.get("created_at", ""))[:10]
        if created_day >= cutoff:
            cat = str(item.get("category", "grammar"))
            tag = str(item.get("grammar_tag", ""))
            grouped[(cat, tag)].append(item)

    clusters: list[FossilizationCluster] = []
    for (cat, tag), group_items in grouped.items():
        open_count = sum(1 for it in group_items if it.get("status") != "mastered")
        sample_ids = [int(it["id"]) for it in group_items if "id" in it][:5]

        seen_fixes: set[str] = set()
        sample_fixes: list[str] = []
        for it in group_items:
            fix = str(it.get("minimal_fix_ko", "")).strip()
            if fix and fix not in seen_fixes:
                seen_fixes.add(fix)
                sample_fixes.append(fix)
                if len(sample_fixes) >= 3:
                    break

        clusters.append(
            FossilizationCluster(
                category=cat,  # type: ignore[arg-type]
                grammar_tag=tag,
                count=len(group_items),
                open_count=open_count,
                sample_error_ids=sample_ids,
                sample_fixes=sample_fixes,
            )
        )

    clusters.sort(key=lambda c: (-c.count, -c.open_count, c.category, c.grammar_tag))
    return clusters[:top_k]


def should_recommend_drill(clusters: list[FossilizationCluster]) -> bool:
    """Recommend a 15-minute targeted drill when top cluster has >= 2 recent occurrences."""
    return bool(clusters) and clusters[0].count >= 2


def compute_analytics(
    error_items: list[dict[str, Any]],
    daily_sessions: list[dict[str, Any]],
    today: date | None = None,
) -> dict[str, Any]:
    """Compute closed-error-loop counts, 14-day series, category breakdown, and streak days."""
    today = today or date.today()
    today_str = today.isoformat()
    week_cutoff = (today - timedelta(days=6)).isoformat()

    by_category: dict[str, dict[str, int]] = {
        cat: {"total": 0, "open": 0, "retested_today": 0, "scheduled": 0, "mastered": 0}
        for cat in _ALL_CATEGORIES
    }

    closed_by_day: dict[str, int] = defaultdict(int)
    closed_today = 0
    closed_7d = 0
    closed_total = 0
    open_count = 0
    mastered_count = 0

    for item in error_items:
        cat = str(item.get("category", "grammar"))
        if cat not in by_category:
            cat = "grammar"
        status = str(item.get("status", "open"))

        by_category[cat]["total"] += 1
        if status in by_category[cat]:
            by_category[cat][status] += 1

        if status == "open":
            open_count += 1
        elif status == "mastered":
            mastered_count += 1

        closed_at = item.get("closed_at")
        if closed_at is not None and status != "open":
            closed_total += 1
            closed_day = str(closed_at)[:10]
            closed_by_day[closed_day] += 1
            if closed_day == today_str:
                closed_today += 1
            if closed_day >= week_cutoff:
                closed_7d += 1

    daily_closed_series: list[dict[str, Any]] = []
    for offset in range(13, -1, -1):
        day_str = (today - timedelta(days=offset)).isoformat()
        daily_closed_series.append(
            {"date": day_str, "closed_count": closed_by_day.get(day_str, 0)}
        )

    active_dates: set[str] = {day for day, cnt in closed_by_day.items() if cnt > 0}
    for sess in daily_sessions:
        sess_date = str(sess.get("date", ""))[:10]
        if not sess_date:
            continue
        if (
            bool(sess.get("step_closure_done"))
            or bool(sess.get("step_roleplay_done"))
            or int(sess.get("closed_errors_count", 0)) > 0
        ):
            active_dates.add(sess_date)

    streak_days = 0
    cursor: date | None = None
    if today_str in active_dates:
        cursor = today
    elif (today - timedelta(days=1)).isoformat() in active_dates:
        cursor = today - timedelta(days=1)

    while cursor is not None and cursor.isoformat() in active_dates:
        streak_days += 1
        cursor = cursor - timedelta(days=1)

    return {
        "closed_today": closed_today,
        "closed_today_count": closed_today,
        "closed_7d": closed_7d,
        "closed_7d_count": closed_7d,
        "closed_total": closed_total,
        "closed_total_count": closed_total,
        "open_count": open_count,
        "mastered_count": mastered_count,
        "streak_days": streak_days,
        "daily_closed_series": daily_closed_series,
        "by_category": by_category,
    }
