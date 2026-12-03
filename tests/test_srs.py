"""Unit tests for SRS lifecycle, interleaving, 85% calibration, clustering, and analytics."""

from __future__ import annotations

from datetime import date, timedelta
import sqlite3

from backend.db import (
    add_roleplay_turn,
    create_error_item,
    get_or_create_daily_session,
    list_error_items,
    list_recent_user_scores,
    update_error_item_srs,
    update_session_fields,
)
from backend.srs import (
    apply_srs_review,
    calibrate_difficulty,
    compute_analytics,
    sample_interleaved_retest,
    should_recommend_drill,
    top_fossilization_clusters,
)


class TestSrsLifecycle:
    def test_full_lifecycle_open_to_mastered(self) -> None:
        day0 = date(2026, 6, 1)
        item = {
            "id": 1,
            "status": "open",
            "ease_factor": 2.5,
            "interval_days": 0,
            "repetitions": 0,
            "consecutive_passes": 0,
            "closed_at": None,
        }

        # 1st pass: same-day closure -> retested_today
        u1 = apply_srs_review(item, "good", today=day0)
        assert u1["status"] == "retested_today"
        assert u1["consecutive_passes"] == 1
        assert u1["repetitions"] == 1
        assert u1["interval_days"] == 1
        assert u1["next_review_at"] == (day0 + timedelta(days=1)).isoformat()
        assert u1["closed_at"] is not None

        # 2nd pass: next day -> scheduled
        item2 = {**item, **u1}
        day1 = day0 + timedelta(days=1)
        u2 = apply_srs_review(item2, "good", today=day1)
        assert u2["status"] == "scheduled"
        assert u2["consecutive_passes"] == 2
        assert u2["repetitions"] == 2
        assert u2["interval_days"] == 3
        assert u2["next_review_at"] == (day1 + timedelta(days=3)).isoformat()

        # 3rd consecutive pass -> mastered
        item3 = {**item2, **u2}
        day4 = day1 + timedelta(days=3)
        u3 = apply_srs_review(item3, "easy", today=day4)
        assert u3["status"] == "mastered"
        assert u3["consecutive_passes"] == 3
        assert u3["repetitions"] == 3
        assert u3["ease_factor"] == 2.65
        assert u3["interval_days"] >= 7

    def test_again_resets_consecutive_passes_and_floors_ease_factor(self) -> None:
        today = date(2026, 6, 10)
        item = {
            "id": 2,
            "status": "scheduled",
            "ease_factor": 1.4,
            "interval_days": 7,
            "repetitions": 2,
            "consecutive_passes": 2,
            "closed_at": "2026-06-01T10:00:00+00:00",
        }
        u1 = apply_srs_review(item, "again", today=today)
        assert u1["status"] == "scheduled"
        assert u1["consecutive_passes"] == 0
        assert u1["repetitions"] == 0
        assert u1["ease_factor"] == 1.3
        assert u1["interval_days"] == 1
        assert u1["next_review_at"] == (today + timedelta(days=1)).isoformat()

        # Repeated 'again' keeps ease_factor floored at 1.3
        u2 = apply_srs_review({**item, **u1}, "again", today=today + timedelta(days=1))
        assert u2["ease_factor"] == 1.3
        assert u2["consecutive_passes"] == 0

    def test_open_item_again_stays_open_for_same_day_closure(self) -> None:
        today = date(2026, 6, 10)
        item = {
            "id": 3,
            "status": "open",
            "ease_factor": 2.5,
            "interval_days": 0,
            "repetitions": 0,
            "consecutive_passes": 0,
            "closed_at": None,
        }
        u = apply_srs_review(item, "again", today=today)
        assert u["status"] == "open"
        assert u["consecutive_passes"] == 0
        assert u["interval_days"] == 0
        assert u["next_review_at"] == today.isoformat()
        assert u["closed_at"] is None


