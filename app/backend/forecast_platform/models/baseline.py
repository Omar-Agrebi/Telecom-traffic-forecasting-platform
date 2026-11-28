"""Seasonal-naive baseline: y_hat(t) = y(t - m), m = one week (or one day) of steps.

Same forecast as statsforecast's SeasonalNaive (checked in tests). Quantiles: empirical
quantiles of the in-sample seasonal-naive residuals per series, added to the point forecast.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..core.config import season_length
from .base import BaseModel


class SeasonalNaive(BaseModel):
    name = "seasonal_naive"
    family = "baseline"
    supports_exog = False
    supports_quantiles = True
    is_global = False

    def fit(self, train, static, cfg):
        self.cfg = cfg
        self.m = season_length(cfg["freq"], self.params.get("season", "weekly"))
        y = train["y"]
        res = (y - train.groupby("unique_id", sort=False, observed=True)["y"].shift(self.m))
        q = res.groupby(train["unique_id"], sort=False, observed=True).quantile([0.1, 0.5, 0.9]).unstack()
        self.res_q = q  # index unique_id, columns 0.1/0.5/0.9
        self.history_ = train[["unique_id", "ds", "y"]]

    def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None):
        hist = history if history is not None else self.history_
        alias = self.cfg["freq_alias"]
        out = []
        for uid, g in hist.groupby("unique_id", sort=False, observed=True):
            y = g["y"].to_numpy(float)
            last = g["ds"].iloc[-1]
            ds = pd.date_range(last, periods=h + 1, freq=alias)[1:]
            m = self.m
            if len(y) < m:
                f = np.repeat(y[-1] if len(y) else 0.0, h)
            else:
                season = y[-m:]
                f = np.array([season[i % m] for i in range(h)])
                # a NaN in last season's value (outage) falls back to two seasons back, then the mean
                if np.isnan(f).any() and len(y) >= 2 * m:
                    back = y[-2 * m:-m]
                    f = np.where(np.isnan(f), np.array([back[i % m] for i in range(h)]), f)
                f = np.where(np.isnan(f), np.nanmean(y[-m:]), f)
            q = self.res_q.loc[uid] if uid in self.res_q.index else pd.Series({0.1: 0.0, 0.5: 0.0, 0.9: 0.0})
            q = q.fillna(0.0)
            out.append(pd.DataFrame({"unique_id": uid, "ds": ds, "p10": f + min(q[0.1], 0.0),
                                     "p50": f, "p90": f + max(q[0.9], 0.0)}))
        return pd.concat(out, ignore_index=True)
