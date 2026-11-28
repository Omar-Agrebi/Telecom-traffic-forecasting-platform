"""Tunisian calendar from config/calendar.yaml: special_day, period and weekend for any date.

Used both for history (where the dataset already carries the flags) and for the future
(forecast horizon), so the calendar is a known-future covariate.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from ..core.config import settings

SPECIAL_DAYS = ["none", "holiday", "eid"]  # increasing specificity: eid > holiday > none
PERIODS = ["normal", "school_break", "summer", "ramadan"]  # increasing priority
EVENTS = ["none", "match", "concert", "festival", "other"]
WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _to_date(x) -> dt.date:
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    return dt.date.fromisoformat(str(x))


@dataclass
class Calendar:
    weekend: list[int]                       # weekday numbers (Mon=0)
    special: dict[dt.date, str]              # date -> holiday | eid
    periods: list[tuple[str, dt.date, dt.date]]  # (name, first, last) inclusive

    def special_day(self, ts) -> np.ndarray:
        d = pd.DatetimeIndex(pd.to_datetime(ts)).normalize()
        lookup = pd.Series({pd.Timestamp(k): v for k, v in self.special.items()}, dtype=object)
        out = pd.Series(d).map(lookup).fillna("none")
        return out.to_numpy(dtype=object)

    def period(self, ts) -> np.ndarray:
        d = pd.DatetimeIndex(pd.to_datetime(ts)).normalize()
        rank = np.zeros(len(d), dtype=np.int8)
        for name, a, b in self.periods:
            r = PERIODS.index(name)
            m = (d >= pd.Timestamp(a)) & (d <= pd.Timestamp(b))
            rank = np.where(m & (r > rank), r, rank)
        return np.asarray(PERIODS, dtype=object)[rank]

    def is_weekend(self, ts) -> np.ndarray:
        return np.isin(pd.DatetimeIndex(pd.to_datetime(ts)).day_of_week, self.weekend)

    def to_dict(self) -> dict:
        return {
            "weekend": [WEEKDAY_NAMES[i] for i in self.weekend],
            "special_days": sorted(({"date": k.isoformat(), "kind": v} for k, v in self.special.items()),
                                   key=lambda r: r["date"]),
            "periods": [{"period": n, "start": a.isoformat(), "end": b.isoformat()} for n, a, b in self.periods],
        }


def parse_calendar(text: str) -> Calendar:
    raw = yaml.safe_load(text) or {}
    weekend = [WEEKDAY_NAMES.index(str(w).capitalize()) for w in raw.get("weekend", ["Saturday", "Sunday"])]
    special: dict[dt.date, str] = {}
    sd = raw.get("special_days", {}) or {}
    # holiday first, then eid overrides (a day that is both is eid)
    for kind in ("holiday", "eid"):
        for d in sd.get(kind, []) or []:
            special[_to_date(d)] = kind
    for kind in sd:
        if kind not in ("holiday", "eid"):
            raise ValueError(f"unknown special_day kind in calendar: {kind}")
    periods = []
    for name, ranges in (raw.get("periods", {}) or {}).items():
        if name not in PERIODS:
            raise ValueError(f"unknown period in calendar: {name}")
        for a, b in ranges or []:
            a, b = _to_date(a), _to_date(b)
            if b < a:
                raise ValueError(f"period {name} ends before it starts: {a}..{b}")
            periods.append((name, a, b))
    return Calendar(weekend=weekend, special=special, periods=periods)


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> Calendar:
    return parse_calendar(Path(path).read_text(encoding="utf-8"))


def load_calendar(path: Path | None = None) -> Calendar:
    p = Path(path or settings.calendar_file)
    if not p.exists():
        raise FileNotFoundError(f"calendar file not found: {p}")
    return _load(str(p), p.stat().st_mtime)
