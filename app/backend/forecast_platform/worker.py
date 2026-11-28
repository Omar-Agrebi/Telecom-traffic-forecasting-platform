"""Job worker: `python -m forecast_platform.worker [--once]`.

Polls the DB for queued experiments and forecasts and runs ONE job at a time.
Progress goes to the DB (at most one write per second), cancellation is checked between folds.
"""
from __future__ import annotations

import argparse
import inspect
import json
import time
import traceback
from pathlib import Path

from sqlalchemy import text
from sqlmodel import select

from .core.config import settings
from .db.models import Experiment, Forecast, jdumps, jloads, now
from .db.session import init_db, session_scope

LOG_TAIL_CHARS = 20_000


# --------------------------------------------------------------------------- timings

def timings_path() -> Path:
    return settings.cache_dir / "model_timings.json"


def read_timings() -> dict:
    try:
        return json.loads(timings_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def record_timings(summary: dict, cfg: dict) -> None:
    """Seconds per series per fit and per series per fold-prediction for each model variant (running mean)."""
    n_series = max(int(summary.get("n_cells") or 0), 1)
    n_folds = max(int(summary.get("n_origins") or 0), 1)
    freq = cfg.get("freq", "h")
    data = read_timings()
    for name, st in (summary.get("models") or {}).items():
        if st.get("status") != "done" or not st.get("n_fits"):
            continue
        fit = float(st.get("fit_time") or 0) / (n_series * st["n_fits"])
        pred = float(st.get("predict_time") or 0) / (n_series * n_folds)
        key = f"{name}|{freq}"
        old = data.get(key)
        if old:
            n = old["n_runs"]
            fit = (old["fit_per_series_per_fit"] * n + fit) / (n + 1)
            pred = (old["predict_per_series_per_fold"] * n + pred) / (n + 1)
            n += 1
        else:
            n = 1
        data[key] = {"fit_per_series_per_fit": fit, "predict_per_series_per_fold": pred, "n_runs": n,
                     "model": name, "freq": freq, "updated": now()}
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    timings_path().write_text(json.dumps(data, indent=1), encoding="utf-8")


# --------------------------------------------------------------------------- progress writer

class Reporter:
    """Collects progress events and log lines; flushes to the DB at most once per second."""

    def __init__(self, model_cls, job_id: str):
        self.cls, self.id = model_cls, job_id
        self.progress: dict = {"n_folds": 0, "variants": {}, "order": [], "percent": 0.0}
        self.log_lines: list[str] = []
        self.last = 0.0
        self.last_cancel_check = 0.0
        self.cancel = False

    def _percent(self) -> float:
        v = self.progress["variants"]
        n = self.progress.get("n_folds") or 0
        if not v or not n:
            return 0.0
        done = 0
        for s in v.values():
            done += n if s.get("status") in ("done", "skipped", "failed") else s.get("folds_done", 0)
        return round(100.0 * done / (n * len(v)), 1)

    def on_progress(self, e: dict) -> None:
        p = self.progress
        t = e.get("type")
        if t == "start":
            p["n_folds"] = e["n_folds"]
            p["order"] = list(e["variants"])
            p["variants"] = {v: {"status": "pending", "folds_done": 0, "n_folds": e["n_folds"]} for v in e["variants"]}
        elif t == "variant":
            keep = {k: e[k] for k in ("model", "family", "use_exog", "status", "error", "fit_time", "predict_time",
                                      "n_fits", "folds_done", "n_folds", "train_window", "missing_note") if k in e}
            p["variants"].setdefault(e["variant"], {}).update(keep)
        elif t == "fold":
            s = p["variants"].setdefault(e["variant"], {})
            s.update(status="running", folds_done=e["fold"], n_folds=e["n_folds"], fit_time=e["fit_time"],
                     predict_time=e["predict_time"], last_origin=e["origin"])
        p["percent"] = self._percent()
        p["updated"] = now()
        self.flush(force=t in ("start", "variant", "end"))

    def on_log(self, line: str) -> None:
        self.log_lines.append(line)
        self.flush()

    def flush(self, force: bool = False) -> None:
        t = time.monotonic()
        if not force and t - self.last < 1.0:
            return
        self.last = t
        log = "\n".join(self.log_lines)[-LOG_TAIL_CHARS:]
        with session_scope() as s:
            row = s.get(self.cls, self.id)
            if row is None:
                return
            if hasattr(row, "progress"):
                row.progress = jdumps(self.progress)
            row.log = log
            s.add(row)
            s.commit()

    def should_cancel(self) -> bool:
        t = time.monotonic()
        if t - self.last_cancel_check < 0.5:
            return self.cancel
        self.last_cancel_check = t
        with session_scope() as s:
            row = s.get(self.cls, self.id)
            self.cancel = bool(row is None or row.cancel_requested)
        return self.cancel


# --------------------------------------------------------------------------- job runners

def _claim(cls) -> str | None:
    """Atomically move the oldest queued job to running; returns its id."""
    table = cls.__tablename__
    with session_scope() as s:
        row = s.exec(select(cls).where(cls.status == "queued").order_by(cls.created)).first()
        if row is None:
            return None
        res = s.execute(text(f"UPDATE {table} SET status='running', started=:t WHERE id=:i AND status='queued'"),
                        {"t": now(), "i": row.id})
        s.commit()
        return row.id if res.rowcount == 1 else None


def _finish(cls, job_id: str, status: str, error: str | None, summary: dict | None, rep: Reporter,
            runtime: float | None = None) -> None:
    rep.flush(force=True)
    with session_scope() as s:
        row = s.get(cls, job_id)
        if row is None:
            return
        row.status, row.error, row.finished = status, error, now()
        if summary is not None:
            row.summary = jdumps(summary)
        if cls is Experiment:
            row.runtime_sec = runtime
            row.best_model = (summary or {}).get("best_model")
            row.progress = jdumps(rep.progress)
        s.add(row)
        s.commit()


def run_experiment_job(exp_id: str) -> str:
    from .evaluation.backtest import ExperimentConfig, run_experiment
    with session_scope() as s:
        cfg_d = jloads(s.get(Experiment, exp_id).config)
    rep = Reporter(Experiment, exp_id)
    out_dir = settings.experiments_dir / exp_id
    t0 = time.perf_counter()
    try:
        cfg = ExperimentConfig.from_dict(cfg_d)
        summary = run_experiment(cfg, out_dir, progress=rep.on_progress, should_cancel=rep.should_cancel,
                                 log=rep.on_log)
        status = summary.get("status", "done")
        _finish(Experiment, exp_id, status, None, summary, rep, time.perf_counter() - t0)
        try:
            record_timings(summary, cfg_d)
        except Exception:  # noqa: BLE001
            pass
        return status
    except Exception as e:  # noqa: BLE001
        rep.on_log(f"FAILED {type(e).__name__}: {e}")
        rep.on_log(traceback.format_exc(limit=6))
        _finish(Experiment, exp_id, "failed", f"{type(e).__name__}: {e}", None, rep, time.perf_counter() - t0)
        return "failed"


def run_forecast_job(fc_id: str) -> str:
    with session_scope() as s:
        cfg_d = jloads(s.get(Forecast, fc_id).config)
    rep = Reporter(Forecast, fc_id)
    out_dir = settings.forecasts_dir / fc_id
    try:
        try:
            from .forecasting import forecast as fmod
            run_forecast, cfg_cls = fmod.run_forecast, fmod.ForecastConfig
        except (ImportError, AttributeError) as e:
            raise RuntimeError("forecast mode is not available yet: forecast_platform.forecasting.forecast "
                               f"(run_forecast / ForecastConfig) is missing ({e})") from e
        if hasattr(cfg_cls, "from_dict"):
            cfg = cfg_cls.from_dict(cfg_d)
        else:
            fields = getattr(cfg_cls, "__dataclass_fields__", None)
            cfg = cfg_cls(**({k: v for k, v in cfg_d.items() if k in fields} if fields else cfg_d))
        out_dir.mkdir(parents=True, exist_ok=True)
        params = inspect.signature(run_forecast).parameters
        kwargs = {n: f for n, f in (("should_cancel", rep.should_cancel), ("log", rep.on_log)) if n in params}
        summary = run_forecast(cfg, out_dir, **kwargs)
        status = "cancelled" if rep.should_cancel() and not (out_dir / "forecast.parquet").exists() else "done"
        _finish(Forecast, fc_id, status, None, summary if isinstance(summary, dict) else None, rep)
        return status
    except Exception as e:  # noqa: BLE001
        rep.on_log(f"FAILED {type(e).__name__}: {e}")
        _finish(Forecast, fc_id, "failed", f"{type(e).__name__}: {e}", None, rep)
        return "failed"


def process_queue(max_jobs: int | None = None) -> int:
    """Run queued jobs one at a time until none is left (or max_jobs). Returns the number run."""
    init_db()
    n = 0
    while max_jobs is None or n < max_jobs:
        job = _claim(Experiment)
        if job:
            run_experiment_job(job)
            n += 1
            continue
        job = _claim(Forecast)
        if job:
            run_forecast_job(job)
            n += 1
            continue
        break
    return n


def recover_orphans() -> None:
    """A job left 'running' by a crashed worker is marked failed (single-worker design)."""
    with session_scope() as s:
        for cls in (Experiment, Forecast):
            for row in s.exec(select(cls).where(cls.status == "running")).all():
                row.status, row.error, row.finished = "failed", "worker stopped while the job was running", now()
                s.add(row)
        s.commit()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Forecast platform job worker")
    ap.add_argument("--once", action="store_true", help="process queued jobs, then exit")
    a = ap.parse_args(argv)
    settings.ensure_dirs()
    init_db()
    if a.once:
        print(f"processed {process_queue()} job(s)")
        return
    recover_orphans()
    print(f"worker started, polling every {settings.worker_poll_sec}s (db {settings.db_path})", flush=True)
    try:
        while True:
            if process_queue() == 0:
                time.sleep(settings.worker_poll_sec)
    except KeyboardInterrupt:
        print("worker stopped")


if __name__ == "__main__":
    main()
