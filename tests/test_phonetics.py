"""Unit tests for pure-Python Korean Hangul Unicode & phonological rules."""

from __future__ import annotations

import pytest

from backend.korean_phonetics import (
    analyze_phonetics,
    compose_syllable,
    decompose_syllable,
)


class TestUnicodeSyllableHelpers:
    def test_decompose_compose_boundaries_and_double_batchim(self) -> None:
        assert decompose_syllable("가") == ("ㄱ", "ㅏ", "")
        assert compose_syllable("ㄱ", "ㅏ", "") == "가"

        assert decompose_syllable("힣") == ("ㅎ", "ㅣ", "ㅎ")
        assert compose_syllable("ㅎ", "ㅣ", "ㅎ") == "힣"

        assert decompose_syllable("닭") == ("ㄷ", "ㅏ", "ㄺ")
        assert compose_syllable("ㄷ", "ㅏ", "ㄺ") == "닭"

    @pytest.mark.parametrize("text", ["", "a", "1", "!", " ", "ㄱ", "ㅏ", "가나다"])
    def test_decompose_non_hangul_syllable_returns_none(self, text: str) -> None:
        assert decompose_syllable(text) is None

    def test_compose_invalid_jamo_raises_value_error(self) -> None:
        with pytest.raises(ValueError):
            compose_syllable("X", "ㅏ", "")
        with pytest.raises(ValueError):
            compose_syllable("ㄱ", "Y", "")
        with pytest.raises(ValueError):
            compose_syllable("ㄱ", "ㅏ", "Z")


class TestPhonologicalRules:
    @pytest.mark.parametrize(
        ("surface", "expected_pronounced", "expected_rule_substr"),
        [
            ("한국어", "한구거", "연음"),
            ("합니다", "함니다", "비음화"),
            ("좋다", "조타", "격음화"),
            ("같이", "가치", "구개음화"),
            ("신라", "실라", "유음화"),
        ],
    )
    def test_required_transformations(
        self,
        surface: str,
        expected_pronounced: str,
        expected_rule_substr: str,
    ) -> None:
        result = analyze_phonetics(surface)
        assert result.surface == surface
        assert result.pronounced == expected_pronounced
        assert len(result.rules) >= 1
        assert any(expected_rule_substr in rule for rule in result.rules)

    @pytest.mark.parametrize(
        ("surface", "expected_pronounced", "expected_rule_substr"),
        [
            ("굳이", "구지", "구개음화"),
            ("꽃", "꼳", "끝소리규칙"),
            ("닭", "닥", "끝소리규칙"),
            ("학교", "학꾜", "경음화"),
            ("먹다", "먹따", "경음화"),
            ("읽어", "일거", "연음"),
            ("좋아", "조아", "ㅎ탈락"),
            ("종로", "종노", "비음화"),
        ],
    )
    def test_additional_phonological_rules(
        self,
        surface: str,
        expected_pronounced: str,
        expected_rule_substr: str,
    ) -> None:
        result = analyze_phonetics(surface)
        assert result.surface == surface
        assert result.pronounced == expected_pronounced
        assert len(result.rules) >= 1
        assert any(expected_rule_substr in rule for rule in result.rules)

    def test_multiword_punctuation_and_spaces_preserved(self) -> None:
        text = "안녕하세요, 한국어입니다!"
        result = analyze_phonetics(text)
        assert result.surface == text
        assert result.pronounced == "안녕하세요, 한구거임니다!"
        assert "," in result.pronounced
        assert "!" in result.pronounced
        assert any("연음" in r for r in result.rules)
        assert any("비음화" in r for r in result.rules)

    def test_empty_and_non_hangul_inputs(self) -> None:
        empty = analyze_phonetics("")
        assert empty.surface == ""
        assert empty.pronounced == ""
        assert empty.rules == []

        plain = analyze_phonetics("123, OK!")
        assert plain.pronounced == "123, OK!"
        assert plain.rules == []
