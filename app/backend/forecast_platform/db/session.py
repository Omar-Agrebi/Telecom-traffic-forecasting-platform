"""Lazy SQLite engine (WAL, shared between the API and the worker process).

The engine is created on first use and re-created if `settings.storage_dir` changes
(tests point it at a temporary directory).
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from ..core.config import settings
from . import models  # noqa: F401  (register tables)

_lock = threading.Lock()
_state: dict = {"path": None, "engine": None}


def get_engine():
    path = str(settings.db_path)
    with _lock:
        if _state["engine"] is None or _state["path"] != path:
            if _state["engine"] is not None:
                _state["engine"].dispose()
            settings.db_path.parent.mkdir(parents=True, exist_ok=True)
            eng = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 30})

            @event.listens_for(eng, "connect")
            def _pragmas(dbapi_conn, _):  # noqa: ANN001
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA synchronous=NORMAL")
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()

            SQLModel.metadata.create_all(eng)
            _state.update(path=path, engine=eng)
        return _state["engine"]


def init_db() -> None:
    get_engine()


@contextmanager
def session_scope():
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s


def get_session():
    """FastAPI dependency."""
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s
