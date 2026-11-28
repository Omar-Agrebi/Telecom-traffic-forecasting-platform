"""Prophet, one model per series (fitted in parallel with joblib).

- Daily and weekly seasonality (Prophet's internal Fourier terms); yearly off, because the
  default training window is 8 weeks.
- Covariate variant: every dynamic covariate as an extra regressor (categoricals one-hot);
  regressors constant in the training data are dropped.
- Quantiles: Prophet's 80% interval (yhat_lower = P10, yhat_upper = P90), yhat = P50.
- Between refits Prophet extrapolates its fitted trend and seasonality to the new dates; it has no
  way to condition on the newest observations without refitting (documented limitation).
"""
from __future__ import annotations

import logging
import warnings

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from ..data.features import numeric_exog
from .base import BaseModel


def _quiet():
    import cmdstanpy  # noqa: F401  (import first: it installs its own handler)
    for n in ("cmdstanpy", "prophet", "prophet.plot"):
        logging.getLogger(n).setLevel(logging.ERROR)
        logging.getLogger(n).propagate = False
        for hd in logging.getLogger(n).handlers:
            hd.setLevel(logging.ERROR)


def _fit_one(df: pd.DataFrame, regs: list[str], params: dict, seed: int):
    _quiet()
    from prophet import Prophet
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = Prophet(daily_seasonality=True, weekly_seasonality=True, yearly_seasonality=False,
                    interval_width=0.8, **params)
        for r in regs:
            m.add_regressor(r)
        np.random.seed(seed)
        m.fit(df)
    return m


def _predict_one(m, fut: pd.DataFrame, seed: int):
    _quiet()
    np.random.seed(seed)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        f = m.predict(fut)
    return f["yhat_lower"].to_numpy(), f["yhat"].to_numpy(), f["yhat_upper"].to_numpy()


class ProphetModel(BaseModel):
    name = "prophet"
    family = "statistical"
    supports_exog = True
    supports_quantiles = True
    is_global = False

    def _frame(self, df):
        d = numeric_exog(df, self.cfg["spec"], self.cfg["h"]) if self.use_exog else df
        return d

    def fit(self, train, static, cfg):
        _quiet()
        self.cfg = cfg
        data = self._frame(train)
        xcols = [c for c in data.columns if c not in ("unique_id", "ds", "y")]
        jobs, self.regs = [], {}
        for uid, g in data.groupby("unique_id", sort=True, observed=True):
            regs = [c for c in xcols if g[c].fillna(0).std() > 1e-9]
            self.regs[uid] = regs
            d = g[["ds", "y"] + regs].copy()
            d[regs] = d[regs].fillna(0.0)
            jobs.append((uid, d, regs))
        res = Parallel(n_jobs=min(cfg.get("n_jobs", 1), len(jobs)), backend="loky")(
            delayed(_fit_one)(d, regs, dict(self.params), cfg["seed"]) for _, d, regs in jobs)
        self.models = {uid: m for (uid, _, _), m in zip(jobs, res)}

    def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None):
        fut = self._frame(future_exog)
        jobs = []
        for uid, f in fut.groupby("unique_id", sort=True, observed=True):
            f = f.sort_values("ds")
            regs = self.regs[uid]
            d = f[["ds"] + regs].copy()
            d[regs] = d[regs].fillna(0.0)
            jobs.append((uid, d))
        n_jobs = 1 if len(jobs) < 20 else min(self.cfg.get("n_jobs", 1), 8)
        res = Parallel(n_jobs=n_jobs, backend="loky")(
            delayed(_predict_one)(self.models[uid], d, self.cfg["seed"]) for uid, d in jobs)
        return pd.concat([pd.DataFrame({"unique_id": uid, "ds": d["ds"].to_numpy(), "p10": lo, "p50": mu, "p90": hi})
                          for (uid, d), (lo, mu, hi) in zip(jobs, res)], ignore_index=True)
