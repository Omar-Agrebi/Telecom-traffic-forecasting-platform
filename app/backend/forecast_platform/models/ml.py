"""Global machine-learning models (LightGBM, XGBoost) through mlforecast.

One model is trained on all series at once (a "global" model) on these features:

- univariate variant (always on):
    target lags 1, 2, 3, one day, two days and one week (scaled with the frequency through
    cfg["daily_season"] / cfg["season_length"]), a rolling mean of lag 1 over one day, a
    same-hour rolling mean of the last 7 days (seasonal rolling mean on the one-day lag), and
    the date features hour and day of week (minute at 15-min). No sin/cos Fourier terms.
- covariate variant (cfg["use_exog"]): additionally every dynamic covariate the engine passes
  (known-future categoricals special_day / period / local_event as native categoricals,
  is_weekend, weather, the leakage-safe past-only `*_lagK` columns) and the static features of
  each cell (area_type, band, zone_coverage as categoricals; bandwidth_mhz, capacity_mbps,
  zone_dl_mbps as numbers) through mlforecast's `static_features`.

The target is standardised per series (mlforecast LocalStandardScaler), so one model can serve
cells of very different sizes; forecasts are returned in the original unit.

Forecasting is recursive over the h steps. Between refits, `predict` rebuilds the features from
the latest `history` (`MLForecast.predict(new_df=...)`) and reuses the trained boosters.

Quantiles: split-conformal intervals in the way of mlforecast's `PredictionIntervals`
(method "conformal_distribution"). At fit time a rolling cross-validation with `n_windows`
windows of h steps (step h, refit=False: one extra training) on the end of the training data
gives the absolute errors per
series and horizon step; P10 / P90 are the 10% / 90% quantiles of p50 -/+ those errors (the
80% interval, lo-80 / hi-80). mlforecast itself refuses `level` together with `new_df`, so the
same formula is applied here to the new-history point forecasts. Few windows under-cover
(3 windows gave about 64% coverage of the nominal 80% on the quick demo, 14 gave 75%, 28 gave
77%), so the presets use 14 (fast) and 28 (standard) one-day windows. When the history is too
short, the number of windows is reduced (down to 1).
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from ..data.features import CATEGORY_LEVELS, STATIC_CATEGORICAL
from .base import BaseModel

MODEL_KEY = "model"
# parameters read by the adapter itself, not passed to the booster
WRAPPER_DEFAULTS = {"n_windows": 28, "scaler": "standard"}
WRAPPER_PARAMS = set(WRAPPER_DEFAULTS)


def _lag_config(cfg: dict) -> tuple[list[int], dict, list[str]]:
    d = max(int(cfg.get("daily_season") or 1), 1)
    w = max(int(cfg.get("season_length") or 7), 1)
    freq = cfg.get("freq", "h")
    from mlforecast.lag_transforms import RollingMean, SeasonalRollingMean

    if d > 1:  # sub-daily: short lags + one day, two days, one week
        lags = sorted({1, 2, 3, d, 2 * d, w})
        lag_tf = {1: [RollingMean(window_size=d)],
                  d: [SeasonalRollingMean(season_length=d, window_size=7)]}
        date_features = ["hour", "dayofweek"] + (["minute"] if freq == "15min" else [])
    else:      # daily: last days + one and two weeks
        lags = sorted({1, 2, 3, w, 2 * w})
        lag_tf = {1: [RollingMean(window_size=w)]}
        date_features = ["dayofweek"]
    return lags, lag_tf, date_features


class _MLForecastModel(BaseModel):
    family = "machine_learning"
    supports_exog = True
    supports_quantiles = True
    is_global = True
    handles_nan = False

    defaults: dict = {}
    # explainability: when True, predict() keeps the feature rows the booster saw (see
    # evaluation/explain.py); capped so a long run cannot grow without bound
    capture_features = False
    CAPTURE_MAX_ROWS = 60_000

    # ------------------------------------------------------------------ to override
    def make_estimator(self, params: dict):
        raise NotImplementedError

    # ------------------------------------------------------------------ helpers
    def _model_params(self) -> dict:
        p = {**self.defaults, **self.params}
        return {k: v for k, v in p.items() if k not in WRAPPER_PARAMS}

    def _wrapper_param(self, key: str):
        return self.params.get(key, self.defaults.get(key, WRAPPER_DEFAULTS[key]))

    def _make_mlf(self):
        from mlforecast import MLForecast
        from mlforecast.target_transforms import LocalStandardScaler

        lags, lag_tf, date_features = _lag_config(self.cfg)
        self.max_lag = max(lags) + max(int(self.cfg.get("daily_season") or 1), 1)
        tt = [LocalStandardScaler()] if self._wrapper_param("scaler") == "standard" else None
        return MLForecast(models={MODEL_KEY: self.make_estimator(self._model_params())},
                          freq=self.cfg.get("freq_alias", "h"), lags=lags, lag_transforms=lag_tf,
                          date_features=date_features, target_transforms=tt,
                          num_threads=max(1, min(int(self.cfg.get("n_jobs") or 1), 4)))

    def _prepare(self, df: pd.DataFrame, with_y: bool) -> pd.DataFrame:
        """Model frame: unique_id, ds, (y), dynamic covariates (+ static when use_exog)."""
        base = ["unique_id", "ds"] + (["y"] if with_y else [])
        dyn = [c for c in self.dyn_cols if c in df.columns]
        out = df[base + dyn].copy()
        out["unique_id"] = out["unique_id"].astype(str)
        out["ds"] = pd.to_datetime(out["ds"]).astype("datetime64[ns]")
        for c in dyn:
            if c in CATEGORY_LEVELS:
                vals = out[c].astype(str).where(out[c].astype(str).isin(CATEGORY_LEVELS[c]),
                                                CATEGORY_LEVELS[c][0])
                out[c] = pd.Categorical(vals, categories=CATEGORY_LEVELS[c])
            elif isinstance(out[c].dtype, pd.CategoricalDtype) or not pd.api.types.is_numeric_dtype(out[c]):
                out[c] = pd.Categorical(out[c].astype(str))
            else:
                out[c] = out[c].astype("float32")
        if with_y:
            out["y"] = out["y"].astype("float64")
            if out["y"].isna().any():  # the engine fills NaN targets; stay robust anyway
                out["y"] = out.groupby("unique_id", sort=False)["y"].transform(
                    lambda s: s.interpolate(limit_direction="both")).fillna(0.0)
        if self.static_df is not None:
            out = out.merge(self.static_df, on="unique_id", how="left")
        return out.sort_values(["unique_id", "ds"]).reset_index(drop=True)

    def _static_frame(self, static: pd.DataFrame | None) -> pd.DataFrame | None:
        if static is None or not self.use_exog:
            return None
        s = static.rename(columns={"cell_id": "unique_id"}).copy()
        s["unique_id"] = s["unique_id"].astype(str)
        spec = self.cfg.get("spec")
        wanted = list(spec.static) if spec is not None else [c for c in s.columns if c != "unique_id"]
        cols = [c for c in wanted if c in s.columns and c != "unique_id"]
        s = s[["unique_id"] + cols].drop_duplicates("unique_id")
        for c in cols:
            if c in STATIC_CATEGORICAL or not pd.api.types.is_numeric_dtype(s[c]):
                s[c] = pd.Categorical(s[c].astype(str))
            else:
                s[c] = s[c].astype("float32")
        return s if cols else None

    # ------------------------------------------------------------------ contract
    def fit(self, train: pd.DataFrame, static: pd.DataFrame | None, cfg: dict) -> None:
        self.cfg = cfg
        h = int(cfg["h"])
        if self.use_exog:
            self.dyn_cols = [c for c in train.columns if c not in ("unique_id", "ds", "y")]
        else:
            self.dyn_cols = []
        self.static_df = self._static_frame(static)
        self.static_cols = [c for c in self.static_df.columns if c != "unique_id"] \
            if self.static_df is not None else []
        df = self._prepare(train, with_y=True)
        self.mlf = self._make_mlf()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.mlf.fit(df, static_features=list(self.static_cols))
        self.captured: list[pd.DataFrame] = []
        # cfg["skip_intervals"]: post-hoc explanations refit the model without the conformal CV
        self.scores = None if cfg.get("skip_intervals") else self._conformity_scores(df, h)

    def _conformity_scores(self, df: pd.DataFrame, h: int) -> dict[str, np.ndarray] | None:
        """Absolute errors (n_windows, h) per series from a rolling CV on the training end."""
        min_len = int(df.groupby("unique_id", sort=False).size().min())
        n_windows = int(self._wrapper_param("n_windows"))
        self.n_windows = 0
        # each CV training set still needs enough rows after the longest lag
        while n_windows > 1 and min_len - n_windows * h < self.max_lag + 2 * h:
            n_windows -= 1
        if min_len - n_windows * h < self.max_lag + h:
            return None
        self.n_windows = n_windows
        cv_mlf = self._make_mlf()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cv = cv_mlf.cross_validation(df, n_windows=n_windows, h=h, step_size=h, refit=False,
                                         static_features=list(self.static_cols))
        cv["err"] = (cv[MODEL_KEY] - cv["y"]).abs()
        cv = cv.sort_values(["unique_id", "cutoff", "ds"])
        out = {}
        for uid, g in cv.groupby("unique_id", sort=False):
            e = g["err"].to_numpy(float)
            if len(e) == n_windows * h:
                out[str(uid)] = e.reshape(n_windows, h)
        # a series without scores (e.g. too short) uses the median scores over all series
        self.pooled = np.median(np.stack(list(out.values())), axis=0) if out else None
        return out

    def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None):
        if history is None:
            raise ValueError("ML models need the latest history to forecast")
        hist = self._prepare(history, with_y=True)
        # the whole history window is kept (not only the last max-lag rows): the per-series
        # LocalStandardScaler statistics are recomputed on new_df and must match training
        X_df = None
        if self.dyn_cols:
            X_df = self._prepare(future_exog, with_y=False)
            X_df = X_df[["unique_id", "ds"] + [c for c in self.dyn_cols if c in X_df.columns]]
        steps: list[pd.DataFrame] = []
        capture = self.capture_features and sum(map(len, getattr(self, "captured", []))) < self.CAPTURE_MAX_ROWS

        def _keep(new_x):
            steps.append(new_x.copy())
            return new_x

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fc = self.mlf.predict(h=h, new_df=hist, X_df=X_df,
                                  before_predict_callback=_keep if capture else None)
        if capture and steps:
            self._store_steps(fc, steps)
        fc["unique_id"] = fc["unique_id"].astype(str)
        fc = fc.sort_values(["unique_id", "ds"]).reset_index(drop=True)
        mean = fc[MODEL_KEY].to_numpy(float)
        lo = mean.copy()
        hi = mean.copy()
        if self.scores is not None:
            for uid, idx in fc.groupby("unique_id", sort=False).indices.items():
                s = self.scores.get(uid, self.pooled)
                if s is None:
                    continue
                m = mean[idx]
                n = min(len(m), s.shape[1])
                paths = np.vstack([m[:n] - s[:, :n], m[:n] + s[:, :n]])
                q = np.quantile(paths, [0.1, 0.9], axis=0)
                lo[idx[:n]], hi[idx[:n]] = q[0], q[1]
        return pd.DataFrame({"unique_id": fc["unique_id"], "ds": fc["ds"],
                             "p10": lo, "p50": mean, "p90": hi})


    # ------------------------------------------------------------------ explainability
    def _store_steps(self, fc: pd.DataFrame, steps: list[pd.DataFrame]) -> None:
        """Attach unique_id / ds to the per-step feature frames of one recursive forecast.

        mlforecast calls the callback once per step with one row per series (series order of
        the output); the output itself is series-major (row = series * h + step)."""
        h = len(steps)
        n = len(steps[0])
        if len(fc) != n * h:
            return
        uid = fc["unique_id"].astype(str).to_numpy().reshape(n, h)
        ds = pd.to_datetime(fc["ds"]).to_numpy().reshape(n, h)
        for k, x in enumerate(steps):
            x = x.reset_index(drop=True)
            x.insert(0, "ds", ds[:, k])
            x.insert(0, "unique_id", uid[:, k])
            self.captured.append(x)

    def feature_names(self) -> list[str]:
        return list(self.mlf.ts.features_order_)

    def captured_rows(self) -> pd.DataFrame | None:
        rows = getattr(self, "captured", None)
        return pd.concat(rows, ignore_index=True) if rows else None

    def gain_importance(self) -> np.ndarray:
        raise NotImplementedError

    def shap_values(self, X: pd.DataFrame) -> np.ndarray:
        """Native TreeSHAP contributions, shape (n, n_features + 1); the last column is the bias."""
        raise NotImplementedError

    def booster(self):
        return self.mlf.models_[MODEL_KEY]


class LightGBMModel(_MLForecastModel):
    name = "lightgbm"
    defaults = {"n_estimators": 500, "learning_rate": 0.05, "num_leaves": 63, "min_child_samples": 20,
                "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8}

    def make_estimator(self, params: dict):
        import lightgbm as lgb
        p = dict(params)
        p.setdefault("random_state", int(self.cfg.get("seed", 42)))
        p.setdefault("n_jobs", int(self.cfg.get("n_jobs") or 1))
        p.setdefault("verbosity", -1)
        return lgb.LGBMRegressor(**p)

    def gain_importance(self) -> np.ndarray:
        b = self.booster().booster_
        imp = dict(zip(b.feature_name(), b.feature_importance(importance_type="gain")))
        return np.array([float(imp.get(f, 0.0)) for f in self.feature_names()])

    def shap_values(self, X: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.booster().predict(X[self.feature_names()], pred_contrib=True), dtype=float)


class XGBoostModel(_MLForecastModel):
    name = "xgboost"
    defaults = {"n_estimators": 500, "learning_rate": 0.05, "max_depth": 8, "min_child_weight": 1.0,
                "subsample": 0.8, "colsample_bytree": 0.8}

    def make_estimator(self, params: dict):
        import xgboost as xgb
        p = dict(params)
        p.setdefault("random_state", int(self.cfg.get("seed", 42)))
        p.setdefault("n_jobs", int(self.cfg.get("n_jobs") or 1))
        p.setdefault("tree_method", "hist")
        p.setdefault("enable_categorical", True)  # native categoricals (pandas category dtype)
        p.setdefault("max_cat_to_onehot", 8)
        p.setdefault("verbosity", 0)
        return xgb.XGBRegressor(**p)

    def gain_importance(self) -> np.ndarray:
        # total_gain matches LightGBM's "gain" (sum over splits), not XGBoost's per-split average
        imp = self.booster().get_booster().get_score(importance_type="total_gain")
        return np.array([float(imp.get(f, 0.0)) for f in self.feature_names()])

    def shap_values(self, X: pd.DataFrame) -> np.ndarray:
        import xgboost as xgb
        dm = xgb.DMatrix(X[self.feature_names()], enable_categorical=True)
        return np.asarray(self.booster().get_booster().predict(dm, pred_contribs=True), dtype=float)
