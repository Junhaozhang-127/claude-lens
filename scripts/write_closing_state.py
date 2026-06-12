#!/usr/bin/env python3
"""SessionEnd hook: write closing state and return immediately.

IMPORTANT: This script must NOT block, sleep, or wait for TUI exit.
It only writes state.json.status = "closing" and returns.

The TUI (monitor/app.py) detects the closing status and handles its own countdown.

Phase 1: Minimal Hook Integration.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = _PROJECT_ROOT / "state.json"


def _read_hook_input() -> dict:
    """Read SessionEnd hook JSON from stdin."""
    try:
        raw = sys.stdin.read()
        if raw.strip():
            return json.loads(raw)
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def main():
    hook_input = _read_hook_input()
    now = datetime.now(timezone.utc).isoformat()

    # Read current state
    state = {}
    if STATE_PATH.exists():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            state = {}

    # Set closing fields
    state["status"] = "closing"
    state["status_text"] = "会话结束中"
    state["error_level"] = None
    state["updated_at"] = now

    # Set monitor closing timestamps
    monitor = state.setdefault("monitor", {})
    auto_close_delay = monitor.get("auto_close_delay", 30)
    monitor["closing_started_at"] = now
    monitor["close_after_seconds"] = auto_close_delay

    # Atomic write
    tmp_path = STATE_PATH.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(str(tmp_path), str(STATE_PATH))

    # Do NOT sleep. Do NOT wait. Return immediately.


if __name__ == "__main__":
    main()
