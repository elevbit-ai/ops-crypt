"""Progresso real de operacoes longas — percentual + detalhes internos."""

from __future__ import annotations

import threading
import time
from typing import Any

_lock = threading.Lock()
_state: dict[str, Any] = {
    "active": False,
    "operation": "",
    "percent": 0.0,
    "step": "",
    "detail": "",
    "logs": [],
    "started_at": None,
    "finished_at": None,
    "success": None,
    "error": None,
}


def _now() -> str:
    return time.strftime("%H:%M:%S")


def reset() -> None:
    with _lock:
        _state.update(
            {
                "active": False,
                "operation": "",
                "percent": 0.0,
                "step": "",
                "detail": "",
                "logs": [],
                "started_at": None,
                "finished_at": None,
                "success": None,
                "error": None,
            }
        )


def start(operation: str, detail: str = "") -> None:
    with _lock:
        _state.update(
            {
                "active": True,
                "operation": operation,
                "percent": 0.0,
                "step": "Iniciando",
                "detail": detail,
                "logs": [f"[{_now()}] {operation} iniciado"],
                "started_at": _now(),
                "finished_at": None,
                "success": None,
                "error": None,
            }
        )


def update(percent: float, step: str, detail: str = "") -> None:
    pct = max(0.0, min(100.0, float(percent)))
    with _lock:
        _state["percent"] = round(pct, 1)
        _state["step"] = step
        if detail:
            _state["detail"] = detail


def log(message: str) -> None:
    line = f"[{_now()}] {message}"
    with _lock:
        logs = list(_state.get("logs", []))
        logs.append(line)
        _state["logs"] = logs[-80:]
        _state["detail"] = message


def finish(success: bool = True, error: str | None = None) -> None:
    with _lock:
        _state["active"] = False
        _state["percent"] = 100.0 if success else _state.get("percent", 0)
        _state["step"] = "Concluido" if success else "Erro"
        _state["finished_at"] = _now()
        _state["success"] = success
        _state["error"] = error
        if error:
            _state["logs"] = list(_state.get("logs", [])) + [f"[{_now()}] ERRO: {error}"]


def get_state() -> dict[str, Any]:
    with _lock:
        return dict(_state)