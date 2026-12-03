"""Pure-Python Korean Hangul syllable decomposition/recomposition and spoken phonological rules."""

from __future__ import annotations

from dataclasses import dataclass

try:
    from backend.schemas import PhoneticResult
except ImportError:  # pragma: no cover - allows standalone pure-Python execution
    @dataclass
    class PhoneticResult:  # type: ignore[no-redef]
        surface: str
        pronounced: str
        rules: list[str]


HANGUL_BASE = 0xAC00
HANGUL_END = 0xD7A3

CHOSEONG: tuple[str, ...] = (
    "ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄸ", "ㄹ", "ㅁ", "ㅂ", "ㅃ", "ㅅ",
    "ㅆ", "ㅇ", "ㅈ", "ㅉ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
)
JUNGSEONG: tuple[str, ...] = (
    "ㅏ", "ㅐ", "ㅑ", "ㅒ", "ㅓ", "ㅔ", "ㅕ", "ㅖ", "ㅗ", "ㅘ",
    "ㅙ", "ㅚ", "ㅛ", "ㅜ", "ㅝ", "ㅞ", "ㅟ", "ㅠ", "ㅡ", "ㅢ", "ㅣ",
)
JONGSEONG: tuple[str, ...] = (
    "", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ",
    "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ",
    "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
)

_CHO_IDX = {j: i for i, j in enumerate(CHOSEONG)}
_JUNG_IDX = {j: i for i, j in enumerate(JUNGSEONG)}
_JONG_IDX = {j: i for i, j in enumerate(JONGSEONG)}

_PALATAL_VOWELS = frozenset({"ㅣ", "ㅑ", "ㅕ", "ㅛ", "ㅠ"})

_H_ASPIRATE_MAP = {"ㄱ": "ㅋ", "ㄷ": "ㅌ", "ㅈ": "ㅊ", "ㅂ": "ㅍ"}
_H_REDUCTION = {"ㅎ": "", "ㄶ": "ㄴ", "ㅀ": "ㄹ"}
_REV_H_ASPIRATE_MAP = {
    "ㄱ": ("", "ㅋ"),
    "ㄷ": ("", "ㅌ"),
    "ㅂ": ("", "ㅍ"),
    "ㅈ": ("", "ㅊ"),
    "ㄺ": ("ㄹ", "ㅋ"),
    "ㄼ": ("ㄹ", "ㅍ"),
}

_SINGLE_LIAISON_CODAS = frozenset({
    "ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄹ", "ㅁ", "ㅂ",
    "ㅅ", "ㅆ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ",
})
_DOUBLE_BATCHIM_LIAISON = {
    "ㄳ": ("ㄱ", "ㅆ"),
    "ㄵ": ("ㄴ", "ㅈ"),
    "ㄺ": ("ㄹ", "ㄱ"),
    "ㄻ": ("ㄹ", "ㅁ"),
    "ㄼ": ("ㄹ", "ㅂ"),
    "ㄽ": ("ㄹ", "ㅆ"),
    "ㄾ": ("ㄹ", "ㅌ"),
    "ㄿ": ("ㄹ", "ㅍ"),
    "ㅄ": ("ㅂ", "ㅆ"),
}

_CODA_NEUTRALIZE = {
    "ㄲ": "ㄱ", "ㅋ": "ㄱ", "ㄳ": "ㄱ", "ㄺ": "ㄱ",
    "ㄵ": "ㄴ", "ㄶ": "ㄴ",
    "ㅅ": "ㄷ", "ㅆ": "ㄷ", "ㅈ": "ㄷ", "ㅊ": "ㄷ", "ㅌ": "ㄷ", "ㅎ": "ㄷ",
    "ㄼ": "ㄹ", "ㄽ": "ㄹ", "ㄾ": "ㄹ", "ㅀ": "ㄹ",
    "ㄻ": "ㅁ",
    "ㅍ": "ㅂ", "ㅄ": "ㅂ", "ㄿ": "ㅂ",
}

_NASAL_TRIGGERS = frozenset({"ㄴ", "ㅁ"})
_NASAL_VELAR = frozenset({"ㄱ", "ㄲ", "ㅋ", "ㄳ", "ㄺ"})
_NASAL_CORONAL = frozenset({"ㄷ", "ㅅ", "ㅆ", "ㅈ", "ㅊ", "ㅌ", "ㅎ"})
_NASAL_LABIAL = frozenset({"ㅂ", "ㅍ", "ㅄ", "ㄿ"})

_TENSE_MAP = {"ㄱ": "ㄲ", "ㄷ": "ㄸ", "ㅂ": "ㅃ", "ㅅ": "ㅆ", "ㅈ": "ㅉ"}


