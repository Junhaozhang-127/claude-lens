#!/usr/bin/env python3
"""Status line formatter for Claude Monitor.

Called by Claude Code statusLine (type: command) every refreshInterval.
Reads state.json and outputs a compact one-line status string.

No external dependencies. Must complete in <50ms.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_STATE_PATH = _PROJECT_ROOT / "state.json"

# Force UTF-8 on stdout (Windows uses GBK by default)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ANSI color codes for the signal dot
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_RED = "\033[31m"
_GRAY = "\033[90m"
_RESET = "\033[0m"

_SIGNAL_GREEN = frozenset({"starting", "idle", "closing"})
_SIGNAL_YELLOW = frozenset(
    {"waiting_user", "permission_denied", "recoverable_error", "state_file_error"}
)
_SIGNAL_RED = frozenset({"working", "tool_running", "fatal_error"})


def _signal_dot(status: str) -> str:
    """Colored dot for the given status."""
    if status in _SIGNAL_GREEN:
        return f"{_GREEN}●{_RESET}"
    if status in _SIGNAL_YELLOW:
        return f"{_YELLOW}●{_RESET}"
    if status in _SIGNAL_RED:
        return f"{_RED}●{_RESET}"
    return f"{_GRAY}●{_RESET}"


def _progress_bar(started: int, finished: int) -> str:
    """10-char progress bar with percentage."""
    if started <= 0:
        return "░" * 10 + "   0%"
    rate = finished / started
    filled = max(0, min(int(rate * 10), 10))
    return "█" * filled + "░" * (10 - filled) + f" {int(rate * 100):>3}%"


def _token_short(v: int) -> str:
    """Compact token count: 12500 -> '12.5K', 1200000 -> '1.2M'."""
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"{v / 1_000:.1f}K"
    return str(v)


def _cost_short(cost: dict) -> str:
    """Compact cost string like '\xA50.28' or '\xA5 --'."""
    estimated = cost.get("estimated")
    if estimated is None:
        return "\xa5 --"
    currency = cost.get("currency", "CNY")
    symbol = "\xa5" if currency == "CNY" else "$"
    if estimated < 0.01:
        return f"{symbol}{estimated:.4f}"
    if estimated < 1:
        return f"{symbol}{estimated:.3f}"
    return f"{symbol}{estimated:.2f}"


def _truncate(text: str, max_len: int = 16) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def main():
    if not _STATE_PATH.exists():
        print(f"{_GRAY}●{_RESET} monitor: initializing...")
        return

    try:
        state = json.loads(_STATE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        print(f"{_YELLOW}●{_RESET} monitor: offline")
        return

    status = state.get("status", "idle")
    status_text = _truncate(state.get("status_text", "就绪"))
    turn = state.get("turn", {})
    tokens = state.get("tokens", {})
    cost = state.get("cost", {})

    dot = _signal_dot(status)

    # Tool progress bar
    started = max(turn.get("tool_started", 0), 0)
    finished = max(turn.get("tool_finished", 0), 0)
    bar = _progress_bar(started, finished)

    # Token segment (only when available)
    token_part = ""
    if tokens.get("source_status") == "available":
        inp = _token_short(tokens.get("input", 0))
        out = _token_short(tokens.get("output", 0))
        token_part = f" | {inp}/{out}"

    # Cost segment
    cost_part = _cost_short(cost)

    # Assemble
    line = f"{dot} {status_text} | {bar}{token_part} | {cost_part}"

    if len(line) > 120:
        line = line[:117] + "..."

    # Write directly to buffer to avoid encoding issues on Windows GBK
    sys.stdout.buffer.write((line + "\n").encode("utf-8", errors="replace"))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
