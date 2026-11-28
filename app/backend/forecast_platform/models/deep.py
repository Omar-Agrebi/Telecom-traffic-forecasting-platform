"""Global deep-learning models from neuralforecast (PyTorch Lightning): LSTM, GRU, NBEATSx, PatchTST.

- One global model for all selected cells, trained on the full history (engine default for the
  deep family), input window 7 days (168 steps at hourly), direct multi-step output of h steps.
- Quantiles: multi-quantile loss MQLoss(level=[80]) -> quantiles 0.1 / 0.5 / 0.9, returned by
  neuralforecast as `<alias>-lo-80`, `<alias>-median`, `<alias>-hi-80` (mapped to p10 / p50 / p90).
- Early stopping on a validation tail (the last `val_days` days of every series), checked every
  `val_check_steps` training steps, with a `max_steps` cap. Per-window temporal scaler (robust).
- GPU automatically when CUDA is available (Lightning accelerator "auto", one device).
- Between refits, `predict` runs the trained network on the latest history
  (NeuralForecast.predict(df=history, futr_df=...)) without retraining.
- Covariate variant (LSTM, GRU, NBEATSx; PatchTST is univariate in neuralforecast):
    futr_exog : known-future calendar columns + forecastable weather
    hist_exog : past-only lag columns (`<col>_lag<k>`, k >= h)
    stat_exog : static numeric (standardised across cells, constant columns dropped)
                + static categoricals
  Categorical columns (is_weekend, special_day, period, local_event, area_type, band,
  zone_coverage) use neuralforecast's native learned embeddings (`cat_exog_list`, available in
  neuralforecast >= 3.x for these three models). Embeddings bypass the scaler; a category not seen in
  training maps to the mean embedding. `cat_mode="onehot"` switches to one-hot columns instead.
- Lightning logs, checkpoints and progress bars are disabled; the trainer root dir is
  storage/cache/lightning (never the repo).
"""
from __future__ import annotations

import logging
import os
import warnings

import numpy as np
import pandas as pd

from ..data.features import CATEGORY_LEVELS, STATIC_CATEGORICAL, one_hot
from .base import BaseModel

# training presets (paste into registry.py; the adapter falls back to these by name)
PRESETS = {
    "fast": {"preset": "fast", "max_steps": 500, "val_check_steps": 50, "early_stop_patience_steps": 3,
             "learning_rate": 1e-3, "batch_size": 32, "windows_batch_size": 256, "val_days": 7},
    "standard": {"preset": "standard", "max_steps": 1500, "val_check_steps": 100,
                 "early_stop_patience_steps": 5, "learning_rate": 1e-3, "batch_size": 32,
                 "windows_batch_size": 256, "val_days": 7},
}
_TRAIN_KEYS = {"max_steps", "val_check_steps", "early_stop_patience_steps", "learning_rate",
               "batch_size", "windows_batch_size", "scaler_type", "input_size"}
_ADAPTER_KEYS = {"preset", "val_days", "cat_mode", "precision"}
_FUTR_CATS = ["is_weekend"] + list(CATEGORY_LEVELS)  # is_weekend, special_day, period, local_event


def _quiet() -> None:
    for name in ("pytorch_lightning", "lightning.pytorch", "lightning_fabric", "lightning",
                 "neuralforecast", "pytorch_lightning.utilities.rank_zero",
                 "pytorch_lightning.accelerators.cuda", "lightning.pytorch.utilities.rank_zero"):
        logging.getLogger(name).setLevel(logging.ERROR)
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")


def _root_dir() -> str:
    from ..core.config import settings
    d = settings.cache_dir / "lightning"
    d.mkdir(parents=True, exist_ok=True)
    return str(d)


def device_info() -> str:
    import torch
    if torch.cuda.is_available():
        return f"cuda:{torch.cuda.get_device_name(0)}"
    return "cpu"


def _cardinality(col: str, static: pd.DataFrame | None = None) -> int:
    if col == "is_weekend":
        return 2
    if col in CATEGORY_LEVELS:
        return len(CATEGORY_LEVELS[col])
    return max(1, int(static[col].astype(str).nunique()))


