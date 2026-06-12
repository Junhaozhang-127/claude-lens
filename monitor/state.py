"""State file read/write, normalization, and UI data formatting.

Phase 0: No Claude Code Hook dependency. All state comes from state.json.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


# ── signal color mapping ──────────────────────────────────────────────

_SIGNAL_GREEN_STATES = frozenset({"starting", "idle", "closing"})
_SIGNAL_YELLOW_STATES = frozenset({
    "waiting_user", "permission_denied",
    "recoverable_error", "state_file_error",
})
_SIGNAL_RED_STATES = frozenset({"working", "tool_running", "fatal_error"})

_SIGNAL_COLORS = {
    "green": "#44cc44",
    "yellow": "#ffaa00",
    "red": "#ff4444",
    "unknown": "#888888",
}


def get_signal_color(status: str) -> str:
    """Return signal color name for a given internal status."""
    if status in _SIGNAL_GREEN_STATES:
        return "green"
    if status in _SIGNAL_YELLOW_STATES:
        return "yellow"
    if status in _SIGNAL_RED_STATES:
        return "red"
    return "unknown"


def get_signal_color_hex(status: str) -> str:
    """Return hex color code for a given internal status."""
    return _SIGNAL_COLORS.get(get_signal_color(status), _SIGNAL_COLORS["unknown"])


# ── status text mapping ───────────────────────────────────────────────

_STATUS_TEXT_MAP: Dict[str, str] = {
    "starting": "启动中",
    "idle": "就绪",
    "working": "CLAUDE 工作中",
    "tool_running": "工具执行中",
    "waiting_user": "需要人工操作",
    "permission_denied": "权限已拒绝",
    "recoverable_error": "工具调用异常",
    "state_file_error": "状态文件异常",
    "fatal_error": "严重错误",
    "closing": "会话结束中",
}


def get_status_text(state: dict) -> str:
    """Return human-readable status text.

    Uses state.status_text if present, otherwise falls back to status mapping.
    """
    if state.get("status_text"):
        return state["status_text"]
    return _STATUS_TEXT_MAP.get(state.get("status", "idle"), state.get("status", "idle"))


# ── tool progress ─────────────────────────────────────────────────────

def calculate_tool_progress(state: dict) -> dict:
    """Calculate tool activity progress from turn data.

    Returns dict with:
        started, finished, failed, active, rate (0.0-1.0), display_str
    """
    turn = state.get("turn", {})
    started = max(turn.get("tool_started", 0), 0)
    finished = max(turn.get("tool_finished", 0), 0)
    failed = max(turn.get("tool_failed", 0), 0)
    active = max(turn.get("active_tools", 0), 0)

    # Cross-check: active should equal started - finished - failed
    expected_active = started - finished - failed
    if active != expected_active:
        active = max(expected_active, 0)

    rate = finished / max(started, 1)
    return {
        "started": started,
        "finished": finished,
        "failed": failed,
        "active": active,
        "rate": rate,
        "display_str": f"工具 {finished}/{started} | active {active} | {int(rate * 100)}%",
    }


# ── token / cost formatting ───────────────────────────────────────────

def _format_token_num(value: int) -> str:
    """Format token count with K/M suffix."""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return str(value)


def format_tokens(state: dict) -> dict:
    """Format token display data.

    Returns dict with:
        available (bool), input_str, output_str, total_str, display_str
    """
    tokens = state.get("tokens", {})
    source_status = tokens.get("source_status", "unavailable")

    if source_status == "unavailable":
        return {
            "available": False,
            "input_str": "--",
            "output_str": "--",
            "total_str": "--",
            "display_str": "Token: unavailable",
        }

    inp = tokens.get("input", 0)
    out = tokens.get("output", 0)
    total = tokens.get("total", inp + out)

    return {
        "available": True,
        "input_str": _format_token_num(inp),
        "output_str": _format_token_num(out),
        "total_str": _format_token_num(total),
        "display_str": f"📥 {_format_token_num(inp)}  📤 {_format_token_num(out)}  📦 {_format_token_num(total)}",
    }


def format_cost(state: dict) -> str:
    """Format cost estimate string with currency symbol."""
    cost = state.get("cost", {})
    estimated = cost.get("estimated")
    currency = cost.get("currency", "CNY")

    if estimated is None:
        return "--"

    currency_symbols = {"CNY": "¥", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}
    symbol = currency_symbols.get(currency, currency)

    if estimated < 0.01:
        return f"{symbol} {estimated:.4f}"
    if estimated < 1:
        return f"{symbol} {estimated:.3f}"
    return f"{symbol} {estimated:.2f}"


# ── elapsed time ──────────────────────────────────────────────────────

def format_elapsed(state: dict) -> str:
    """Format session elapsed time as HH:MM:SS."""
    started_str = state.get("started_at")
    if not started_str:
        return "⏱ --:--:--"

    try:
        started = datetime.fromisoformat(started_str)
        elapsed = datetime.now(timezone.utc) - started
        total_seconds = int(elapsed.total_seconds())
        if total_seconds < 0:
            total_seconds = 0
        h, remainder = divmod(total_seconds, 3600)
        m, s = divmod(remainder, 60)
        return f"⏱ {h:02d}:{m:02d}:{s:02d}"
    except (ValueError, TypeError):
        return "⏱ --:--:--"


# ── state I/O ─────────────────────────────────────────────────────────

def get_default_state() -> dict:
    """Return a minimal valid default state.

    Used when state.json does not exist or cannot be read.
    """
    return {
        "schema_version": 1,
        "session_id": "offline-default",
        "transcript_path": None,
        "cwd": ".",
        "status": "idle",
        "status_text": "就绪",
        "error_level": None,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "turn": {
            "id": 0,
            "started_at": None,
            "tool_started": 0,
            "tool_finished": 0,
            "tool_failed": 0,
            "active_tools": 0,
            "last_tool_name": None,
        },
        "tokens": {
            "source": "unavailable",
            "source_status": "unavailable",
            "input": 0,
            "output": 0,
            "cache_creation_input": 0,
            "cache_read_input": 0,
            "total": 0,
        },
        "cost": {
            "provider": "manual",
            "model": "unknown",
            "currency": "CNY",
            "estimated": None,
            "rate_source": "manual_config",
        },
        "last_error": None,
        "monitor": {
            "pid": None,
            "auto_close_delay": 30,
            "closing_started_at": None,
            "close_after_seconds": 30,
        },
    }


def normalize_state(state: dict) -> dict:
    """Normalize state values and enforce boundary constraints.

    - Ensures all required keys exist (fills from defaults)
    - Clamps counters to >= 0
    - Validates status against known states
    """
    default = get_default_state()

    # Merge missing top-level keys from default
    for key, default_val in default.items():
        if key not in state:
            state[key] = default_val

    # Normalize turn counters
    turn = state.setdefault("turn", {})
    for field in ("tool_started", "tool_finished", "tool_failed", "active_tools"):
        turn[field] = max(turn.get(field, 0), 0)

    # Cross-check active_tools
    expected = turn["tool_started"] - turn["tool_finished"] - turn["tool_failed"]
    if turn["active_tools"] != expected:
        turn["active_tools"] = max(expected, 0)

    # Normalize tokens
    tokens = state.setdefault("tokens", {})
    for field in ("input", "output", "cache_creation_input", "cache_read_input", "total"):
        tokens[field] = max(tokens.get(field, 0), 0)

    # Normalize monitor
    monitor = state.setdefault("monitor", {})
    monitor.setdefault("auto_close_delay", 30)
    monitor.setdefault("close_after_seconds", 30)
    monitor.setdefault("closing_started_at", None)
    monitor.setdefault("pid", None)

    # Validate status
    valid_statuses = _SIGNAL_GREEN_STATES | _SIGNAL_YELLOW_STATES | _SIGNAL_RED_STATES
    if state.get("status") not in valid_statuses:
        # Try to infer from status_text or fallback to idle
        state["status"] = "idle"
        state["status_text"] = "unknown (fallback to idle)"

    return state


def load_state(path: str | Path) -> tuple[dict, bool]:
    """Load and normalize state from a JSON file.

    Returns (state_dict, is_valid_json).
    is_valid_json is False if the file was missing or had parse errors,
    but state_dict will always be a usable normalized dict.
    """
    path = Path(path)

    if not path.exists():
        return get_default_state(), False

    try:
        raw = path.read_text(encoding="utf-8")
        state = json.loads(raw)
        state = normalize_state(state)
        return state, True
    except (json.JSONDecodeError, OSError):
        return get_default_state(), False


def save_state(path: str | Path, state: dict) -> None:
    """Atomically write state to a JSON file (tmp + os.replace)."""
    path = Path(path)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(tmp_path), str(path))
