"""Command line interface (same engine as the API, no UI).

    python -m forecast_platform.cli benchmark --config configs/standard.yaml --out storage/cli_runs/<name>
    python -m forecast_platform.cli forecast --model lightgbm --horizon 24
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from .core.config import settings
from .data import loaders


def _print_table(df: pd.DataFrame, cols: list[str], n: int = 12) -> None:
    cols = [c for c in cols if c in df.columns]
    with pd.option_context("display.width", 160, "display.max_columns", 20, "display.float_format", "{:.3f}".format):
        print(df[cols].head(n).to_string(index=False))


def cmd_benchmark(a) -> int:
    from .evaluation.backtest import ExperimentConfig, run_experiment
    cfg = ExperimentConfig.from_yaml(a.config)
    if a.models:
        cfg.models = a.models.split(",")
    if a.n_cells:
        cfg.n_cells = a.n_cells
    if a.name:
        cfg.name = a.name
    out = Path(a.out or settings.storage_dir / "cli_runs" / cfg.name)
    settings.ensure_dirs()
    loaders.register_builtin()

    def progress(e):
        if e["type"] == "variant" and e.get("status") in ("done", "failed", "skipped"):
            msg = e.get("error") or f"fit {e['fit_time']:.1f}s predict {e['predict_time']:.1f}s"
            print(f"  {e['variant']:<22} {e['status']:<8} {msg[:110]}", flush=True)

    print(f"benchmark '{cfg.name}' -> {out}")
    summary = run_experiment(cfg, out, progress=progress)
    lb = pd.read_csv(out / "leaderboard.csv") if (out / "leaderboard.csv").exists() else pd.DataFrame()
    print(f"\n{summary['n_cells']} cells, {summary['n_origins']} origins, runtime {summary['runtime_sec']} s")
    if len(lb):
        _print_table(lb, ["model", "status", "mase", "mase_median", "mean_rank", "wape", "smape", "rmse",
                          "pinball", "coverage", "skill", "dm_pvalue", "fit_time", "predict_time"], n=30)
    print(f"best (mean rank): {summary['best_model']}; beats baseline: {summary['beats_baseline']}")
    if a.report and len(lb):
        from .reports.html_report import build_report
        print(f"HTML report: {build_report(out, figures_dir=out / 'figures')}")
    return 0


def cmd_forecast(a) -> int:
    from .forecasting.forecast import ForecastConfig, run_forecast
    settings.ensure_dirs()
    loaders.register_builtin()
    cfg = ForecastConfig(model=a.model, horizon=a.horizon, freq=a.freq, cutoff=a.cutoff,
                         threshold=a.threshold, n_cells=a.n_cells)
    out = Path(a.out or settings.storage_dir / "cli_runs" / f"forecast_{a.model}")
    res = run_forecast(cfg, out)
    print(json.dumps({k: v for k, v in res.items() if k not in ("alerts",)}, indent=2, default=str)[:3000])
    al = pd.read_csv(out / "alerts.csv") if (out / "alerts.csv").exists() else pd.DataFrame()
    print(f"\n{len(al)} cells with an alert (P90 load > {a.threshold:.0%})")
    if len(al):
        _print_table(al, ["cell_id", "area_type", "first_crossing", "peak_load_p90", "prob_exceed"], n=10)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="forecast_platform.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("benchmark", help="run a backtest from a YAML config")
    b.add_argument("--config", required=True)
    b.add_argument("--out")
    b.add_argument("--models", help="comma-separated override of the model list")
    b.add_argument("--n-cells", type=int)
    b.add_argument("--name")
    b.add_argument("--report", action="store_true", help="also write report.html")
    f = sub.add_parser("forecast", help="forward forecast with capacity alerts")
    f.add_argument("--model", default="lightgbm")
    f.add_argument("--horizon", type=int, default=24)
    f.add_argument("--freq", default="h")
    f.add_argument("--cutoff", default=None)
    f.add_argument("--threshold", type=float, default=0.8)
    f.add_argument("--n-cells", type=int, default=None)
    f.add_argument("--out")
    a = p.parse_args(argv)
    return {"benchmark": cmd_benchmark, "forecast": cmd_forecast}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