class TestInterleavedSampler:
    def test_interleaves_across_lessons_and_categories_and_ignores_future_mastered(self) -> None:
        today = date(2026, 6, 10)
        yesterday_str = (today - timedelta(days=1)).isoformat()
        tomorrow_str = (today + timedelta(days=1)).isoformat()

        items = [
            # Eligible due items across 3 lessons and 4 categories
            {
                "id": 1,
                "lesson_id": "s0_01",
                "category": "phonetics",
                "status": "retested_today",
                "next_review_at": today.isoformat(),
                "created_at": yesterday_str,
            },
            {
                "id": 2,
                "lesson_id": "s0_01",
                "category": "phonetics",
                "status": "scheduled",
                "next_review_at": today.isoformat(),
                "created_at": yesterday_str,
            },
            {
                "id": 3,
                "lesson_id": "s1_01",
                "category": "particle",
                "status": "retested_today",
                "next_review_at": today.isoformat(),
                "created_at": yesterday_str,
            },
            {
                "id": 4,
                "lesson_id": "s1_02",
                "category": "ending_honorific",
                "status": "scheduled",
                "next_review_at": today.isoformat(),
                "created_at": yesterday_str,
            },
            {
                "id": 5,
                "lesson_id": "s1_01",
                "category": "naturalness",
                "status": "open",
                "next_review_at": None,
                "created_at": yesterday_str,
            },
            {
                "id": 6,
                "lesson_id": "s1_02",
                "category": "particle",
                "status": "scheduled",
                "next_review_at": today.isoformat(),
                "created_at": yesterday_str,
            },
            # Must be excluded: same-day open item belongs to Step 4 closure, not Step 1 retest
            {
                "id": 7,
                "lesson_id": "s0_01",
                "category": "grammar",
                "status": "open",
                "next_review_at": None,
                "created_at": today.isoformat(),
            },
            # Must be excluded: future scheduled item
            {
                "id": 8,
                "lesson_id": "s1_03",
                "category": "grammar",
                "status": "scheduled",
                "next_review_at": tomorrow_str,
                "created_at": yesterday_str,
            },
            # Must be excluded: mastered item even with old next_review_at
            {
                "id": 9,
                "lesson_id": "s1_04",
                "category": "grammar",
                "status": "mastered",
                "next_review_at": yesterday_str,
                "created_at": yesterday_str,
            },
        ]

        picked = sample_interleaved_retest(items, today=today, limit=8)
        picked_ids = [it["id"] for it in picked]
        assert set(picked_ids) == {1, 2, 3, 4, 5, 6}
        assert 7 not in picked_ids
        assert 8 not in picked_ids
        assert 9 not in picked_ids

        # Adjacent items must not repeat lesson_id or category when alternatives exist
        for prev, curr in zip(picked, picked[1:]):
            assert prev["lesson_id"] != curr["lesson_id"] or prev["category"] != curr["category"]
        # Specifically for the first 5 transitions before the remaining duplicate pool runs out
        for prev, curr in zip(picked[:4], picked[1:5]):
            assert prev["lesson_id"] != curr["lesson_id"]
            assert prev["category"] != curr["category"]


