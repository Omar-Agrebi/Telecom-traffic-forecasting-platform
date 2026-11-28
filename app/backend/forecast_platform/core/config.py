"""Paths and settings. Override any setting with an environment variable prefixed FP_."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# app/backend/forecast_platform/core/config.py -> project root is 4 levels up
PROJECT_ROOT = Path(os.environ.get("FP_PROJECT_ROOT", Path(__file__).resolve().parents[4]))


def _env(name: str, default):
    v = os.environ.get("FP_" + name)
    if v is None:
        return default
    return type(default)(v)


@dataclass
class Settings:
    project_root: Path = PROJECT_ROOT
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data")
    calendar_file: Path = field(default_factory=lambda: PROJECT_ROOT / "config" / "calendar.yaml")
    storage_dir: Path = field(default_factory=lambda: Path(_env("STORAGE_DIR", str(PROJECT_ROOT / "storage"))))
    upload_limit_mb: int = field(default_factory=lambda: _env("UPLOAD_LIMIT_MB", 500))
    n_jobs: int = field(default_factory=lambda: _env("N_JOBS", max(1, (os.cpu_count() or 2) - 1)))
    seed: int = field(default_factory=lambda: _env("SEED", 42))
    worker_poll_sec: float = field(default_factory=lambda: _env("WORKER_POLL_SEC", 2.0))

    @property
    def db_path(self) -> Path:
        return self.storage_dir / "app.db"

    @property
    def datasets_dir(self) -> Path:
        return self.storage_dir / "datasets"

    @property
    def experiments_dir(self) -> Path:
        return self.storage_dir / "experiments"

    @property
    def forecasts_dir(self) -> Path:
        return self.storage_dir / "forecasts"

    @property
    def cache_dir(self) -> Path:
        return self.storage_dir / "cache"

    def ensure_dirs(self) -> None:
        for p in (self.storage_dir, self.datasets_dir, self.experiments_dir, self.forecasts_dir, self.cache_dir):
            p.mkdir(parents=True, exist_ok=True)


settings = Settings()

# frequencies the platform supports: key -> (pandas alias, seconds per step, steps per day)
FREQS = {
    "15min": ("15min", 900, 96),
    "h": ("h", 3600, 24),
    "D": ("D", 86400, 1),
}


def season_length(freq: str, kind: str = "weekly") -> int:
    """Seasonal period in steps. weekly at daily freq = 7; daily at daily freq is undefined (1)."""
    per_day = FREQS[freq][2]
    return per_day * 7 if kind == "weekly" else max(per_day, 1)


def step_seconds(freq: str) -> int:
    return FREQS[freq][1]
