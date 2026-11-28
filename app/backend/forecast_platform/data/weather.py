"""Weather covariates: Open-Meteo forecast API (cached), simulated forecasts and fallbacks.

- Backtests: archive values (already in the dataset) plus forecast-like noise
  (temperature + N(0, 1.5 deg C), precipitation x lognormal(0, 0.5)).
- Forecast mode: if the forecast window is inside the Open-Meteo forecast range (about 92 days
  back to 15 days ahead of today), the forecast API is called per ~5 km grid point; otherwise the
  archive (if covered by the data) plus noise is used and labelled "simulated weather forecast";
  if both fail, seasonal averages (month x hour) from the history.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json

import numpy as np
import pandas as pd
import requests

from ..core.config import settings

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
GRID_DEG = 0.045  # ~5 km
TEMP_NOISE_SD = 1.5
PRECIP_NOISE_SIGMA = 0.5
PAST_DAYS_LIMIT = 92
FUTURE_DAYS_LIMIT = 15


def simulate_forecast(temp: np.ndarray, precip: np.ndarray, rng: np.random.Generator):
    """Forecast-like noise around actual values (used for backtest horizons)."""
    t = np.asarray(temp, dtype=float) + rng.normal(0.0, TEMP_NOISE_SD, size=len(temp))
    p = np.asarray(precip, dtype=float) * rng.lognormal(0.0, PRECIP_NOISE_SIGMA, size=len(precip))
    return t.astype("float32"), p.astype("float32")


def grid_point(lat: float, lon: float) -> tuple[float, float]:
    return round(round(lat / GRID_DEG) * GRID_DEG, 3), round(round(lon / GRID_DEG) * GRID_DEG, 3)


def in_forecast_range(start: dt.date, end: dt.date, today: dt.date | None = None) -> bool:
    today = today or dt.date.today()
    return start >= today - dt.timedelta(days=PAST_DAYS_LIMIT) and end <= today + dt.timedelta(days=FUTURE_DAYS_LIMIT)


def _cache_path(url: str, params: dict):
    key = hashlib.sha1((url + json.dumps(params, sort_keys=True)).encode()).hexdigest()[:16]
    d = settings.cache_dir / "weather"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{params.get('latitude')}_{params.get('longitude')}_{params.get('start_date')}_{params.get('end_date')}_{key}.json"


def fetch_hourly(lat: float, lon: float, start: dt.date, end: dt.date, url: str = FORECAST_URL,
                 timeout: float = 20.0) -> pd.DataFrame:
    """Hourly temperature_2m and precipitation in Tunisia local time. Every response is cached."""
    params = {"latitude": lat, "longitude": lon, "start_date": start.isoformat(), "end_date": end.isoformat(),
              "hourly": "temperature_2m,precipitation", "timezone": "Africa/Tunis"}
    cp = _cache_path(url, params)
    if cp.exists():
        js = json.loads(cp.read_text(encoding="utf-8"))
    else:
        r = requests.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        js = r.json()
        js["_fetched"] = dt.datetime.now().isoformat(timespec="seconds")
        cp.write_text(json.dumps(js), encoding="utf-8")
    h = js["hourly"]
    return pd.DataFrame({"ds": pd.to_datetime(h["time"]),
                         "temperature_c": pd.to_numeric(pd.Series(h["temperature_2m"]), errors="coerce"),
                         "precip_mm": pd.to_numeric(pd.Series(h["precipitation"]), errors="coerce")})


def seasonal_average(history: pd.DataFrame, future_ds: pd.DatetimeIndex) -> pd.DataFrame:
    """month x hour averages from history (columns ds, temperature_c, precip_mm)."""
    h = history.assign(m=history["ds"].dt.month, hr=history["ds"].dt.hour)
    avg = h.groupby(["m", "hr"])[["temperature_c", "precip_mm"]].mean()
    allh = h.groupby("hr")[["temperature_c", "precip_mm"]].mean()
    key = pd.MultiIndex.from_arrays([future_ds.month, future_ds.hour])
    vals = avg.reindex(key)
    fill = allh.reindex(future_ds.hour).to_numpy()
    out = np.where(np.isnan(vals.to_numpy()), fill, vals.to_numpy())
    return pd.DataFrame({"ds": future_ds, "temperature_c": out[:, 0], "precip_mm": out[:, 1]})


def future_weather(cells: pd.DataFrame, future_ds: pd.DatetimeIndex, history: pd.DataFrame,
                   rng: np.random.Generator, today: dt.date | None = None,
                   use_api: bool = True) -> tuple[pd.DataFrame, str]:
    """Weather for each cell over `future_ds`.

    cells: cell_id, lat, lon. history: unique_id, ds, temperature_c, precip_mm (actuals).
    Returns (unique_id, ds, temperature_c, precip_mm) and a source label.
    """
    start, end = future_ds.min().date(), future_ds.max().date()
    hourly_ds = future_ds.floor("h")
    rows = []
    source = "open-meteo forecast API"
    if use_api and cells is not None and {"lat", "lon"} <= set(cells.columns) and in_forecast_range(start, end, today):
        try:
            cache: dict = {}
            for _, c in cells.iterrows():
                gp = grid_point(c["lat"], c["lon"])
                if gp not in cache:
                    cache[gp] = fetch_hourly(gp[0], gp[1], start, end).set_index("ds")
                w = cache[gp].reindex(hourly_ds)
                rows.append(pd.DataFrame({"unique_id": c["cell_id"], "ds": future_ds,
                                          "temperature_c": w["temperature_c"].to_numpy(),
                                          "precip_mm": w["precip_mm"].to_numpy()}))
            out = pd.concat(rows, ignore_index=True)
            if out[["temperature_c", "precip_mm"]].isna().mean().max() < 0.05:
                out[["temperature_c", "precip_mm"]] = out.groupby("unique_id")[["temperature_c", "precip_mm"]].transform(
                    lambda s: s.ffill().bfill())
                return out, source
        except Exception as e:  # noqa: BLE001  (API unreachable -> fallback)
            source = f"open-meteo unreachable ({type(e).__name__})"
    # archive values from the data itself (when the future is inside the data) + noise
    hist = history.set_index(["unique_id", "ds"])[["temperature_c", "precip_mm"]]
    parts = []
    label = "simulated weather forecast (archive + noise)"
    for uid, hh in history.groupby("unique_id", observed=True):
        idx = pd.MultiIndex.from_arrays([np.repeat(uid, len(future_ds)), future_ds])
        w = hist.reindex(idx)
        if w.isna().mean().max() > 0.05:
            sa = seasonal_average(hh[["ds", "temperature_c", "precip_mm"]], future_ds)
            t, p = sa["temperature_c"].to_numpy(), sa["precip_mm"].to_numpy()
            label = "seasonal average weather (month x hour)"
        else:
            t, p = simulate_forecast(w["temperature_c"].to_numpy(), w["precip_mm"].to_numpy(), rng)
        parts.append(pd.DataFrame({"unique_id": uid, "ds": future_ds, "temperature_c": t, "precip_mm": p}))
    if source.startswith("open-meteo unreachable"):
        label = f"{label}; {source}"
    return pd.concat(parts, ignore_index=True), label


def api_status(timeout: float = 5.0) -> dict:
    out = {}
    for name, url in (("forecast", FORECAST_URL), ("archive", ARCHIVE_URL)):
        try:
            d = (dt.date.today() - dt.timedelta(days=10)).isoformat()
            r = requests.get(url, params={"latitude": 36.8, "longitude": 10.18, "start_date": d, "end_date": d,
                                          "hourly": "temperature_2m"}, timeout=timeout)
            out[name] = "reachable" if r.ok else f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            out[name] = f"unreachable ({type(e).__name__})"
    d = settings.cache_dir / "weather"
    files = list(d.glob("*.json")) if d.exists() else []
    gen = list((settings.data_dir / "weather").glob("*.json")) if (settings.data_dir / "weather").exists() else []
    out["cache_files"] = len(files)
    out["cache_mb"] = round(sum(f.stat().st_size for f in files) / 1e6, 2)
    out["generator_cache_files"] = len(gen)
    return out
