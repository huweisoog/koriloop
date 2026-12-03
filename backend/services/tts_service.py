"""Cached Korean neural TTS service powered by edge-tts."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from uuid import uuid4

from backend.korean_phonetics import analyze_phonetics
from backend.schemas import TtsResponse

SUPPORTED_VOICES: tuple[str, ...] = (
    "ko-KR-SunHiNeural",
    "ko-KR-InJoonNeural",
    "ko-KR-HyunsuMultilingualNeural",
)

_RATE_EXACT_MAP: dict[str, tuple[str, str]] = {
    "0.8": ("-20%", "0.8x"),
    "0.80": ("-20%", "0.8x"),
    "0.8x": ("-20%", "0.8x"),
    "0.85": ("-15%", "0.85x"),
    "0.85x": ("-15%", "0.85x"),
    "0.9": ("-10%", "0.9x"),
    "0.90": ("-10%", "0.9x"),
    "0.9x": ("-10%", "0.9x"),
    "1": ("+0%", "1.0x"),
    "1.0": ("+0%", "1.0x"),
    "1.0x": ("+0%", "1.0x"),
    "1.1": ("+10%", "1.1x"),
    "1.10": ("+10%", "1.1x"),
    "1.1x": ("+10%", "1.1x"),
}


def _parse_rate_pair(rate: str | float | int | None) -> tuple[str, str]:
    """Return (edge_tts_percent_str, canonical_label) for a playback rate."""
    if rate is None:
        return ("+0%", "1.0x")

    raw = str(rate).strip()
    if not raw:
        return ("+0%", "1.0x")

    lowered = raw.lower()
    if lowered in _RATE_EXACT_MAP:
        return _RATE_EXACT_MAP[lowered]

    if lowered.endswith("%"):
        try:
            pct = int(round(float(lowered[:-1])))
        except ValueError as exc:
            raise ValueError(f"Unsupported TTS rate: {rate!r}") from exc
        pct = max(-50, min(100, pct))
        factor = 1.0 + pct / 100.0
        label = f"{factor:.1f}x" if round(factor, 1) == factor else f"{factor:g}x"
        return (f"{pct:+d}%", label)

    numeric_str = lowered[:-1] if lowered.endswith("x") else lowered
    try:
        factor = float(numeric_str)
    except ValueError as exc:
        raise ValueError(f"Unsupported TTS rate: {rate!r}") from exc

    pct = int(round((factor - 1.0) * 100))
    pct = max(-50, min(100, pct))
    norm_factor = 1.0 + pct / 100.0
    label = f"{norm_factor:.1f}x" if round(norm_factor, 1) == round(norm_factor, 2) else f"{norm_factor:g}x"
    return (f"{pct:+d}%", label)


def normalize_rate(rate: str | float | int | None) -> str:
    """Convert rates like '0.85x', 0.85, or '1.0x' into edge-tts percent syntax ('-15%', '+0%')."""
    rate_percent, _ = _parse_rate_pair(rate)
    return rate_percent


def normalize_rate_label(rate: str | float | int | None) -> str:
    """Return canonical rate label such as '0.85x' or '1.0x'."""
    _, rate_label = _parse_rate_pair(rate)
    return rate_label


class TtsService:
    """Local SHA-256 cached Korean neural TTS synthesizer using edge-tts."""

    def __init__(
        self,
        cache_dir: Path,
        default_voice: str = "ko-KR-SunHiNeural",
        default_rate: str = "1.0x",
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.default_voice = (default_voice or "ko-KR-SunHiNeural").strip()
        self.default_rate = normalize_rate_label(default_rate or "1.0x")

    def configure(
        self,
        default_voice: str | None = None,
        default_rate: str | None = None,
    ) -> None:
        """Update runtime default voice and playback rate."""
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
        """Synthesize or serve cached Korean neural speech alongside phonetic analysis."""
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("TTS text must not be empty.")

        eff_voice = (voice or self.default_voice or "ko-KR-SunHiNeural").strip()
        eff_rate_input = rate if (rate is not None and str(rate).strip() != "") else self.default_rate
        rate_percent, rate_label = _parse_rate_pair(eff_rate_input)

        cache_key = hashlib.sha256(
            f"{clean_text}|{eff_voice}|{rate_label}".encode("utf-8")
        ).hexdigest()

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        target_path = self.cache_dir / f"{cache_key}.mp3"

        if target_path.exists() and target_path.stat().st_size > 0:
            cache_hit = True
        else:
            cache_hit = False
            tmp_path = self.cache_dir / f".{cache_key}.{uuid4().hex}.tmp.mp3"
            try:
                import edge_tts

                communicate = edge_tts.Communicate(
                    clean_text,
                    voice=eff_voice,
                    rate=rate_percent,
                )
                await communicate.save(str(tmp_path))
                if not tmp_path.exists() or tmp_path.stat().st_size == 0:
                    raise RuntimeError("edge-tts produced empty audio output.")
                os.replace(tmp_path, target_path)
            except Exception:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
                raise

        phonetics = analyze_phonetics(clean_text)
        return TtsResponse(
            audio_url=f"/api/audio/tts/{cache_key}.mp3",
            cache_hit=cache_hit,
            voice=eff_voice,
            rate=rate_label,
            phonetics=phonetics,
        )
