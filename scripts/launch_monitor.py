#!/usr/bin/env python3
"""SessionStart hook: initialize state.json for status-line monitoring.

Called by Claude Code SessionStart hook. Receives JSON on stdin:
  {"session_id": "...", "cwd": "/path/to/project", "source": "startup"}

No longer launches a separate TUI process. The monitor is displayed via
Claude Code's built-in statusLine feature (see .claude/settings.json).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _read_hook_input() -> dict:
    """Read and parse JSON from stdin (Claude Code hook input)."""
    try:
        raw = sys.stdin.read()
        if raw.strip():
            return json.loads(raw)
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def _init_state_file(state_path: Path, session_id: str, cwd: str) -> None:
    """Create or reset state.json for a new session."""
    state = {
        "schema_version": 1,
        "session_id": session_id or "unknown",
        "transcript_path": None,
        "cwd": cwd or str(Path.cwd()),
        "status": "starting",
        "status_text": "启动中",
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
            "provider": "deepseek",
            "model": "deepseek-v4-pro",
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

    tmp_path = state_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(str(tmp_path), str(state_path))


def _set_idle(state_path: Path) -> None:
    """Transition state from 'starting' to 'idle'."""
    try:
        if not state_path.exists():
            return
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("status") in (None, "starting"):
            state["status"] = "idle"
            state["status_text"] = "就绪"
            state["updated_at"] = datetime.now(timezone.utc).isoformat()
            tmp_path = state_path.with_suffix(".json.tmp")
            tmp_path.write_text(
                json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(str(tmp_path), str(state_path))
    except Exception:
        pass


def main():
    hook_input = _read_hook_input()
    session_id = hook_input.get("session_id", "unknown")
    cwd = hook_input.get("cwd", str(Path.cwd()))

    state_path = _PROJECT_ROOT / "state.json"

    # Initialize state file
    _init_state_file(state_path, session_id, cwd)

    # Transition to idle (status bar picks this up on next refresh)
    _set_idle(state_path)

    # Output additionalContext
    additional_context = (
        "Claude Monitor active via statusLine. "
        "Status refreshes every 2 seconds. "
        f"State file: {state_path}"
    )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": additional_context,
                }
            }
        )
    )


if __name__ == "__main__":
    main()