class _NeuralModel(BaseModel):
    family = "deep_learning"
    is_global = True
    supports_quantiles = True
    supports_exog = True
    handles_nan = False
    nf_class = ""                 # neuralforecast.models class name
    arch: dict = {}               # architecture defaults
    arch_by_preset: dict = {}     # per-preset architecture overrides

    # ------------------------------------------------------------------ settings
    def _settings(self) -> tuple[dict, dict, dict]:
        preset = self.params.get("preset", "standard")
        p = {**PRESETS.get(preset, PRESETS["standard"]), **self.params}
        train = {k: v for k, v in p.items() if k in _TRAIN_KEYS}
        adapter = {k: v for k, v in p.items() if k in _ADAPTER_KEYS}
        arch = {**self.arch, **self.arch_by_preset.get(preset, {}),
                **{k: v for k, v in p.items() if k not in _TRAIN_KEYS | _ADAPTER_KEYS}}
        return train, adapter, arch

    # ------------------------------------------------------------------ frames
    def _columns(self, df: pd.DataFrame) -> None:
        spec, h = self.cfg["spec"], self.cfg["h"]
        futr = [c for c in list(spec.known_future) + list(spec.forecastable) if c in df.columns]
        hist = [c for c in spec.lag_columns(h) if c in df.columns]
        self.cat_mode = self._adapter.get("cat_mode", "embedding")
        self.futr_cats = [c for c in futr if c in _FUTR_CATS]
        self.futr_num = [c for c in futr if c not in _FUTR_CATS]
        self.hist_cols = hist
        if self.cat_mode == "onehot" and self.futr_cats:
            probe = one_hot(df[self.futr_cats].head(1), self.futr_cats)
            self.futr_cols = self.futr_num + list(probe.columns)
            self.onehot_cols = list(probe.columns)
        else:
            self.futr_cols = self.futr_num + self.futr_cats

    def _temporal(self, df: pd.DataFrame, with_y: bool) -> pd.DataFrame:
        base = ["unique_id", "ds"] + (["y"] if with_y else [])
        if not self.use_exog:
            out = df[base].copy()
        else:
            cols = self.futr_num + self.futr_cats + (self.hist_cols if with_y else [])
            out = df[base + [c for c in cols if c in df.columns]].copy()
            num = self.futr_num + (self.hist_cols if with_y else [])
            if num:
                g = out.groupby("unique_id", sort=False)
                for c in num:
                    out[c] = g[c].transform(lambda s: s.ffill().bfill()).fillna(0.0).astype("float32")
            if self.cat_mode == "onehot":
                out = one_hot(out, self.futr_cats)
                for c in self.onehot_cols:
                    if c not in out.columns:
                        out[c] = np.float32(0.0)
            else:
                for c in self.futr_cats:
                    out[c] = out[c].astype(str)
        out["unique_id"] = out["unique_id"].astype(str)
        out["ds"] = pd.to_datetime(out["ds"]).astype("datetime64[ns]")
        if with_y:
            out["y"] = out["y"].astype("float32")
        return out.sort_values(["unique_id", "ds"]).reset_index(drop=True)

    def _static_frame(self, static: pd.DataFrame | None) -> pd.DataFrame | None:
        self.stat_num, self.stat_cats, self.stat_stats = [], [], {}
        if not self.use_exog or static is None or len(static) == 0:
            return None
        s = static.rename(columns={"cell_id": "unique_id"}).copy()
        s["unique_id"] = s["unique_id"].astype(str)
        cols = [c for c in s.columns if c != "unique_id"]
        cats = [c for c in cols if c in STATIC_CATEGORICAL or not pd.api.types.is_numeric_dtype(s[c])]
        nums = [c for c in cols if c not in cats]
        out = s[["unique_id"]].copy()
        for c in nums:
            v = s[c].astype(float)
            mu, sd = float(v.mean()), float(v.std(ddof=0))
            if not np.isfinite(sd) or sd < 1e-9:
                continue  # constant across cells: carries no information
            out[c] = ((v.fillna(mu) - mu) / sd).astype("float32")
            self.stat_num.append(c)
        if self.cat_mode == "onehot":
            oh = one_hot(s[["unique_id"] + cats], cats)
            for c in oh.columns:
                if c != "unique_id" and oh[c].std() > 1e-9:
                    out[c] = oh[c].astype("float32")
                    self.stat_num.append(c)
        else:
            for c in cats:
                out[c] = s[c].astype(str)
                self.stat_cats.append(c)
        self.stat_card = {c: _cardinality(c, s) for c in self.stat_cats}
        if len(out.columns) == 1:
            return None
        return out

    # ------------------------------------------------------------------ model
    def _build(self, h: int, n_steps: int):
        import neuralforecast.models as nfm
        from neuralforecast.losses.pytorch import MQLoss

        train, adapter, arch = self._settings()
        per_day = self.cfg["daily_season"]
        input_size = int(train.pop("input_size", 7 * per_day))
        val_size = int(adapter.get("val_days", 7) * per_day)
        # keep at least input_size + h + a few windows of training data per series
        if n_steps - val_size < input_size + h + 2 * h:
            val_size = h if n_steps - h >= input_size + 3 * h else 0
        if val_size == 0:
            train["early_stop_patience_steps"] = -1
        self.val_size = val_size
        self.input_size = input_size
        kw = dict(h=h, input_size=input_size, loss=MQLoss(level=[80]), valid_loss=MQLoss(level=[80]),
                  random_seed=int(self.cfg.get("seed", 42)), scaler_type=train.pop("scaler_type", "robust"),
                  alias="m", accelerator="auto", devices=1, logger=False, enable_checkpointing=False,
                  enable_progress_bar=False, enable_model_summary=False, default_root_dir=_root_dir(),
                  **train, **arch)
        if adapter.get("precision"):
            kw["precision"] = adapter["precision"]
        if self.use_exog:
            kw["futr_exog_list"] = self.futr_cols or None
            kw["hist_exog_list"] = self.hist_cols or None
            kw["stat_exog_list"] = (self.stat_num + self.stat_cats) or None
            cats = ([c for c in self.futr_cats] if self.cat_mode != "onehot" else []) + self.stat_cats
            if cats:
                card = {c: _cardinality(c) for c in cats if c not in self.stat_cats}
                card.update(self.stat_card)
                kw["cat_exog_list"] = cats
                kw["categorical_cardinalities"] = card
        return getattr(nfm, self.nf_class)(**kw)

    def fit(self, train, static, cfg):
        from neuralforecast import NeuralForecast
        _quiet()
        self.cfg = cfg
        self._adapter = self._settings()[1]
        if self.use_exog:
            self._columns(train)
        else:
            self.cat_mode = "embedding"
            self.futr_cats, self.futr_num, self.hist_cols, self.futr_cols = [], [], [], []
        df = self._temporal(train, with_y=True)
        self.static_df = self._static_frame(static)
        n_steps = int(df.groupby("unique_id").size().min())
        model = self._build(cfg["h"], n_steps)
        self.nf = NeuralForecast(models=[model], freq=cfg["freq_alias"])
        self.device = device_info()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.nf.fit(df=df, static_df=self.static_df, val_size=self.val_size)
        m = self.nf.models[0]
        tr, va = getattr(m, "train_trajectories", []), getattr(m, "valid_trajectories", [])
        self.steps_trained = int(tr[-1][0]) if tr else None
        self.best_val = (min(va, key=lambda t: t[1]) if va else None)

    # Extra steps kept before the model's input window (safety margin; see _trim_history).
    TRIM_MARGIN = 24

    def _trim_history(self, history: pd.DataFrame) -> pd.DataFrame:
        """Keep only the last `input_size + TRIM_MARGIN` steps of every series.

        Exact, not approximate: neuralforecast predicts from the last `input_size` rows of each
        series, the temporal scaler (robust, per window) only sees that window, and the lag columns
        (`<col>_lag<k>`) are already materialised in `history` (computed by the Panel on the full
        series), so older rows never influence the forecast. The only history-dependent step in
        `_temporal` is the ffill/bfill of NaNs; if the trimmed frame still contains a NaN in a
        numeric column we cannot prove that the trimmed fill equals the full-history fill, so the
        full history is used (correctness over speed).
        """
        isz = getattr(self, "input_size", None)
        if not isz or "ds" not in history.columns:
            return history
        step = pd.Timedelta(seconds=int(self.cfg.get("step_seconds", 3600)))
        keep = int(isz) + self.TRIM_MARGIN
        ds = pd.to_datetime(history["ds"])
        last = ds.groupby(history["unique_id"].to_numpy()).transform("max")
        cut = history.loc[(ds >= last - step * (keep - 1)).to_numpy()]
        num = [c for c in ["y"] + self.hist_cols + self.futr_num if c in cut.columns]
        if self.use_exog and cut[num].isna().to_numpy().any():
            return history
        if not self.use_exog and cut["y"].isna().any():
            return history
        return cut

    def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None):
        if history is None:
            raise ValueError(f"{self.name} needs the latest history to predict")
        _quiet()
        df = self._temporal(self._trim_history(history), with_y=True)
        futr = None
        if self.use_exog and self.futr_cols:
            futr = self._temporal(future_exog, with_y=False)
            futr = futr[["unique_id", "ds"] + self.futr_cols]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fc = self.nf.predict(df=df, static_df=self.static_df, futr_df=futr)
        fc = fc.reset_index() if "unique_id" not in fc.columns else fc
        cols = {"m-lo-80": "p10", "m-median": "p50", "m-hi-80": "p90"}
        missing = set(cols) - set(fc.columns)
        if missing:
            raise ValueError(f"neuralforecast output lacks {sorted(missing)}; got {list(fc.columns)}")
        out = fc[["unique_id", "ds", *cols]].rename(columns=cols)
        out["unique_id"] = out["unique_id"].astype(str)
        return out.reset_index(drop=True)


