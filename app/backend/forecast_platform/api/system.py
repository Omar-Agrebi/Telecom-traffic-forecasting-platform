"""Health, models, calendar and system information."""
from __future__ import annotations

import os
import platform
import time

from fastapi import APIRouter

from ..core.config import settings
from ..data.calendar import load_calendar
from ..evaluation.backtest import library_versions
from ..models import registry
from .util import clean

router = APIRouter(tags=["system"])
STATE: dict = {"builtin_error": None}
_cache: dict = {}


def _cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


@router.get("/health")
def health():
    err = STATE["builtin_error"]
    return {"status": "ok", "builtin_dataset": {"available": err is None, "message": err},
            "storage_dir": str(settings.storage_dir)}


@router.get("/models")
def models():
    return registry.list_models()


@router.get("/calendar")
def calendar():
    return clean(load_calendar().to_dict())


def _cpu_name() -> str:
    try:
        if platform.system() == "Windows":
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except Exception:  # noqa: BLE001
        pass
    return platform.processor() or platform.machine()


def _gpu() -> dict:
    try:
        import torch
        if torch.cuda.is_available():
            return {"cuda": True, "device": torch.cuda.get_device_name(0), "torch": torch.__version__}
        return {"cuda": False, "device": None, "torch": torch.__version__}
    except Exception as e:  # noqa: BLE001
        return {"cuda": False, "device": None, "torch": None, "note": f"torch not importable ({type(e).__name__})"}


def _dir_size(p) -> int:
    total = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


@router.get("/system")
def system(check_apis: bool = True, gpu: bool = True):
    import psutil
    from ..data.weather import api_status
    vm = psutil.virtual_memory()
    return {
        "versions": library_versions(),
        "cpu": {"name": _cpu_name(), "logical_cores": os.cpu_count(), "physical_cores": psutil.cpu_count(logical=False),
                "n_jobs": settings.n_jobs},
        "ram": {"total_gb": round(vm.total / 1e9, 1), "available_gb": round(vm.available / 1e9, 1)},
        "gpu": _cached("gpu", 3600, _gpu) if gpu else None,
        "weather_api": _cached("weather", 120, api_status) if check_apis else None,
        "storage": {"dir": str(settings.storage_dir),
                    "size_mb": round(_cached("storage", 20, lambda: _dir_size(settings.storage_dir)) / 1e6, 1)},
        "builtin_dataset_error": STATE["builtin_error"],
    }
