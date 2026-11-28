"""Self-contained HTML report of an experiment (Jinja2 + matplotlib figures embedded as PNG).

    from forecast_platform.reports.html_report import build_report
    build_report(Path("storage/experiments/<id>"))   # -> <dir>/report.html
"""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from jinja2 import Template  # noqa: E402

from ..evaluation import metrics as M  # noqa: E402
from ..evaluation.backtest import covariate_gain, leaderboard  # noqa: E402
from ..evaluation.segments import SEGMENTS  # noqa: E402

ORANGE = "#ff7900"
GREY = "#8a8a8a"

TEMPLATE = Template("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ name }} - forecasting benchmark</title>
<style>
 :root { --fg:#1d1d1f; --muted:#6b6b70; --line:#e4e4e7; --accent:#ff7900; --bg:#fff; --soft:#fff4eb; }
 body { font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; color:var(--fg); background:var(--bg);
        max-width: 1100px; margin: 0 auto; padding: 24px 16px 64px; line-height: 1.45; }
 h1 { font-size: 26px; margin: 0 0 4px; } h2 { font-size: 19px; margin-top: 36px; border-bottom: 2px solid var(--accent); padding-bottom: 4px; }
 .muted { color: var(--muted); } table { border-collapse: collapse; width: 100%; font-size: 13px; margin: 8px 0; }
 th, td { padding: 5px 8px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
 th:first-child, td:first-child { text-align: left; } th { background: #fafafa; font-weight: 600; }
 tr.base td { background: var(--soft); font-weight: 600; } .badge { background: #e6f4ea; color: #137333; padding: 1px 6px; border-radius: 8px; font-size: 11px; }
 .fail { color: #b3261e; } img { max-width: 100%; } .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
 @media (max-width: 760px) { .grid { grid-template-columns: 1fr; } } .scroll { overflow-x: auto; }
 code { background: #f4f4f5; padding: 1px 4px; border-radius: 4px; }
</style></head><body>
<h1>{{ name }}</h1>
<div class="muted">Dataset <b>{{ dataset }}</b> · target <code>{{ target }}</code> · freq {{ freq }} · horizon {{ horizon }} steps ·
 {{ n_cells }} cells · {{ n_origins }} origins ({{ first_origin }} → {{ last_origin }}), {{ n_refits }} refits · run time {{ runtime }} s · created {{ created }}</div>

<h2>Leaderboard</h2>
<p class="muted">MASE: per-cell MAE scaled by the in-sample weekly seasonal-naive MAE on each fold's training data, then mean (and median) across cells.
Skill = 1 − MAE / MAE(seasonal naive) on the same points. Coverage = share of actuals inside P10–P90 (target 80%). Outage slots are excluded.</p>
<div class="scroll"><table><tr>{% for c in lb_cols %}<th>{{ c }}</th>{% endfor %}</tr>
{% for r in lb %}<tr class="{{ 'base' if r.is_baseline else '' }}">{% for c in lb_cols %}<td>{{ r[c] }}</td>{% endfor %}</tr>{% endfor %}
</table></div>
{% if failed %}<p class="fail">Failed or skipped: {% for f in failed %}<br><b>{{ f.model }}</b> ({{ f.status }}): {{ f.error }}{% endfor %}</p>{% endif %}

<div class="grid"><div><img src="data:image/png;base64,{{ fig_mase }}"></div><div><img src="data:image/png;base64,{{ fig_box }}"></div>
<div><img src="data:image/png;base64,{{ fig_scatter }}"></div><div><img src="data:image/png;base64,{{ fig_horizon }}"></div></div>

{% if gain %}<h2>Covariate study</h2><table><tr><th>model</th><th>MASE univariate</th><th>MASE with covariates</th><th>gain</th><th>gain %</th></tr>
{% for g in gain %}<tr><td>{{ g.model }}</td><td>{{ g.mase_univariate }}</td><td>{{ g.mase_covariates }}</td><td>{{ g.gain }}</td><td>{{ g.gain_pct }}</td></tr>{% endfor %}</table>{% endif %}

<h2>Metrics by segment (MASE)</h2>
<div class="scroll"><table><tr><th>segment</th><th>value</th><th>points</th>{% for m in models %}<th>{{ m }}</th>{% endfor %}</tr>
{% for r in seg %}<tr><td>{{ r.segment }}</td><td>{{ r.value }}</td><td>{{ r.points }}</td>{% for m in models %}<td>{{ r[m] }}</td>{% endfor %}</tr>{% endfor %}
</table></div>

<h2>Example forecasts</h2>
{% for f in fig_cells %}<img src="data:image/png;base64,{{ f }}">{% endfor %}

<h2>Configuration</h2>
<div class="scroll"><table>{% for k, v in config %}<tr><td>{{ k }}</td><td style="text-align:left">{{ v }}</td></tr>{% endfor %}</table></div>
<p class="muted">Library versions: {{ versions }}<br>Data file hash: <code>{{ data_hash }}</code></p>
</body></html>""")


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def _fmt(v, nd=3):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "–"
    if isinstance(v, (bool, np.bool_)):
        return "yes" if v else ""
    if isinstance(v, (float, np.floating)):
        return f"{v:.{nd}f}"
    return str(v)


def build_report(exp_dir: Path, name: str | None = None, figures_dir: Path | None = None) -> Path:
    exp_dir = Path(exp_dir)
    conf = json.loads((exp_dir / "config.json").read_text(encoding="utf-8"))
    summ = json.loads((exp_dir / "summary.json").read_text(encoding="utf-8"))
    cfg = conf["experiment"]
    pts = pd.read_parquet(exp_dir / "forecasts.parquet")
    pts["model"] = pts["model"].astype(str)
    lb = leaderboard(pts, summ["models"], cfg["baseline"], cfg["horizon"])
    ok = lb[lb["status"] == "done"].copy()
    models = ok.sort_values("mase")["model"].tolist()
    colors = {m: (GREY if m == cfg["baseline"] else ORANGE) for m in models}

    # figures
    fig, ax = plt.subplots(figsize=(5.4, 3.6))
    o = ok.sort_values("mase")
    ax.barh(o["model"], o["mase"], color=[colors[m] for m in o["model"]])
    ax.axvline(float(ok.loc[ok.model == cfg["baseline"], "mase"].iloc[0]) if (ok.model == cfg["baseline"]).any() else 1,
               color="#333", lw=0.8, ls="--")
    ax.invert_yaxis(); ax.set_xlabel("MASE (lower is better)"); ax.set_title("MASE by model")
    fig_mase = _png(fig)

    pc = M.per_cell_metrics(pts[pts["model"].isin(models)])
    fig, ax = plt.subplots(figsize=(5.4, 3.6))
    data = [pc.loc[pc.model == m, "mase"].dropna().to_numpy() for m in models]
    ax.boxplot(data, orientation="horizontal", tick_labels=models, showfliers=False, patch_artist=True,
               boxprops=dict(facecolor="#ffe3cc"), medianprops=dict(color="#333"))
    ax.invert_yaxis(); ax.set_xlabel("per-cell MASE"); ax.set_title("Per-cell MASE distribution")
    fig_box = _png(fig)

    fig, ax = plt.subplots(figsize=(5.4, 3.6))
    rt = (ok["fit_time"] + ok["predict_time"]).clip(lower=0.01)
    ax.scatter(rt, ok["mase"], c=[colors[m] for m in ok["model"]], s=40)
    for m, x, y in zip(ok["model"], rt, ok["mase"]):
        ax.annotate(m, (x, y), fontsize=7, xytext=(3, 3), textcoords="offset points")
    ax.set_xscale("log"); ax.set_xlabel("total fit + predict time (s, log)"); ax.set_ylabel("MASE")
    ax.set_title("Accuracy vs runtime")
    fig_scatter = _png(fig)

    fig, ax = plt.subplots(figsize=(5.4, 3.6))
    pv = pts[np.isfinite(pts["y"]) & pts["model"].isin(models)].assign(
        sae=lambda d: (d.y - d.p50).abs() / d.scale.where(d.scale > 0))
    hz = pv.groupby(["step", "model"])["sae"].mean().unstack()
    for m in models:
        ax.plot(hz.index, hz[m], color=colors[m], lw=2 if m == cfg["baseline"] else 1, alpha=0.9, label=m)
    ax.set_xlabel("horizon step"); ax.set_ylabel("scaled MAE"); ax.set_title("Error by horizon step")
    ax.legend(fontsize=6, ncol=2)
    fig_horizon = _png(fig)

    # segment table
    seg_rows = []
    for dim in SEGMENTS:
        for val, g in pts.groupby(dim, observed=True):
            e = M.evaluate(g, cfg["baseline"]).set_index("model")
            r = {"segment": dim, "value": str(val), "points": int(np.isfinite(g[g.model == models[0]]["y"]).sum()) if models else 0}
            for m in models:
                r[m] = _fmt(e["mase"].get(m, np.nan))
            seg_rows.append(r)

    # example cell charts: best cell, median, worst for the best model
    fig_cells = []
    best = summ.get("best_model") or (models[0] if models else None)
    if best is not None and len(pc):
        b = pc[pc.model == best].sort_values("mase")
        picks = [b.iloc[len(b) // 2]["unique_id"]] if len(b) else []
        origin = sorted(pts["origin"].unique())[len(pts["origin"].unique()) // 2]
        for uid in picks:
            g = pts[(pts.unique_id == uid)]
            fig, ax = plt.subplots(figsize=(10, 3.2))
            a = g[g.model == best].sort_values("ds")
            ax.plot(a["ds"], a["y"], color="#222", lw=1, label="actual")
            for m, col in ((best, ORANGE), (cfg["baseline"], GREY)):
                gm = g[g.model == m].sort_values("ds")
                for o_ in gm["origin"].unique():
                    x = gm[gm.origin == o_]
                    ax.plot(x["ds"], x["p50"], color=col, lw=1, label=m if o_ == gm["origin"].unique()[0] else None)
                    if m == best:
                        ax.fill_between(x["ds"], x["p10"], x["p90"], color=col, alpha=0.18, lw=0)
            ax.set_title(f"Cell {uid} (median-MASE cell for {best}): P50 and P10–P90 band, all origins")
            ax.legend(fontsize=8)
            fig_cells.append(_png(fig))

    lb_cols = ["model", "status", "covariates", "mase", "mase_median", "mean_rank", "wape", "smape", "rmse",
               "pinball", "coverage", "skill", "dm_pvalue", "beats_baseline", "fit_time", "predict_time", "train_window"]
    lb_rows = []
    for r in lb.to_dict("records"):
        row = {c: _fmt(r.get(c)) for c in lb_cols}
        row["is_baseline"] = bool(r.get("is_baseline"))
        if r.get("beats_baseline") and not row["is_baseline"]:
            row["beats_baseline"] = "beats baseline"
        lb_rows.append(row)
    gain = [{k: _fmt(v, 3) for k, v in g.items()} for g in covariate_gain(lb).to_dict("records")]
    failed = [r for r in lb.to_dict("records") if r["status"] != "done"]
    flat = [(k, json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in cfg.items()]
    html = TEMPLATE.render(
        name=name or cfg.get("name", exp_dir.name), dataset=conf["dataset"].get("name"), target=cfg["target"],
        freq=cfg["freq"], horizon=cfg["horizon"], n_cells=summ["n_cells"], n_origins=summ["n_origins"],
        n_refits=summ["n_refits"], first_origin=summ["first_origin"], last_origin=summ["last_origin"],
        runtime=summ["runtime_sec"], created=conf.get("created"), lb=lb_rows, lb_cols=lb_cols, failed=failed,
        fig_mase=fig_mase, fig_box=fig_box, fig_scatter=fig_scatter, fig_horizon=fig_horizon, gain=gain,
        seg=seg_rows, models=models, fig_cells=fig_cells, config=flat,
        versions=", ".join(f"{k} {v}" for k, v in conf["library_versions"].items() if v),
        data_hash=conf.get("data_file_hash"))
    out = exp_dir / "report.html"
    out.write_text(html, encoding="utf-8")
    if figures_dir:
        figures_dir.mkdir(parents=True, exist_ok=True)
        for nm, b64 in (("mase", fig_mase), ("box", fig_box), ("scatter", fig_scatter), ("horizon", fig_horizon)):
            (figures_dir / f"{nm}.png").write_bytes(base64.b64decode(b64))
    return out


# --------------------------------------------------------------------------- forecast report

FC_TEMPLATE = Template("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Forecast {{ fid }} - capacity report</title>
<style>
 :root { --fg:#1d1d1f; --muted:#6b6b70; --line:#e4e4e7; --accent:#ff7900; --bg:#fff; }
 body { font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; color:var(--fg); background:var(--bg);
        max-width: 1100px; margin: 0 auto; padding: 24px 16px 64px; line-height: 1.45; }
 h1 { font-size: 26px; margin: 0 0 4px; } h2 { font-size: 19px; margin-top: 32px; border-bottom: 2px solid var(--accent); padding-bottom: 4px; }
 .muted { color: var(--muted); } .kpis { display:grid; grid-template-columns: repeat(auto-fit, minmax(170px,1fr)); gap:10px; margin:16px 0; }
 .kpi { border:1px solid var(--line); border-radius:8px; padding:10px 12px; } .kpi b { display:block; font-size:20px; }
 .kpi span { font-size:12px; color:var(--muted); }
 table { border-collapse: collapse; width: 100%; font-size: 13px; margin: 8px 0; }
 th, td { padding: 5px 8px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
 th:first-child, td:first-child { text-align: left; } th { background: #fafafa; font-weight: 600; }
 .sev { padding: 1px 7px; border-radius: 8px; font-size: 11px; font-weight: 600; }
 .critical { background:#fdecea; color:#b3261e; } .warning { background:#fff4e0; color:#8a4b00; } .ok { background:#e6f4ea; color:#137333; }
 img { max-width: 100%; } .scroll { overflow-x: auto; } code { background: #f4f4f5; padding: 1px 4px; border-radius: 4px; }
</style></head><body>
<h1>Forecast and capacity alerts</h1>
<div class="muted">Forecast <code>{{ fid }}</code> · dataset <b>{{ dataset }}</b> · model <b>{{ model }}</b> · freq {{ freq }} · horizon {{ horizon }} steps ·
 origin {{ origin }} · created {{ created }}</div>
<div class="kpis">
{% for k in kpis %}<div class="kpi"><b>{{ k.value }}</b><span>{{ k.label }}</span></div>{% endfor %}
</div>
<p class="muted">An alert is raised when the P90 load of a cell exceeds {{ thr }} of its capacity at any future step.
P(exceed) assumes a split-normal distribution fitted to P10/P50/P90.</p>

<h2>Alerts ({{ n_alerts }})</h2>
{% if rows %}<div class="scroll"><table><tr><th>cell</th><th>severity</th><th>area</th><th>first crossing</th><th>steps over</th><th>peak time</th><th>peak P50</th><th>peak P90</th><th>P(exceed)</th></tr>
{% for r in rows %}<tr><td>{{ r.cell_id }}</td><td><span class="sev {{ r.sev }}">{{ r.sev }}</span></td><td>{{ r.area_type }}</td><td>{{ r.first_crossing }}</td><td>{{ r.hours_over }}</td>
<td>{{ r.peak_time }}</td><td>{{ r.p50 }}</td><td>{{ r.p90 }}</td><td>{{ r.prob }}</td></tr>{% endfor %}</table></div>
<p class="muted">Showing the {{ rows|length }} highest-risk cells of {{ n_cells }}.</p>{% else %}<p>No alerts table available.</p>{% endif %}

<h2>Forecasts of the highest-risk cells</h2>
{% for f in figs %}<img src="data:image/png;base64,{{ f }}" alt="forecast chart">{% endfor %}

<h2>Configuration</h2>
<div class="scroll"><table>{% for k, v in config %}<tr><td>{{ k }}</td><td style="text-align:left">{{ v }}</td></tr>{% endfor %}</table></div>
</body></html>""")


def _severity(alert: bool, prob: float, p90: float) -> str:
    if not alert:
        return "ok"
    return "critical" if (prob >= 0.5 or p90 >= 1.0) else "warning"


def build_forecast_report(fc_dir: Path, fid: str, row_config: dict, dataset: str, created: str | None = None,
                          n_charts: int = 4) -> str:
    """Self-contained HTML (matplotlib charts embedded as PNG) for a finished forecast job directory."""
    fc_dir = Path(fc_dir)
    pts = pd.read_parquet(fc_dir / "forecast.parquet")
    summ = json.loads((fc_dir / "summary.json").read_text(encoding="utf-8")) if (fc_dir / "summary.json").exists() else {}
    al = pd.read_csv(fc_dir / "alerts.csv") if (fc_dir / "alerts.csv").exists() else pd.DataFrame()
    thr = float(row_config.get("threshold_pct") or summ.get("threshold") or 0.8)
    freq = row_config.get("freq", summ.get("freq", "h"))
    if len(al):
        al = al.sort_values(["alert", "prob_exceed", "peak_load_p90"], ascending=False)
    rows = [{"cell_id": r["cell_id"], "sev": _severity(bool(r["alert"]), float(r["prob_exceed"]), float(r["peak_load_p90"])),
             "area_type": r.get("area_type", ""),
             "first_crossing": r["first_crossing"] if isinstance(r["first_crossing"], str) else "–",
             "hours_over": int(r["hours_over"]), "peak_time": r["peak_time"], "p50": f"{100 * r['peak_load_p50']:.1f} %",
             "p90": f"{100 * r['peak_load_p90']:.1f} %", "prob": f"{100 * r['prob_exceed']:.1f} %"}
            for r in al.head(40).to_dict("records")]
    n_alerts = int(al["alert"].astype(bool).sum()) if len(al) else 0

    tot = pts.groupby("ds")[["p10", "p50", "p90"]].sum()
    peak_ts = tot["p50"].idxmax() if len(tot) else None
    mid = pts["p50"].abs().clip(lower=1e-9)
    band = float(((pts["p90"] - pts["p10"]) / mid).median() * 100) if len(pts) else float("nan")
    top_load = float(al["peak_load_p90"].max()) if len(al) else float("nan")
    kpis = [
        {"label": "Forecast peak traffic (all cells, P50)", "value": f"{tot['p50'].max():,.0f} MB" if len(tot) else "–"},
        {"label": "Peak time", "value": str(peak_ts) if peak_ts is not None else "–"},
        {"label": "Highest cell load (P90)", "value": f"{100 * top_load:.1f} %" if np.isfinite(top_load) else "–"},
        {"label": f"Cells at risk (P90 > {thr:.0%})", "value": f"{n_alerts} / {len(al) or summ.get('n_cells', '–')}"},
        {"label": "Median band width (P90-P10)/P50", "value": f"{band:.0f} %" if np.isfinite(band) else "–"},
        {"label": "Model", "value": str(summ.get("model", row_config.get("model", "")))},
    ]

    figs = []
    cells = al["cell_id"].head(n_charts).tolist() if len(al) else pts["unique_id"].drop_duplicates().head(n_charts).tolist()
    for uid in cells:
        g = pts[pts["unique_id"] == uid].sort_values("ds")
        if g.empty or "load_p90" not in g:
            continue
        fig, ax = plt.subplots(figsize=(10, 3.0))
        ax.fill_between(g["ds"], 100 * g["load_p10"], 100 * g["load_p90"], color=ORANGE, alpha=0.2, lw=0, label="P10-P90")
        ax.plot(g["ds"], 100 * g["load_p50"], color=ORANGE, lw=1.6, label="P50")
        ax.axhline(100 * thr, color="#b3261e", ls="--", lw=1, label=f"threshold {thr:.0%}")
        ax.set_ylabel("load (% of capacity)")
        ax.set_title(f"Cell {uid}")
        ax.legend(fontsize=8, ncol=3)
        ax.grid(alpha=0.25)
        fig.autofmt_xdate()
        figs.append(_png(fig))

    flat = [(k, json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in row_config.items()]
    return FC_TEMPLATE.render(fid=fid, dataset=dataset, model=summ.get("model", row_config.get("model")), freq=freq,
                              horizon=summ.get("horizon", row_config.get("horizon")), origin=summ.get("origin", "–"),
                              created=created or "–", kpis=kpis, thr=f"{thr:.0%}", n_alerts=n_alerts, rows=rows,
                              n_cells=len(al) or summ.get("n_cells", 0), figs=figs, config=flat)