class TestDifficultyCalibrator:
    def test_warming_up_when_fewer_than_three_samples(self) -> None:
        res0 = calibrate_difficulty([], current_level=1, current_rate="1.0x")
        assert res0.zone == "warming_up"
        assert res0.action == "hold"
        assert res0.sample_size == 0
        assert res0.avg_success_score is None

        res2 = calibrate_difficulty([0.95, 0.95], current_level=2, current_rate="1.0x")
        assert res2.zone == "warming_up"
        assert res2.action == "hold"
        assert res2.recommended_level == 2
        assert res2.sample_size == 2

    def test_upgrade_when_above_90_percent(self) -> None:
        res_l1 = calibrate_difficulty([0.92, 0.95, 0.91], current_level=1, current_rate="1.0x")
        assert res_l1.zone == "too_easy"
        assert res_l1.action == "upgrade"
        assert res_l1.recommended_level == 2

        res_l3 = calibrate_difficulty([0.95, 0.94, 0.96], current_level=3, current_rate="1.0x")
        assert res_l3.zone == "too_easy"
        assert res_l3.action == "upgrade"
        assert res_l3.recommended_level == 3
        assert res_l3.recommended_rate == "1.1x"

    def test_downgrade_when_below_72_percent(self) -> None:
        res_l2 = calibrate_difficulty([0.60, 0.65, 0.70], current_level=2, current_rate="1.0x")
        assert res_l2.zone == "too_hard"
        assert res_l2.action == "downgrade"
        assert res_l2.recommended_level == 1
        assert res_l2.recommended_rate == "0.85x"

        res_l1 = calibrate_difficulty([0.50, 0.55, 0.60], current_level=1, current_rate="0.85x")
        assert res_l1.zone == "too_hard"
        assert res_l1.action == "downgrade"
        assert res_l1.recommended_level == 1
        assert res_l1.recommended_rate == "0.8x"

    def test_optimal_zone_between_72_and_90_percent(self) -> None:
        res = calibrate_difficulty([0.80, 0.85, 0.88], current_level=2, current_rate="1.0x")
        assert res.zone == "optimal"
        assert res.action == "hold"
        assert res.recommended_level == 2
        assert res.recommended_rate == "1.0x"


