"""Leakage-safe feature building.

The backtest engine owns a `Panel`: the whole long table in Nixtla format
(unique_id, ds, y, covariates). For a forecast origin it hands models

- `history(origin)`: rows with ds < origin only (target, known-future, actual weather,
  past-only lags);
- `future_exog(origin, h)`: rows for the h steps from origin with **no target**:
  calendar columns derived from the date and config/calendar.yaml, planned events, weather as a
  simulated forecast (archive + noise; in forecast mode the API forecast), past-only columns only
  as lags with k >= h (value at ds - k is always before the origin);
- `actuals(origin, h)`: the targets, used by the engine for metrics only.

Covariate classes:
  known_future : weekend, special_day, period, local_event   (hour/weekday: each model's own time index)
  forecastable : temperature_c, precip_mm
  past_only    : e.g. active_devices, avg_rsrp_dbm, load_pct, dl_mb, ul_mb   (lags >= h only)
  static       : area_type, band, bandwidth_mhz, capacity_mbps, zone_coverage, zone_dl_mbps
No sin/cos Fourier terms are created (project decision).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..core.config import FREQS, season_length
from .calendar import EVENTS, PERIODS, SPECIAL_DAYS, Calendar, load_calendar

KNOWN_FUTURE = ["is_weekend", "special_day", "period", "local_event"]
FORECASTABLE = ["temperature_c", "precip_mm"]
DEFAULT_PAST_ONLY = ["active_devices", "avg_rsrp_dbm"]
STATIC_NUMERIC = ["bandwidth_mhz", "capacity_mbps", "zone_dl_mbps"]
STATIC_CATEGORICAL = ["area_type", "band", "zone_coverage"]
CATEGORY_LEVELS = {"special_day": SPECIAL_DAYS, "period": PERIODS, "local_event": EVENTS}


@dataclass
class CovariateSpec:
    known_future: list[str] = field(default_factory=lambda: list(KNOWN_FUTURE))
    forecastable: list[str] = field(default_factory=lambda: list(FORECASTABLE))
    past_only: list[str] = field(default_factory=lambda: list(DEFAULT_PAST_ONLY))
    past_only_lags: list[int] | None = None   # None -> [h]; every lag must be >= h
    static: list[str] = field(default_factory=lambda: STATIC_NUMERIC + STATIC_CATEGORICAL)

    @classmethod
    def none(cls) -> "CovariateSpec":
        return cls(known_future=[], forecastable=[], past_only=[], static=[])

    @classmethod
    def from_dict(cls, d: dict | None) -> "CovariateSpec":
        if not d:
            return cls()
        base = cls()
        return cls(**{k: d.get(k, getattr(base, k)) for k in base.__dataclass_fields__})

    def lag_columns(self, h: int) -> list[str]:
        return [f"{c}_lag{k}" for c in self.past_only for k in self.lags(h)]

    def lags(self, h: int) -> list[int]:
        lags = self.past_only_lags or [h]
        bad = [k for k in lags if k < h]
        if bad:
            raise ValueError(f"past-only lags {bad} are shorter than the horizon {h}: that would leak")
        return sorted(set(lags))

    def dynamic_columns(self, h: int) -> list[str]:
        """Columns present in both history and future_exog."""
        return list(self.known_future) + list(self.forecastable) + self.lag_columns(h)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


class Panel:
    """Whole long table for one experiment, with leakage-safe slicing by origin."""

    def __init__(self, series: pd.DataFrame, target: str, freq: str, h: int,
                 spec: CovariateSpec | None = None, static: pd.DataFrame | None = None,
                 calendar: Calendar | None = None, extend_steps: int = 0,
                 future_values: pd.DataFrame | None = None, seed: int = 42,
                 simulate_weather: bool = True):
        self.freq = freq
        self.alias, self.step_sec, _ = FREQS[freq]
        self.step = pd.Timedelta(seconds=self.step_sec)
        self.h = h
        self.spec = spec or CovariateSpec()
        self.seed = seed
        self.simulate_weather = simulate_weather
        self.target = target
        cal = calendar or load_calendar()

        df = series.rename(columns={"cell_id": "unique_id", "timestamp": "ds", target: "y"}).copy()
        df["unique_id"] = df["unique_id"].astype(str)
        df["ds"] = pd.to_datetime(df["ds"]).astype("datetime64[ns]")
        df = df.sort_values(["unique_id", "ds"]).reset_index(drop=True)
        self.last_observed = df["ds"].max()
        if extend_steps > 0:
            df = self._extend(df, extend_steps, future_values)
        # known-future calendar columns: always from the calendar file, never from the target
        df["is_weekend"] = cal.is_weekend(df["ds"]).astype(np.int8)
        df["special_day"] = pd.Categorical(cal.special_day(df["ds"]), categories=SPECIAL_DAYS)
        df["period"] = pd.Categorical(cal.period(df["ds"]), categories=PERIODS)
        if "local_event" in df.columns:
            df["local_event"] = pd.Categorical(df["local_event"].astype(str).replace({"nan": "none"}),
                                               categories=EVENTS)
        else:
            df["local_event"] = pd.Categorical(np.repeat("none", len(df)), categories=EVENTS)
        # past-only columns become lags (shift within each series by k steps)
        g = df.groupby("unique_id", sort=False)
        for c in self.spec.past_only:
            if c not in df.columns:
                continue
            for k in self.spec.lags(h):
                df[f"{c}_lag{k}"] = g[c].shift(k).astype("float32")
        self.spec.past_only = [c for c in self.spec.past_only if c in series.columns]
        self.spec.forecastable = [c for c in self.spec.forecastable if c in df.columns]
        keep = ["unique_id", "ds", "y"] + self.spec.dynamic_columns(h)
        self.df = df[[c for c in dict.fromkeys(keep) if c in df.columns]].reset_index(drop=True)
        self.uids = sorted(self.df["unique_id"].unique())
        self.static = self._static(static)

    # ------------------------------------------------------------------ construction helpers
    def _extend(self, df: pd.DataFrame, n: int, future_values: pd.DataFrame | None) -> pd.DataFrame:
        last = df["ds"].max()
        fut = pd.date_range(last + pd.Timedelta(seconds=FREQS[self.freq][1]), periods=n, freq=self.alias)
        ext = pd.MultiIndex.from_product([sorted(df["unique_id"].unique()), fut], names=["unique_id", "ds"]).to_frame(index=False)
        if future_values is not None:
            fv = future_values.copy()
            fv["unique_id"] = fv["unique_id"].astype(str)
            ext = ext.merge(fv, on=["unique_id", "ds"], how="left")
        for c in df.columns:
            if c not in ext.columns:
                ext[c] = np.nan if pd.api.types.is_numeric_dtype(df[c]) else "none"
        for c in df.columns:
            if isinstance(df[c].dtype, pd.CategoricalDtype):
                df[c] = df[c].astype(str)
        return pd.concat([df, ext[df.columns]], ignore_index=True).sort_values(["unique_id", "ds"]).reset_index(drop=True)

    def _static(self, static: pd.DataFrame | None) -> pd.DataFrame | None:
        if static is None or not self.spec.static:
            return None
        s = static.rename(columns={"cell_id": "unique_id"}).copy()
        s["unique_id"] = s["unique_id"].astype(str)
        cols = [c for c in self.spec.static if c in s.columns]
        self.spec.static = cols
        s = s[["unique_id"] + cols].set_index("unique_id").reindex(self.uids).reset_index()
        for c in cols:
            if c in STATIC_CATEGORICAL or not pd.api.types.is_numeric_dtype(s[c]):
                s[c] = s[c].astype(str).astype("category")
        return s

    # ------------------------------------------------------------------ slicing
    def origins(self, start, end, step_steps: int) -> list[pd.Timestamp]:
        """Origins from start to end (inclusive) every step_steps; each origin needs h actual steps."""
        out, t = [], pd.Timestamp(start)
        end = pd.Timestamp(end)
        while t <= end:
            out.append(t)
            t += self.step * step_steps
        return out

    def history(self, origin, window_steps: int | None = None) -> pd.DataFrame:
        origin = pd.Timestamp(origin)
        m = self.df["ds"] < origin
        if window_steps:
            m &= self.df["ds"] >= origin - self.step * window_steps
        return self.df.loc[m].reset_index(drop=True)

    def future_index(self, origin) -> pd.DatetimeIndex:
        return pd.date_range(pd.Timestamp(origin), periods=self.h, freq=self.alias)

    def future_exog(self, origin, uids: list[str] | None = None) -> pd.DataFrame:
        """Inputs for ds in [origin, origin + h): no target, weather as a forecast."""
        origin = pd.Timestamp(origin)
        end = origin + self.step * self.h
        m = (self.df["ds"] >= origin) & (self.df["ds"] < end)
        if uids is not None:
            m &= self.df["unique_id"].isin(uids)
        fut = self.df.loc[m].drop(columns=["y"]).reset_index(drop=True)
        if self.simulate_weather and self.spec.forecastable:
            rng = np.random.default_rng([self.seed, int(origin.value // 10**9) % (2**31)])
            t = fut["temperature_c"].to_numpy() if "temperature_c" in fut else np.zeros(len(fut))
            p = fut["precip_mm"].to_numpy() if "precip_mm" in fut else np.zeros(len(fut))
            from .weather import simulate_forecast
            t2, p2 = simulate_forecast(t, p, rng)
            if "temperature_c" in fut:
                fut["temperature_c"] = t2
            if "precip_mm" in fut:
                fut["precip_mm"] = p2
        return fut

    def actuals(self, origin) -> pd.DataFrame:
        origin = pd.Timestamp(origin)
        end = origin + self.step * self.h
        m = (self.df["ds"] >= origin) & (self.df["ds"] < end)
        return self.df.loc[m, ["unique_id", "ds", "y"]].reset_index(drop=True)


# ---------------------------------------------------------------------- encoders used by adapters

def one_hot(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """One-hot encode categorical columns with fixed levels (same columns in history and future)."""
    out = df.copy()
    for c in columns:
        if c not in out.columns:
            continue
        levels = CATEGORY_LEVELS.get(c) or list(pd.Categorical(out[c]).categories)
        vals = out[c].astype(str).to_numpy()
        for lv in levels[1:]:  # first level is the reference
            out[f"{c}_{lv}"] = (vals == lv).astype(np.float32)
        out = out.drop(columns=c)
    return out


def numeric_exog(df: pd.DataFrame, spec: CovariateSpec, h: int) -> pd.DataFrame:
    """unique_id, ds (+y) and every dynamic covariate as float (categoricals one-hot)."""
    cols = [c for c in spec.dynamic_columns(h) if c in df.columns]
    base = [c for c in ("unique_id", "ds", "y") if c in df.columns]
    out = one_hot(df[base + cols], [c for c in cols if c in CATEGORY_LEVELS])
    for c in out.columns:
        if c not in base:
            out[c] = out[c].astype("float32")
    return out


def fill_missing(df: pd.DataFrame, method: str, freq: str, cols=("y",)) -> pd.DataFrame:
    """Missing-data handling for training history: none | linear | seasonal (one week back)."""
    if method == "none":
        return df
    out = df.copy()
    m = season_length(freq, "weekly")
    for c in cols:
        if c not in out.columns or not out[c].isna().any():
            continue
        g = out.groupby("unique_id", sort=False)[c]
        if method == "seasonal":
            filled = out[c].copy()
            for k in (m, 2 * m, -m):  # last week, two weeks back, then next week (still inside history)
                filled = filled.fillna(g.shift(k))
            out[c] = filled
        out[c] = out.groupby("unique_id", sort=False)[c].transform(
            lambda s: s.interpolate(limit_direction="both"))
        out[c] = out[c].fillna(0.0)
    return out


def seasonal_naive_scale(history: pd.DataFrame, m: int, window_steps: int | None = None) -> pd.Series:
    """In-sample MAE of the seasonal-naive (lag m) per series, for MASE."""
    h = history if window_steps is None else history.groupby("unique_id", sort=False).tail(window_steps + m)
    d = (h["y"] - h.groupby("unique_id", sort=False)["y"].shift(m)).abs()
    return d.groupby(h["unique_id"], sort=False).mean()
