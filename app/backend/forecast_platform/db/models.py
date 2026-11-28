"""SQLModel tables. Large results live in Parquet under storage/; the DB keeps metadata and summaries."""
from __future__ import annotations

import datetime as dt
import json
from typing import Optional

from sqlmodel import Field, SQLModel


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Dataset(SQLModel, table=True):
    id: str = Field(primary_key=True)
    name: str = ""
    kind: str = ""            # builtin | upload
    status: str = "ready"     # pending | ready | invalid
    n_series: int = 0
    start: Optional[str] = None
    end: Optional[str] = None
    base_freq: Optional[str] = None
    created: Optional[str] = None


class Experiment(SQLModel, table=True):
    id: str = Field(primary_key=True)
    name: str = ""
    dataset_id: str = Field(index=True)
    status: str = Field(default="queued", index=True)  # queued|running|done|failed|cancelled
    config: str = "{}"          # JSON text (ExperimentConfig.to_dict())
    created: str = Field(default_factory=now)
    started: Optional[str] = None
    finished: Optional[str] = None
    runtime_sec: Optional[float] = None
    best_model: Optional[str] = None
    summary: Optional[str] = None   # JSON text (summary.json)
    error: Optional[str] = None
    cancel_requested: bool = False
    progress: str = "{}"        # JSON text: per-variant status, folds_done / n_folds
    log: str = ""               # tail of the run log


class Forecast(SQLModel, table=True):
    id: str = Field(primary_key=True)
    model: str = ""
    dataset_id: str = ""
    status: str = Field(default="queued", index=True)
    config: str = "{}"
    created: str = Field(default_factory=now)
    started: Optional[str] = None
    finished: Optional[str] = None
    summary: Optional[str] = None
    error: Optional[str] = None
    cancel_requested: bool = False
    log: str = ""


def jloads(s: str | None, default=None):
    if not s:
        return {} if default is None else default
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        return {} if default is None else default


def jdumps(o) -> str:
    return json.dumps(o, default=str)
