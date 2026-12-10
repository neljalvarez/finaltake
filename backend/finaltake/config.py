"""Runtime configuration, read from environment variables.

Every value has a safe local default so `uvicorn finaltake.api:app` works
with no setup. See README.md for the full list.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _env_list(name: str, default: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


@dataclass
class Settings:
    # Where projects (uploads, intermediate audio, exports) live. Never inside the repo.
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("FINALTAKE_DATA_DIR", Path.home() / ".finaltake" / "data"))
    )
    max_upload_mb: int = field(default_factory=lambda: _env_int("FINALTAKE_MAX_UPLOAD_MB", 500))
    max_duration_s: int = field(default_factory=lambda: _env_int("FINALTAKE_MAX_DURATION_S", 3 * 3600))
    # Projects older than this are deleted automatically (0 disables).
    retention_hours: int = field(default_factory=lambda: _env_int("FINALTAKE_RETENTION_HOURS", 72))
    # "auto" tries faster-whisper, then pocketsphinx. Or force "faster-whisper" / "pocketsphinx".
    engine: str = field(default_factory=lambda: os.environ.get("FINALTAKE_ENGINE", "auto"))
    whisper_model: str = field(default_factory=lambda: os.environ.get("FINALTAKE_WHISPER_MODEL", "small.en"))
    whisper_device: str = field(default_factory=lambda: os.environ.get("FINALTAKE_WHISPER_DEVICE", "auto"))
    whisper_compute_type: str = field(
        default_factory=lambda: os.environ.get("FINALTAKE_WHISPER_COMPUTE_TYPE", "default")
    )
    # "en" by default; "auto" enables language detection (use a multilingual model, e.g. "small").
    language: str = field(default_factory=lambda: os.environ.get("FINALTAKE_LANGUAGE", "en"))
    cors_origins: list[str] = field(
        default_factory=lambda: _env_list("FINALTAKE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    )
    # Simple per-IP rate limit for uploads (per hour). 0 disables. Useful for public deployments.
    uploads_per_hour: int = field(default_factory=lambda: _env_int("FINALTAKE_UPLOADS_PER_HOUR", 0))
    max_concurrent_jobs: int = field(default_factory=lambda: _env_int("FINALTAKE_MAX_JOBS", 1))
    # Optional directory with the built frontend to serve from the same origin.
    static_dir: str | None = field(default_factory=lambda: os.environ.get("FINALTAKE_STATIC_DIR"))

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


settings = Settings()
