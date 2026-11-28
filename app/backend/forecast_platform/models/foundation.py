"""Zero-shot foundation model: Chronos-Bolt small (amazon/chronos-bolt-small, chronos-forecasting).

- No training: fit() only loads the pipeline (cached at module level, one load per process).
- Context: the last cfg["context"] steps of each series (engine default 512, Chronos-Bolt's
  native context is 2048), taken from `history`; shorter series are left-padded with NaN, which
  Chronos treats as missing.
- All series are forecast together in batches (`batch_size`, default 256).
- Quantiles: native Chronos-Bolt quantiles 0.1 / 0.5 / 0.9 (it is trained on 0.1..0.9).
- GPU automatically when CUDA is available (float32), otherwise CPU.
- Weights are downloaded once from the Hugging Face Hub into the default HF cache.
"""
from __future__ import annotations

import os
import warnings

import numpy as np
import pandas as pd

from .base import BaseModel

DEFAULT_MODEL_ID = "amazon/chronos-bolt-small"
_PIPELINES: dict = {}


def load_pipeline(model_id: str = DEFAULT_MODEL_ID, device: str | None = None):
    import torch
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    key = (model_id, device)
    if key not in _PIPELINES:
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        try:
            from transformers.utils import logging as hf_logging
            hf_logging.disable_progress_bar()
            hf_logging.set_verbosity_error()
        except Exception:  # noqa: BLE001
            pass
        from chronos import BaseChronosPipeline
        try:
            _PIPELINES[key] = BaseChronosPipeline.from_pretrained(model_id, device_map=device,
                                                                  dtype=torch.float32)
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(
                f"could not load Chronos model '{model_id}' (download from the Hugging Face Hub "
                f"failed or the cache is incomplete): {type(e).__name__}: {e}") from e
    return _PIPELINES[key], device


class ChronosBoltModel(BaseModel):
    name = "chronos_bolt"
    family = "foundation"
    supports_exog = False
    supports_quantiles = True
    is_global = True
    handles_nan = True  # Chronos accepts missing values in the context

    def fit(self, train, static, cfg):
        self.cfg = cfg
        self.pipeline, self.device = load_pipeline(self.params.get("model_id", DEFAULT_MODEL_ID),
                                                   self.params.get("device"))

    def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None):
        import torch
        if history is None:
            raise ValueError("chronos_bolt needs the history to forecast from")
        ctx_len = int(self.params.get("context") or self.cfg.get("context") or 512)
        bs = int(self.params.get("batch_size", 256))
        hist = history[["unique_id", "ds", "y"]]
        hist = hist.assign(unique_id=hist["unique_id"].astype(str)).sort_values(["unique_id", "ds"])
        hist = hist.groupby("unique_id", sort=False, observed=True).tail(ctx_len)  # context trimming
        uids, rows, last = [], [], []
        for uid, g in hist.groupby("unique_id", sort=True, observed=True):
            y = g["y"].to_numpy(np.float32)[-ctx_len:]
            ctx = np.full(ctx_len, np.nan, dtype=np.float32)
            ctx[ctx_len - len(y):] = y
            uids.append(uid)
            rows.append(ctx)
            last.append(g["ds"].iloc[-1])
        X = torch.from_numpy(np.stack(rows))
        levels = [float(q) for q in quantiles]
        out_q = []
        with warnings.catch_warnings(), torch.inference_mode():
            warnings.simplefilter("ignore")
            for i in range(0, len(X), bs):
                q, _ = self.pipeline.predict_quantiles(X[i:i + bs], prediction_length=h,
                                                       quantile_levels=levels)
                out_q.append(q.float().cpu().numpy())  # (batch, h, n_quantiles)
        Q = np.concatenate(out_q, axis=0)
        step = pd.Timedelta(seconds=int(self.cfg.get("step_seconds", 3600)))
        frames = []
        for k, uid in enumerate(uids):
            ds = pd.date_range(last[k] + step, periods=h, freq=step)
            frames.append(pd.DataFrame({"unique_id": uid, "ds": ds, "p10": Q[k, :, 0],
                                        "p50": Q[k, :, 1], "p90": Q[k, :, 2]}))
        return pd.concat(frames, ignore_index=True)
