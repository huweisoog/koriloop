"""Runtime configuration for KoriLoop."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

AsrEngine = Literal["faster_whisper", "web_speech", "manual"]
_VALID_ASR_ENGINES: tuple[str, ...] = ("faster_whisper", "web_speech", "manual")


def _default_project_root() -> Path:
    return Path(__file__).resolve().parent.parent


@dataclass
class AppConfig:
    """Application configuration with isolated path overrides for tests."""

    project_root: Path = field(default_factory=_default_project_root)
    data_dir: Path | None = None
    db_path: Path | None = None
    tts_cache_dir: Path | None = None
    recordings_dir: Path | None = None
    frontend_dir: Path | None = None
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    asr_engine: AsrEngine = "faster_whisper"
    whisper_model: str = "small"
    hf_endpoint: str = ""
    tts_voice: str = "ko-KR-SunHiNeural"
    tts_rate: str = "1.0x"
    host: str = "127.0.0.1"
    port: int = 8765
    access_token: str = ""

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root)
        if self.data_dir is None:
            self.data_dir = self.project_root / "data"
        else:
            self.data_dir = Path(self.data_dir)

        if self.db_path is None:
            self.db_path = self.data_dir / "koriloop.db"
        else:
            self.db_path = Path(self.db_path)

        if self.tts_cache_dir is None:
            self.tts_cache_dir = self.data_dir / "tts_cache"
        else:
            self.tts_cache_dir = Path(self.tts_cache_dir)

        if self.recordings_dir is None:
            self.recordings_dir = self.data_dir / "recordings"
        else:
            self.recordings_dir = Path(self.recordings_dir)

        if self.frontend_dir is None:
            self.frontend_dir = self.project_root / "frontend"
        else:
            self.frontend_dir = Path(self.frontend_dir)

        if self.asr_engine not in _VALID_ASR_ENGINES:
            self.asr_engine = "faster_whisper"


def ensure_data_dirs(config: AppConfig) -> None:
    """Create runtime data, cache, and recording directories if missing."""
    assert config.data_dir is not None
    assert config.tts_cache_dir is not None
    assert config.recordings_dir is not None
    assert config.db_path is not None

    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.tts_cache_dir.mkdir(parents=True, exist_ok=True)
    config.recordings_dir.mkdir(parents=True, exist_ok=True)
    if str(config.db_path) != ":memory:":
        config.db_path.parent.mkdir(parents=True, exist_ok=True)


def get_config() -> AppConfig:
    """Build AppConfig from current environment variables."""
    project_root = _default_project_root()

    data_dir_env = os.getenv("KORILOOP_DATA_DIR", "").strip()
    data_dir = Path(data_dir_env) if data_dir_env else project_root / "data"

    db_path_env = os.getenv("KORILOOP_DB_PATH", "").strip()
    db_path = Path(db_path_env) if db_path_env else data_dir / "koriloop.db"

    asr_raw = os.getenv("ASR_ENGINE", "faster_whisper").strip() or "faster_whisper"
    asr_engine: AsrEngine = asr_raw if asr_raw in _VALID_ASR_ENGINES else "faster_whisper"  # type: ignore[assignment]

    port_raw = os.getenv("PORT", "8765").strip() or "8765"
    try:
        port = int(port_raw)
    except ValueError:
        port = 8765

    return AppConfig(
        project_root=project_root,
        data_dir=data_dir,
        db_path=db_path,
        tts_cache_dir=data_dir / "tts_cache",
        recordings_dir=data_dir / "recordings",
        frontend_dir=project_root / "frontend",
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY", "").strip(),
        deepseek_base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
        or "https://api.deepseek.com",
        deepseek_model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat",
        asr_engine=asr_engine,
        whisper_model=os.getenv("WHISPER_MODEL", "small").strip() or "small",
        hf_endpoint=os.getenv("HF_ENDPOINT", "").strip(),
        tts_voice=os.getenv("TTS_VOICE", "ko-KR-SunHiNeural").strip() or "ko-KR-SunHiNeural",
        tts_rate=os.getenv("TTS_RATE", "1.0x").strip() or "1.0x",
        host=os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=port,
        access_token=os.getenv("KORILOOP_ACCESS_TOKEN", "").strip(),
    )