def is_hangul_syllable(ch: str) -> bool:
    """Return True if ch is a single precomposed Hangul syllable (U+AC00..U+D7A3)."""
    return isinstance(ch, str) and len(ch) == 1 and HANGUL_BASE <= ord(ch) <= HANGUL_END


def decompose_syllable(ch: str) -> tuple[str, str, str] | None:
    """Decompose a precomposed Hangul syllable into (choseong, jungseong, jongseong)."""
    if not is_hangul_syllable(ch):
        return None
    offset = ord(ch) - HANGUL_BASE
    cho_idx = offset // (21 * 28)
    jung_idx = (offset % (21 * 28)) // 28
    jong_idx = offset % 28
    return (CHOSEONG[cho_idx], JUNGSEONG[jung_idx], JONGSEONG[jong_idx])


def compose_syllable(cho: str, jung: str, jong: str = "") -> str:
    """Compose (choseong, jungseong, jongseong) jamo into a single Hangul syllable."""
    cho_idx = _CHO_IDX.get(cho)
    jung_idx = _JUNG_IDX.get(jung)
    jong_idx = _JONG_IDX.get(jong)
    if cho_idx is None or jung_idx is None or jong_idx is None:
        raise ValueError(f"Invalid Hangul jamo: cho={cho!r}, jung={jung!r}, jong={jong!r}")
    return chr(HANGUL_BASE + cho_idx * 21 * 28 + jung_idx * 28 + jong_idx)