class TestAntiFossilizationAndAnalytics:
    def test_top_fossilization_clusters_14_day_window(self) -> None:
        today = date(2026, 6, 15)
        recent_d1 = (today - timedelta(days=2)).isoformat()
        recent_d2 = (today - timedelta(days=13)).isoformat()
        stale_d15 = (today - timedelta(days=14)).isoformat()  # strictly outside 14-day inclusive window

        items = [
            # Cluster A: particle / 은/는 vs 이/가 (3 occurrences in window)
            {
                "id": 1,
                "category": "particle",
                "grammar_tag": "은/는 vs 이/가",
                "status": "open",
                "minimal_fix_ko": "저는 학생이에요.",
                "created_at": f"{recent_d1}T09:00:00+00:00",
            },
            {
                "id": 2,
                "category": "particle",
                "grammar_tag": "은/는 vs 이/가",
                "status": "retested_today",
                "minimal_fix_ko": "날씨가 좋아요.",
                "created_at": f"{recent_d2}T09:00:00+00:00",
            },
            {
                "id": 3,
                "category": "particle",
                "grammar_tag": "은/는 vs 이/가",
                "status": "open",
                "minimal_fix_ko": "저는 학생이에요.",
                "created_at": f"{today.isoformat()}T09:00:00+00:00",
            },
            # Cluster B: phonetics / 연음 (2 occurrences in window)
            {
                "id": 4,
                "category": "phonetics",
                "grammar_tag": "연음(连音)",
                "status": "open",
                "minimal_fix_ko": "한국어 [한구거]",
                "created_at": f"{recent_d1}T10:00:00+00:00",
            },
            {
                "id": 5,
                "category": "phonetics",
                "grammar_tag": "연음(连音)",
                "status": "mastered",
                "minimal_fix_ko": "먹어요 [머거요]",
                "created_at": f"{recent_d1}T11:00:00+00:00",
            },
            # Stale Cluster C: >14 days ago (4 occurrences, must be ignored)
            *[
                {
                    "id": 10 + i,
                    "category": "ending_honorific",
                    "grammar_tag": "-아/어요",
                    "status": "open",
                    "minimal_fix_ko": "주세요.",
                    "created_at": f"{stale_d15}T09:00:00+00:00",
                }
                for i in range(4)
            ],
        ]

        clusters = top_fossilization_clusters(items, today=today, window_days=14, top_k=2)
        assert len(clusters) == 2
        assert clusters[0].category == "particle"
        assert clusters[0].grammar_tag == "은/는 vs 이/가"
        assert clusters[0].count == 3
        assert clusters[0].open_count == 3
        assert clusters[0].sample_fixes == ["저는 학생이에요.", "날씨가 좋아요."]

        assert clusters[1].category == "phonetics"
        assert clusters[1].grammar_tag == "연음(连音)"
        assert clusters[1].count == 2
        assert clusters[1].open_count == 1
        assert should_recommend_drill(clusters) is True

    def test_compute_analytics_closed_error_loops_and_streak(self) -> None:
        today = date(2026, 6, 15)
        yesterday = today - timedelta(days=1)
        eight_days_ago = today - timedelta(days=8)

        error_items = [
            {
                "id": 1,
                "category": "particle",
                "status": "retested_today",
                "closed_at": f"{today.isoformat()}T12:00:00+00:00",
            },
            {
                "id": 2,
                "category": "phonetics",
                "status": "scheduled",
                "closed_at": f"{yesterday.isoformat()}T12:00:00+00:00",
            },
            {
                "id": 3,
                "category": "grammar",
                "status": "mastered",
                "closed_at": f"{eight_days_ago.isoformat()}T12:00:00+00:00",
            },
            {
                "id": 4,
                "category": "naturalness",
                "status": "open",
                "closed_at": None,
            },
        ]
        sessions = [
            {
                "date": today.isoformat(),
                "step_closure_done": True,
                "step_roleplay_done": True,
                "closed_errors_count": 1,
            },
            {
                "date": yesterday.isoformat(),
                "step_closure_done": True,
                "step_roleplay_done": True,
                "closed_errors_count": 1,
            },
        ]

        analytics = compute_analytics(error_items, sessions, today=today)
        assert analytics["closed_today"] == 1
        assert analytics["closed_7d"] == 2
        assert analytics["closed_total"] == 3
        assert analytics["open_count"] == 1
        assert analytics["mastered_count"] == 1
        assert analytics["streak_days"] == 2
        assert len(analytics["daily_closed_series"]) == 14
        assert analytics["daily_closed_series"][-1] == {
            "date": today.isoformat(),
            "closed_count": 1,
        }
        assert analytics["by_category"]["particle"]["retested_today"] == 1
        assert analytics["by_category"]["naturalness"]["open"] == 1

    def test_db_persistence_roundtrip_with_srs(self, db_conn: sqlite3.Connection) -> None:
        today = date(2026, 6, 15)
        sess = get_or_create_daily_session(db_conn, today.isoformat(), "test_l1", level=1)
        add_roleplay_turn(
            db_conn,
            sess["id"],
            role="user",
            text_ko="커피 하나 주세요",
            success_score=0.86,
        )
        assert list_recent_user_scores(db_conn, limit=15) == [0.86]

        err = create_error_item(
            db_conn,
            lesson_id="test_l1",
            session_id=sess["id"],
            category="particle",
            grammar_tag="-을/를",
            user_said="커피가 마시고 싶어요",
            root_cause="宾语助词误用",
            minimal_fix_ko="커피를 마시고 싶어요.",
            natural_ko="따뜻한 아메리카노 한 잔 마시고 싶어요.",
            retest_prompt_zh="表达你想喝咖啡",
            user_audio_path="recordings/2026-06-15/test.wav",
            created_at=f"{today.isoformat()}T08:00:00+00:00",
        )
        assert err["column"] == "grammar_particle_honorific"
        assert err["user_audio_path"] == "/api/audio/recordings/2026-06-15/test.wav"

        srs_patch = apply_srs_review(err, "good", today=today)
        updated = update_error_item_srs(db_conn, err["id"], srs_patch)
        assert updated is not None
        assert updated["status"] == "retested_today"

        update_session_fields(db_conn, sess["id"], closed_errors_count=1, step_closure_done=True)
        open_items = list_error_items(db_conn, status="open")
        assert open_items == []
