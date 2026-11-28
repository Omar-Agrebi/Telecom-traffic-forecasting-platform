"""Registry of model adapters with capabilities and parameter presets.

Adapters are imported lazily, so a model whose library is missing is reported as
"unavailable" with the import error instead of breaking the platform.
"""
from __future__ import annotations

import importlib
from dataclasses import asdict, dataclass, field


@dataclass
class ModelInfo:
    name: str
    label: str
    family: str
    module: str
    cls: str
    supports_exog: bool
    supports_quantiles: bool
    is_global: bool
    quantile_source: str
    library: str
    presets: dict = field(default_factory=dict)   # fast / standard -> params
    param_schema: dict = field(default_factory=dict)
    optional: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("module")
        d.pop("cls")
        d["available"], d["unavailable_reason"] = availability(self.name)
        return d


FAMILY_ORDER = ["baseline", "statistical", "machine_learning", "deep_learning", "foundation"]

REGISTRY: dict[str, ModelInfo] = {}


def register(info: ModelInfo) -> None:
    REGISTRY[info.name] = info


register(ModelInfo(
    name="seasonal_naive", label="Seasonal naive (weekly)", family="baseline",
    module="forecast_platform.models.baseline", cls="SeasonalNaive",
    supports_exog=False, supports_quantiles=True, is_global=False,
    quantile_source="empirical residual quantiles", library="numpy (matches statsforecast SeasonalNaive)",
    presets={"fast": {"season": "weekly"}, "standard": {"season": "weekly"}},
    param_schema={"season": {"type": "enum", "values": ["weekly", "daily"], "default": "weekly"}},
))

register(ModelInfo(
    name="auto_arima", label="AutoARIMA (daily season)", family="statistical",
    module="forecast_platform.models.statistical", cls="AutoARIMAModel",
    supports_exog=True, supports_quantiles=True, is_global=False,
    quantile_source="80% prediction interval", library="statsforecast",
    # approximation=True: CSS-based order search, ~8x faster than exact ML with the same accuracy
    # (one 8-week series: 3.5 s vs 29 s, MAE 540 vs 538)
    presets={"fast": {"season": "daily", "approximation": True, "max_p": 3, "max_q": 3, "max_P": 1, "max_Q": 1},
             "standard": {"season": "daily", "approximation": True}},
    param_schema={"season": {"type": "enum", "values": ["daily"], "default": "daily",
                             "note": "weekly (m=168) SARIMA is too slow: >10 min per series"}},
))
register(ModelInfo(
    name="auto_ets", label="AutoETS (daily season)", family="statistical",
    module="forecast_platform.models.statistical", cls="AutoETSModel",
    supports_exog=False, supports_quantiles=True, is_global=False,
    quantile_source="80% prediction interval", library="statsforecast",
    presets={"fast": {"season": "daily"}, "standard": {"season": "daily"}},
    param_schema={"season": {"type": "enum", "values": ["daily"], "default": "daily",
                             "note": "statsforecast ETS allows seasonal periods up to 24"}},
))
register(ModelInfo(
    name="prophet", label="Prophet", family="statistical",
    module="forecast_platform.models.prophet_model", cls="ProphetModel",
    supports_exog=True, supports_quantiles=True, is_global=False,
    quantile_source="80% uncertainty interval", library="prophet",
    presets={"fast": {"uncertainty_samples": 200}, "standard": {"uncertainty_samples": 500}},
    param_schema={"changepoint_prior_scale": {"type": "float", "default": 0.05},
                  "seasonality_mode": {"type": "enum", "values": ["additive", "multiplicative"], "default": "additive"}},
))