class LSTMModel(_NeuralModel):
    name = "lstm"
    nf_class = "LSTM"
    arch = {"encoder_n_layers": 2, "encoder_hidden_size": 128, "decoder_hidden_size": 128,
            "decoder_layers": 2}
    arch_by_preset = {"fast": {"encoder_hidden_size": 64, "decoder_hidden_size": 64}}


class GRUModel(_NeuralModel):
    name = "gru"
    nf_class = "GRU"
    arch = {"encoder_n_layers": 2, "encoder_hidden_size": 128, "decoder_hidden_size": 128,
            "decoder_layers": 2}
    arch_by_preset = {"fast": {"encoder_hidden_size": 64, "decoder_hidden_size": 64}}


class NBEATSxModel(_NeuralModel):
    name = "nbeatsx"
    nf_class = "NBEATSx"
    arch = {"mlp_units": [[256, 256], [256, 256], [256, 256]]}


class PatchTSTModel(_NeuralModel):
    name = "patchtst"
    nf_class = "PatchTST"
    supports_exog = False
    arch = {"encoder_layers": 2, "n_heads": 4, "hidden_size": 64, "linear_hidden_size": 128,
            "patch_len": 24, "stride": 12, "dropout": 0.1, "fc_dropout": 0.1, "revin": True}
