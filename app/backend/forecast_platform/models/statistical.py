"""Local statistical models from statsforecast: AutoARIMA and AutoETS, one model per series.

- Season length: one day (24 steps at hourly). A weekly season is not practical: a SARIMA with
  m=168 took more than 10 minutes for one 8-week series, and statsforecast's ETS refuses seasonal
  periods above 24 (as R's forecast::ets does). The weekly pattern is left to the residuals for
  the univariate variant; the covariate variant gets a weekend flag.
- Between refits, `forward()` applies the fitted model to the latest history without re-estimation.
- Quantiles: the models' 80% prediction intervals (lo-80 = P10, hi-80 = P90), mean = P50.
- Exogenous inputs (AutoARIMA only): one-hot categoricals + weather + past-only lags; columns that
  are constant in a series' training data are dropped for that series.
- Series are fitted in parallel with joblib (n_jobs from the config).
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from ..data.features import numeric_exog
from .base import BaseModel


def _season(cfg: dict, params: dict) -> int:
    s = params.get("season", "daily")
    return cfg["daily_season"] if s == "daily" else cfg["season_length"]


def _fit_one(make, y: np.ndarray, X: np.ndarray | None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = make()
        try:
            m.fit(y, X) if X is not None else m.fit(y)
        except Exception:  # noqa: BLE001  singular exog etc. -> fall back to no exog
            if X is None:
                raise
            m = make()
            m.fit(y)
            return m, False
        return m, X is not None


def _forward_one(model, used_x: bool, y, h, X, Xf):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if used_x:
            r = model.forward(y=y, h=h, X=X, X_future=Xf, level=[80])
        else:
            r = model.forward(y=y, h=h, level=[80])
    return r["mean"], r["lo-80"], r["hi-80"]


class _LocalStatsModel(BaseModel):
    family = "statistical"
    is_global = False
    supports_quantiles = True

    def make(self):
        raise NotImplementedError

    def _matrices(self, df: pd.DataFrame) -> pd.DataFrame:
        return numeric_exog(df, self.cfg["spec"], self.cfg["h"]) if self.use_exog else df[["unique_id", "ds", "y"]]

    def fit(self, train, static, cfg):
        self.cfg = cfg
        self.m = _season(cfg, self.params)
        data = self._matrices(train)
        self.xcols_all = [c for c in data.columns if c not in ("unique_id", "ds", "y")]
        jobs, self.xcols = [], {}
        uids = []
        for uid, g in data.groupby("unique_id", sort=True, observed=True):
            X = None
            if self.use_exog and self.xcols_all:
                Xg = g[self.xcols_all].fillna(0.0)
                keep = [c for c in self.xcols_all if Xg[c].std() > 1e-9]
                self.xcols[uid] = keep
                X = Xg[keep].to_numpy(np.float64) if keep else None
            uids.append(uid)
            jobs.append((g["y"].to_numpy(np.float64), X))
        make = self.make
        res = Parallel(n_jobs=min(cfg.get("n_jobs", 1), len(jobs)), backend="loky")(
            delayed(_fit_one)(make, y, X) for y, X in jobs)
        self.models = {u: r for u, r in zip(uids, res)}

    def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None):
        hist = self._matrices(history)
        fut = numeric_exog(future_exog, self.cfg["spec"], self.cfg["h"]) if self.use_exog else future_exog
        jobs, meta = [], []
        futg = dict(tuple(fut.groupby("unique_id", sort=True, observed=True)))
        for uid, g in hist.groupby("unique_id", sort=True, observed=True):
            model, used_x = self.models[uid]
            f = futg[uid].sort_values("ds")
            X = Xf = None
            if used_x:
                keep = self.xcols[uid]
                X = g[keep].fillna(0.0).to_numpy(np.float64)
                Xf = f[keep].fillna(0.0).to_numpy(np.float64)
            jobs.append((model, used_x, g["y"].to_numpy(np.float64), h, X, Xf))
            meta.append((uid, f["ds"].to_numpy()))
        # forward() is fast; parallel only pays off for many series
        n_jobs = 1 if len(jobs) < 40 else min(self.cfg.get("n_jobs", 1), 8)
        res = Parallel(n_jobs=n_jobs, backend="loky")(delayed(_forward_one)(*j) for j in jobs)
        out = [pd.DataFrame({"unique_id": uid, "ds": ds, "p10": lo, "p50": mu, "p90": hi})
               for (uid, ds), (mu, lo, hi) in zip(meta, res)]
        return pd.concat(out, ignore_index=True)


class AutoARIMAModel(_LocalStatsModel):
    name = "auto_arima"
    supports_exog = True

    def make(self):
        from statsforecast.models import AutoARIMA
        p = {k: v for k, v in self.params.items() if k != "season"}
        return AutoARIMA(season_length=self.m, **p)


class AutoETSModel(_LocalStatsModel):
    name = "auto_ets"
    supports_exog = False

    def make(self):
        from statsforecast.models import AutoETS
        p = {k: v for k, v in self.params.items() if k != "season"}
        return AutoETS(season_length=self.m, **p)