# --- M4: global machine-learning models (adapter: models/ml.py) ---
register(ModelInfo(
    name="lightgbm", label="LightGBM (global)", family="machine_learning",
    module="forecast_platform.models.ml", cls="LightGBMModel",
    supports_exog=True, supports_quantiles=True, is_global=True,
    quantile_source="conformal intervals (mlforecast)", library="mlforecast + lightgbm",
    presets={"fast": {"n_estimators": 200, "learning_rate": 0.1, "num_leaves": 31, "min_child_samples": 20,
                      "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8, "n_windows": 14},
             "standard": {"n_estimators": 500, "learning_rate": 0.05, "num_leaves": 63, "min_child_samples": 20,
                          "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8, "n_windows": 28}},
    param_schema={"n_estimators": {"type": "int", "default": 500}, "learning_rate": {"type": "float", "default": 0.05},
                  "num_leaves": {"type": "int", "default": 63},
                  "n_windows": {"type": "int", "default": 28, "note": "conformal calibration windows of h steps"}},
))
register(ModelInfo(
    name="xgboost", label="XGBoost (global)", family="machine_learning",
    module="forecast_platform.models.ml", cls="XGBoostModel",
    supports_exog=True, supports_quantiles=True, is_global=True,
    quantile_source="conformal intervals (mlforecast)", library="mlforecast + xgboost",
    presets={"fast": {"n_estimators": 200, "learning_rate": 0.1, "max_depth": 6, "min_child_weight": 1.0,
                      "subsample": 0.8, "colsample_bytree": 0.8, "n_windows": 14},
             "standard": {"n_estimators": 500, "learning_rate": 0.05, "max_depth": 8, "min_child_weight": 1.0,
                          "subsample": 0.8, "colsample_bytree": 0.8, "n_windows": 28}},
    param_schema={"n_estimators": {"type": "int", "default": 500}, "learning_rate": {"type": "float", "default": 0.05},
                  "max_depth": {"type": "int", "default": 8},
                  "n_windows": {"type": "int", "default": 28, "note": "conformal calibration windows of h steps"}},
))
DEEP_PRESETS = {
    # "preset" selects the module's architecture (fast = smaller LSTM/GRU); max_steps with early stopping
    "fast": {"preset": "fast", "max_steps": 500, "val_check_steps": 50, "early_stop_patience_steps": 3,
             "learning_rate": 1e-3, "batch_size": 32, "windows_batch_size": 256, "val_days": 7},
    "standard": {"preset": "standard", "max_steps": 1500, "val_check_steps": 100, "early_stop_patience_steps": 5,
                 "learning_rate": 1e-3, "batch_size": 32, "windows_batch_size": 256, "val_days": 7},
}

# --- M5: deep learning (adapter: models/deep.py) and foundation (models/foundation.py) ---
for _n, _l, _c, _opt in [("lstm", "LSTM", "LSTMModel", False), ("gru", "GRU", "GRUModel", False),
                          ("nbeatsx", "N-BEATSx", "NBEATSxModel", True), ("patchtst", "PatchTST", "PatchTSTModel", True)]:
    register(ModelInfo(
        name=_n, label=_l, family="deep_learning", module="forecast_platform.models.deep", cls=_c,
        supports_exog=_n != "patchtst", supports_quantiles=True, is_global=True,
        quantile_source="multi-quantile loss (neuralforecast MQLoss)", library="neuralforecast (PyTorch)",
        presets=DEEP_PRESETS, optional=_opt,
        param_schema={"max_steps": {"type": "int", "default": 1500}, "learning_rate": {"type": "float", "default": 1e-3},
                      "cat_mode": {"type": "enum", "values": ["embedding", "onehot"], "default": "embedding"}},
    ))
register(ModelInfo(
    name="chronos_bolt", label="Chronos-Bolt small (zero-shot)", family="foundation",
    module="forecast_platform.models.foundation", cls="ChronosBoltModel",
    supports_exog=False, supports_quantiles=True, is_global=True,
    quantile_source="native quantiles", library="chronos-forecasting",
    presets={"fast": {"batch_size": 256}, "standard": {"batch_size": 256}}, optional=True,
))


def get_info(name: str) -> ModelInfo:
    if name not in REGISTRY:
        raise KeyError(f"unknown model {name}; available: {sorted(REGISTRY)}")
    return REGISTRY[name]


def availability(name: str) -> tuple[bool, str | None]:
    info = get_info(name)
    try:
        importlib.import_module(info.module)
        return True, None
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def create(name: str, preset: str = "standard", overrides: dict | None = None):
    info = get_info(name)
    mod = importlib.import_module(info.module)
    cls = getattr(mod, info.cls)
    params = dict(info.presets.get(preset, info.presets.get("standard", {})))
    params.update(overrides or {})
    model = cls(params)
    model.name = name
    return model


def list_models() -> list[dict]:
    return [REGISTRY[n].to_dict() for n in sorted(REGISTRY, key=lambda n: (FAMILY_ORDER.index(REGISTRY[n].family), n))]
