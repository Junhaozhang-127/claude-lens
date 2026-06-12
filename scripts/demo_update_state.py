#!/usr/bin/env python3
"""Offline demo script to manually switch state.json statuses.

Usage:
    python scripts/demo_update_state.py idle
    python scripts/demo_update_state.py working
    python scripts/demo_update_state.py tool_running
    python scripts/demo_update_state.py waiting_user
    python scripts/demo_update_state.py recoverable_error
    python scripts/demo_update_state.py fatal_error
    python scripts/demo_update_state.py token_unavailable
    python scripts/demo_update_state.py closing

No Claude Code Hook dependency.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = _PROJECT_ROOT / "state.json"
EXAMPLE_FILE = _PROJECT_ROOT / "state.example.json"


# ── status preset templates ────────────────────────────────────────────

def _base_turn() -> dict:
    return {
        "id": 0,
        "started_at": None,
        "tool_started": 0,
        "tool_finished": 0,
        "tool_failed": 0,
        "active_tools": 0,
        "last_tool_name": None,
    }


def _base_tokens(source="unavailable", source_status="unavailable") -> dict:
    return {
        "source": source,
        "source_status": source_status,
        "input": 0,
        "output": 0,
        "cache_creation_input": 0,
        "cache_read_input": 0,
        "total": 0,
    }


def _base_cost(estimated=None, currency="CNY") -> dict:
    return {
        "provider": "deepseek",
        "model": "deepseek-v4-pro",
        "currency": currency,
        "estimated": estimated,
        "rate_source": "manual_config",
    }


def _base_monitor(closing_started=None):
    return {
        "pid": None,
        "auto_close_delay": 30,
        "closing_started_at": closing_started,
        "close_after_seconds": 30,
    }


STATUS_PRESETS = {
    "idle": lambda: {
        "status": "idle",
        "status_text": "就绪",
        "error_level": None,
        "turn": {**_base_turn(), "tool_started": 5, "tool_finished": 5},
        "tokens": _base_tokens("transcript", "available"),
        "cost": _base_cost(0.28),
        "last_error": None,
        "monitor": _base_monitor(),
    },
    "working": lambda: {
        "status": "working",
        "status_text": "CLAUDE 工作中",
        "error_level": None,
        "turn": {**_base_turn(), "tool_started": 2, "active_tools": 2},
        "tokens": _base_tokens("transcript", "available"),
        "cost": _base_cost(0.05),
        "last_error": None,
        "monitor": _base_monitor(),
    },
    "tool_running": lambda: {
        "status": "tool_running",
        "status_text": "工具执行中 (2 active)",
        "error_level": None,
        "turn": {
            "_base_turn": None,
            "id": 3,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "tool_started": 5,
            "tool_finished": 3,
            "tool_failed": 0,
            "active_tools": 2,
            "last_tool_name": "Read",
        },
        "tokens": _base_tokens("transcript", "available"),
        "cost": _base_cost(0.12),
        "last_error": None,
        "monitor": _base_monitor(),
    },
    "waiting_user": lambda: {
        "status": "waiting_user",
        "status_text": "需要人工操作",
        "error_level": None,
        "turn": {
            "id": 2,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "tool_started": 2,
            "tool_finished": 1,
            "tool_failed": 0,
            "active_tools": 1,
            "last_tool_name": "Bash",
        },
        "tokens": _base_tokens("transcript", "available"),
        "cost": _base_cost(0.06),
        "last_error": None,
        "monitor": _base_monitor(),
    },
    "recoverable_error": lambda: {
        "status": "recoverable_error",
        "status_text": "工具调用异常",
        "error_level": "recoverable",
        "turn": {
            "id": 4,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "tool_started": 5,
            "tool_finished": 3,
            "tool_failed": 1,
            "active_tools": 1,
            "last_tool_name": "Read",
        },
        "tokens": _base_tokens("transcript", "available"),
        "cost": _base_cost(0.09),
        "last_error": {
            "type": "recoverable_error",
            "message": "PostToolUseFailure: tool Read timeout",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "count": 1,
        },
        "monitor": _base_monitor(),
    },
    "fatal_error": lambda: {
        "status": "fatal_error",
        "status_text": "严重错误",
        "error_level": "fatal",
        "turn": _base_turn(),
        "tokens": _base_tokens("unavailable", "unavailable"),
        "cost": _base_cost(None),
        "last_error": {
            "type": "fatal_error",
            "message": "TUI unable to connect to state.json",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "count": 5,
        },
        "monitor": _base_monitor(),
    },
    "token_unavailable": lambda: {
        "status": "idle",
        "status_text": "就绪",
        "error_level": None,
        "turn": {**_base_turn(), "tool_started": 5, "tool_finished": 5},
        "tokens": _base_tokens("unavailable", "unavailable"),
        "cost": _base_cost(None),
        "last_error": None,
        "monitor": _base_monitor(),
    },
    "closing": lambda: {
        "status": "closing",
        "status_text": "会话结束中",
        "error_level": None,
        "turn": {**_base_turn(), "tool_started": 5, "tool_finished": 5},
        "tokens": _base_tokens("transcript", "available"),
        "cost": _base_cost(0.38),
        "last_error": None,
        "monitor": _base_monitor(
            closing_started=datetime.now(timezone.utc).isoformat()
        ),
    },
}


# ── CLI ────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/demo_update_state.py <status>")
        print(f"Available statuses: {', '.join(STATUS_PRESETS.keys())}")
        sys.exit(1)

    target = sys.argv[1].lower()
    if target not in STATUS_PRESETS:
        print(f"Unknown status: {target}")
        print(f"Available statuses: {', '.join(STATUS_PRESETS.keys())}")
        sys.exit(1)

    # Load base state from state.json or state.example.json
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            state = {}
    elif EXAMPLE_FILE.exists():
        try:
            state = json.loads(EXAMPLE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            state = {}
    else:
        state = {}

    # Apply preset overrides
    preset = STATUS_PRESETS[target]()
    for key, value in preset.items():
        if key == "turn" and "_base_turn" in value:
            # Full turn replacement (tool_running preset)
            del value["_base_turn"]
            state[key] = value
        elif isinstance(value, dict) and key in state and isinstance(state.get(key), dict):
            state[key].update(value)
        else:
            state[key] = value

    # Ensure schema fields exist
    state.setdefault("schema_version", 1)
    state.setdefault("session_id", "offline-demo")
    state.setdefault("transcript_path", None)
    state.setdefault("cwd", ".")
    state.setdefault("started_at", datetime.now(timezone.utc).isoformat())
    state["updated_at"] = datetime.now(timezone.utc).isoformat()

    # Atomic write
    tmp_path = STATE_FILE.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(tmp_path), str(STATE_FILE))

    print(f"State updated: {target}")
    print(f"  status:    {state['status']}")
    print(f"  text:      {state.get('status_text', '')}")
    turn = state.get("turn", {})
    print(f"  tools:     {turn.get('tool_finished', 0)}/{turn.get('tool_started', 0)} "
          f"| active {turn.get('active_tools', 0)}")
    tokens = state.get("tokens", {})
    print(f"  tokens:    {tokens.get('source_status', 'unavailable')}")
    cost = state.get("cost", {})
    print(f"  cost:      {cost.get('estimated')}")
    error = state.get("last_error")
    if error:
        print(f"  error:     {error.get('type', 'unknown')}")
    print(f"  file:      {STATE_FILE}")


if __name__ == "__main__":
    main()
