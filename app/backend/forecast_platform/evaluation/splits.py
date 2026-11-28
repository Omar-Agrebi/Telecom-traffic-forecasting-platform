"""Rolling-origin backtest splits.

An origin T means: the model may use observations with ds < T and forecasts ds in [T, T + h*step).
Origins run every `step` steps over the evaluation window. Refits happen every `refit_every`
steps; between refits the model predicts from the latest history without retraining.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ..core.config import FREQS


@dataclass
class Fold:
    origin: pd.Timestamp
    refit: bool          # True -> fit the model at this origin
    fit_origin: pd.Timestamp  # origin of the fit used for this forecast
    train_end: pd.Timestamp   # last ds the model may see (exclusive bound: < origin)
    eval_start: pd.Timestamp
    eval_end: pd.Timestamp    # inclusive


def make_folds(eval_start, eval_end, freq: str, h: int, step: int, refit_every: int,
               data_end=None) -> list[Fold]:
    """Folds for origins in [eval_start, eval_end]; the last origin's horizon must fit before data_end.

    eval_end is the last *forecast timestamp* allowed (e.g. 2026-09-30 23:00 for September).
    `step` and `refit_every` are in steps of `freq`.
    """
    alias, sec, _ = FREQS[freq]
    dt = pd.Timedelta(seconds=sec)
    start = pd.Timestamp(eval_start)
    last_ts = pd.Timestamp(eval_end)
    if data_end is not None:
        last_ts = min(last_ts, pd.Timestamp(data_end))
    folds: list[Fold] = []
    t = start
    fit_origin = None
    while t + dt * (h - 1) <= last_ts:
        refit = fit_origin is None or (t - fit_origin) >= dt * refit_every
        if refit:
            fit_origin = t
        folds.append(Fold(origin=t, refit=refit, fit_origin=fit_origin, train_end=t - dt,
                          eval_start=t, eval_end=t + dt * (h - 1)))
        t = t + dt * step
    if not folds:
        raise ValueError("evaluation window too short for one origin with this horizon")
    return folds


def check_no_overlap(folds: list[Fold]) -> None:
    """Training data of every forecast ends strictly before its evaluation targets."""
    for f in folds:
        assert f.train_end < f.eval_start, f
        assert f.fit_origin <= f.origin, f


def normalise_window_end(end, freq: str) -> pd.Timestamp:
    """A date-only end ('2026-09-30') means the whole day: last slot of that day."""
    t = pd.Timestamp(end)
    if t == t.normalize() and freq != "D":
        t = t + pd.Timedelta(days=1) - pd.Timedelta(seconds=FREQS[freq][1])
    return t
