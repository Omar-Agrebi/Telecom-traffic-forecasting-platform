"""Model contract shared by every adapter.

fit(train, static, cfg)  - train: unique_id, ds, y (+ dynamic covariates when cfg["use_exog"])
predict(h, future_exog, quantiles, history=None)
    - future_exog: unique_id, ds (+ covariates) for the h steps after the origin, never the target
    - history: the latest observations before the origin (for models that predict from
      recent history without refitting)
    returns unique_id, ds, p10, p50, p90 (p10 <= p50 <= p90 is enforced by the engine)
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

import numpy as np
import pandas as pd


@runtime_checkable
class ForecastModel(Protocol):
    name: str
    family: str
    supports_exog: bool
    supports_quantiles: bool
    is_global: bool

    def fit(self, train: pd.DataFrame, static: pd.DataFrame | None, cfg: dict) -> None: ...

    def predict(self, h: int, future_exog: pd.DataFrame | None, quantiles=(0.1, 0.5, 0.9),
                history: pd.DataFrame | None = None) -> pd.DataFrame: ...


class BaseModel:
    name = "base"
    family = "baseline"
    supports_exog = False
    supports_quantiles = True
    is_global = False
    handles_nan = False  # True -> the engine may pass NaN targets when missing="none"

    def __init__(self, params: dict | None = None):
        self.params = dict(params or {})
        self.cfg: dict = {}
        self.static: pd.DataFrame | None = None

    def fit(self, train: pd.DataFrame, static: pd.DataFrame | None, cfg: dict) -> None:
        raise NotImplementedError

    def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None) -> pd.DataFrame:
        raise NotImplementedError

    # helpers --------------------------------------------------------------
    @property
    def use_exog(self) -> bool:
        return bool(self.cfg.get("use_exog")) and self.supports_exog

    @staticmethod
    def future_grid(history: pd.DataFrame, h: int, freq_alias: str) -> pd.DataFrame:
        last = history.groupby("unique_id", observed=True)["ds"].max()
        rows = [pd.DataFrame({"unique_id": uid, "ds": pd.date_range(t, periods=h + 1, freq=freq_alias)[1:]})
                for uid, t in last.items()]
        return pd.concat(rows, ignore_index=True)


def sort_quantiles(df: pd.DataFrame) -> pd.DataFrame:
    q = np.sort(df[["p10", "p50", "p90"]].to_numpy(float), axis=1)
    out = df.copy()
    out["p10"], out["p50"], out["p90"] = q[:, 0], q[:, 1], q[:, 2]
    return out
