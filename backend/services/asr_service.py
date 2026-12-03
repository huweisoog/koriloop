"""Lazy-loaded CPU faster-whisper ASR service with WAV validation and mirror toggle."""

from __future__ import annotations

import asyncio
from datetime import date
import io
import os
from pathlib import Path
import sys
import threading
from typing import Any
from uuid import uuid4
import wave

from backend.schemas import AsrEngine, AsrResponse

DEFAULT_HF_ENDPOINT = "https://huggingface.co"


class AsrService:
    """Korean speech recognition and WAV recording storage service."""

    def __init__(
        self,
        recordings_dir: Path,
        model_size: str = "small",
        hf_endpoint: str = "",
    ) -> None:
        self.recordings_dir = Path(recordings_dir)
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        self.model_size = (model_size or "small").strip()
        self.hf_endpoint = (hf_endpoint or "").strip()
        self._model: Any = None
        self._loaded_model_size: str | None = None
        self._lock = threading.Lock()

    @property
    def is_model_loaded(self) -> bool:
        return self._model is not None

    def _apply_hf_endpoint(self) -> None:
        endpoint = self.hf_endpoint.strip().rstrip("/")
        if endpoint:
            os.environ["HF_ENDPOINT"] = endpoint
            target_endpoint = endpoint
        else:
            os.environ.pop("HF_ENDPOINT", None)
            target_endpoint = DEFAULT_HF_ENDPOINT

        constants_mod = sys.modules.get("huggingface_hub.constants")
        if constants_mod is None:
            hub_mod = sys.modules.get("huggingface_hub")
            if hub_mod is not None:
                constants_mod = getattr(hub_mod, "constants", None)
        if constants_mod is not None:
            setattr(constants_mod, "ENDPOINT", target_endpoint)

    def configure(
        self,
        model_size: str | None = None,
        hf_endpoint: str | None = None,
    ) -> None:
        """Update Whisper model size and HuggingFace mirror endpoint at runtime."""
        with self._lock:
            if model_size is not None and model_size.strip():
                next_size = model_size.strip()
                if next_size != self.model_size:
                    self.model_size = next_size
                    self._model = None
                    self._loaded_model_size = None
            if hf_endpoint is not None:
                self.hf_endpoint = hf_endpoint.strip()
                self._apply_hf_endpoint()

    def _ensure_model(self) -> Any:
        """Lazily load faster-whisper WhisperModel on CPU (int8) under a lock."""
        with self._lock:
            self._apply_hf_endpoint()
            if self._model is not None and self._loaded_model_size == self.model_size:
                return self._model

            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
            )
            self._loaded_model_size = self.model_size
            return self._model

    def _save_wav_bytes_internal(
        self,
        wav_bytes: bytes,
        target_date: str | None = None,
    ) -> tuple[Path, str, float]:
        if not wav_bytes:
            raise ValueError("Empty WAV audio bytes.")

        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                nframes = wf.getnframes()
                framerate = wf.getframerate()
                nchannels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
        except (wave.Error, EOFError) as exc:
            raise ValueError(f"Invalid WAV audio payload: {exc}") from exc

        if framerate <= 0 or nchannels <= 0 or sampwidth <= 0 or nframes <= 0:
            raise ValueError("Invalid WAV header: missing audio frames or invalid parameters.")

        duration_sec = round(nframes / float(framerate), 3)
        date_folder = (target_date or date.today().isoformat())[:10]
        target_dir = self.recordings_dir / date_folder
        target_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid4().hex}.wav"
        abs_path = target_dir / filename
        abs_path.write_bytes(wav_bytes)

        audio_url = f"/api/audio/recordings/{date_folder}/{filename}"
        return abs_path, audio_url, duration_sec

    def save_wav_bytes(
        self,
        wav_bytes: bytes,
        target_date: str | None = None,
    ) -> tuple[str, str, float]:
        """Validate WAV bytes via stdlib wave, persist to disk, and return (audio_url, audio_url, duration_sec)."""
        _, audio_url, duration_sec = self._save_wav_bytes_internal(
            wav_bytes,
            target_date=target_date,
        )
        return audio_url, audio_url, duration_sec

    def transcribe_sync(
        self,
        wav_bytes: bytes | None = None,
        engine: AsrEngine = "faster_whisper",
        initial_prompt: str = "",
        transcript_override: str | None = None,
        target_date: str | None = None,
    ) -> AsrResponse:
        """Persist optional WAV recording and run requested ASR engine or fallback."""
        abs_wav_path: Path | None = None
        audio_url: str | None = None
        audio_path: str | None = None
        duration_sec = 0.0

        if wav_bytes is not None and len(wav_bytes) > 0:
            abs_wav_path, audio_url, duration_sec = self._save_wav_bytes_internal(
                wav_bytes,
                target_date=target_date,
            )
            audio_path = audio_url

        override = (transcript_override or "").strip()

        if engine in ("web_speech", "manual"):
            return AsrResponse(
                text=override,
                audio_url=audio_url,
                audio_path=audio_path,
                duration_sec=duration_sec,
                engine=engine,
                warning=None,
            )

        if abs_wav_path is None:
            if override:
                return AsrResponse(
                    text=override,
                    audio_url=None,
                    audio_path=None,
                    duration_sec=0.0,
                    engine="manual",
                    warning="No WAV audio uploaded; used manual transcript.",
                )
            raise ValueError("WAV audio or transcript is required for ASR.")

        try:
            model = self._ensure_model()
            prompt_arg = initial_prompt.strip() or None
            segments, info = model.transcribe(
                str(abs_wav_path),
                language="ko",
                vad_filter=True,
                initial_prompt=prompt_arg,
            )
            text = " ".join(
                seg.text.strip()
                for seg in segments
                if getattr(seg, "text", None) and seg.text.strip()
            ).strip()
            if duration_sec <= 0.0 and info is not None:
                info_dur = getattr(info, "duration", 0.0)
                if info_dur:
                    duration_sec = round(float(info_dur), 3)
            return AsrResponse(
                text=text,
                audio_url=audio_url,
                audio_path=audio_path,
                duration_sec=duration_sec,
                engine="faster_whisper",
                warning=None,
            )
        except Exception as exc:
            return AsrResponse(
                text=override,
                audio_url=audio_url,
                audio_path=audio_path,
                duration_sec=duration_sec,
                engine="manual",
                warning=f"faster_whisper unavailable, switched to manual fallback: {exc}",
            )

    async def transcribe(
        self,
        wav_bytes: bytes | None = None,
        engine: AsrEngine = "faster_whisper",
        initial_prompt: str = "",
        transcript_override: str | None = None,
        target_date: str | None = None,
    ) -> AsrResponse:
        """Async wrapper running blocking WAV I/O and Whisper inference in a worker thread."""
        return await asyncio.to_thread(
            self.transcribe_sync,
            wav_bytes,
            engine,
            initial_prompt,
            transcript_override,
            target_date,
        )

    def warmup(self) -> dict[str, Any]:
        """Download/load the configured faster-whisper model on CPU and report status."""
        try:
            self._ensure_model()
            return {
                "ok": True,
                "model": self.model_size,
                "hf_endpoint": self.hf_endpoint,
                "detail": f"Model '{self.model_size}' loaded on CPU (int8).",
            }
        except Exception as exc:
            return {
                "ok": False,
                "model": self.model_size,
                "hf_endpoint": self.hf_endpoint,
                "detail": str(exc),
            }