def _apply_eojeol_rules(sylls: list[list[str]], rules_out: list[str]) -> str:
    """Apply ordered spoken Korean phonological rules to a contiguous Hangul syllable run."""
    n = len(sylls)
    if n == 0:
        return ""

    step_1_3_tags: list[str] = []
    step_5_7_tags: list[str] = []

    # 1. Palatalization (구개음화)
    for i in range(n - 1):
        curr_jong = sylls[i][2]
        next_cho = sylls[i + 1][0]
        next_jung = sylls[i + 1][1]
        if next_cho == "ㅇ" and next_jung in _PALATAL_VOWELS:
            if curr_jong == "ㄷ":
                sylls[i][2] = ""
                sylls[i + 1][0] = "ㅈ"
                step_1_3_tags.append("구개음화(腭化)")
            elif curr_jong == "ㅌ":
                sylls[i][2] = ""
                sylls[i + 1][0] = "ㅊ"
                step_1_3_tags.append("구개음화(腭化)")
            elif curr_jong == "ㄾ":
                sylls[i][2] = "ㄹ"
                sylls[i + 1][0] = "ㅊ"
                step_1_3_tags.append("구개음화(腭化)")

    # 2. ㅎ-Aspiration & ㅎ-Deletion (격음화 / ㅎ탈락)
    for i in range(n - 1):
        curr_jong = sylls[i][2]
        next_cho = sylls[i + 1][0]
        if curr_jong in _H_REDUCTION and next_cho in _H_ASPIRATE_MAP:
            sylls[i][2] = _H_REDUCTION[curr_jong]
            sylls[i + 1][0] = _H_ASPIRATE_MAP[next_cho]
            step_1_3_tags.append("격음화(送气化)")
        elif curr_jong in _REV_H_ASPIRATE_MAP and next_cho == "ㅎ":
            new_jong, new_cho = _REV_H_ASPIRATE_MAP[curr_jong]
            sylls[i][2] = new_jong
            sylls[i + 1][0] = new_cho
            step_1_3_tags.append("격음화(送气化)")
        elif curr_jong in _H_REDUCTION and next_cho == "ㅇ":
            sylls[i][2] = _H_REDUCTION[curr_jong]
            step_1_3_tags.append("ㅎ탈락(ㅎ脱落)")
        elif curr_jong in _H_REDUCTION and next_cho == "ㅅ":
            sylls[i][2] = _H_REDUCTION[curr_jong]
            sylls[i + 1][0] = "ㅆ"
            step_1_3_tags.append("경음화(紧音化)")

    # 3. Liaison (연음)
    for i in range(n - 1):
        curr_jong = sylls[i][2]
        next_cho = sylls[i + 1][0]
        if curr_jong != "" and next_cho == "ㅇ":
            if curr_jong == "ㅇ":
                continue
            if curr_jong in _SINGLE_LIAISON_CODAS:
                sylls[i + 1][0] = curr_jong
                sylls[i][2] = ""
                step_1_3_tags.append("연음(连音)")
            elif curr_jong in _DOUBLE_BATCHIM_LIAISON:
                stay, move = _DOUBLE_BATCHIM_LIAISON[curr_jong]
                sylls[i][2] = stay
                sylls[i + 1][0] = move
                step_1_3_tags.append("연음(连音)")

    # 4. Coda Neutralization before Consonants & Word-End (including i == n - 1)
    neutralized_indices: set[int] = set()
    for i in range(n):
        curr_jong = sylls[i][2]
        if curr_jong in _CODA_NEUTRALIZE:
            sylls[i][2] = _CODA_NEUTRALIZE[curr_jong]
            neutralized_indices.add(i)

    # 5. Liquidization (유음화)
    assimilated_coda_indices: set[int] = set()
    for i in range(n - 1):
        curr_jong = sylls[i][2]
        next_cho = sylls[i + 1][0]
        if curr_jong == "ㄴ" and next_cho == "ㄹ":
            sylls[i][2] = "ㄹ"
            sylls[i + 1][0] = "ㄹ"
            assimilated_coda_indices.add(i)
            step_5_7_tags.append("유음화(流音化)")
        elif curr_jong == "ㄹ" and next_cho == "ㄴ":
            sylls[i][2] = "ㄹ"
            sylls[i + 1][0] = "ㄹ"
            step_5_7_tags.append("유음화(流音化)")

    # 6. Nasalization (비음화)
    for i in range(n - 1):
        curr_jong = sylls[i][2]
        next_cho = sylls[i + 1][0]
        if curr_jong in _NASAL_VELAR and next_cho in _NASAL_TRIGGERS:
            sylls[i][2] = "ㅇ"
            assimilated_coda_indices.add(i)
            step_5_7_tags.append("비음화(鼻音化)")
        elif curr_jong in _NASAL_CORONAL and next_cho in _NASAL_TRIGGERS:
            sylls[i][2] = "ㄴ"
            assimilated_coda_indices.add(i)
            step_5_7_tags.append("비음화(鼻音化)")
        elif curr_jong in _NASAL_LABIAL and next_cho in _NASAL_TRIGGERS:
            sylls[i][2] = "ㅁ"
            assimilated_coda_indices.add(i)
            step_5_7_tags.append("비음화(鼻音化)")
        elif curr_jong in ("ㅁ", "ㅇ") and next_cho == "ㄹ":
            sylls[i + 1][0] = "ㄴ"
            step_5_7_tags.append("비음화(鼻音化)")
        elif curr_jong in ("ㄱ", "ㅂ") and next_cho == "ㄹ":
            sylls[i][2] = "ㅇ" if curr_jong == "ㄱ" else "ㅁ"
            sylls[i + 1][0] = "ㄴ"
            assimilated_coda_indices.add(i)
            step_5_7_tags.append("비음화(鼻音化)")

    # Record Step 4 coda neutralization if any neutralized coda was not replaced by assimilation
    has_unassimilated_neutralization = bool(neutralized_indices - assimilated_coda_indices)

    # 7. Post-Coda Tensification (경음화)
    for i in range(n - 1):
        curr_jong = sylls[i][2]
        next_cho = sylls[i + 1][0]
        if curr_jong in ("ㄱ", "ㄷ", "ㅂ") and next_cho in _TENSE_MAP:
            sylls[i + 1][0] = _TENSE_MAP[next_cho]
            step_5_7_tags.append("경음화(紧音化)")

    rules_out.extend(step_1_3_tags)
    if has_unassimilated_neutralization:
        rules_out.append("끝소리규칙(收音归并)")
    rules_out.extend(step_5_7_tags)

    return "".join(compose_syllable(cho, jung, jong) for cho, jung, jong in sylls)


def analyze_phonetics(text: str) -> PhoneticResult:
    """Analyze spoken Korean phonological rules while preserving spaces and punctuation."""
    if not text:
        return PhoneticResult(surface=text, pronounced=text, rules=[])

    out_parts: list[str] = []
    raw_rules: list[str] = []
    current_run: list[list[str]] = []

    def flush_run() -> None:
        if current_run:
            out_parts.append(_apply_eojeol_rules(current_run, raw_rules))
            current_run.clear()

    for ch in text:
        decomposed = decompose_syllable(ch)
        if decomposed is not None:
            current_run.append([decomposed[0], decomposed[1], decomposed[2]])
        else:
            flush_run()
            out_parts.append(ch)
    flush_run()

    dedup_rules = list(dict.fromkeys(raw_rules))
    return PhoneticResult(
        surface=text,
        pronounced="".join(out_parts),
        rules=dedup_rules,
    )
