#!/usr/bin/env python3
"""Hook-driven state updater for Claude Monitor.

Phase 1 events: UserPromptSubmit, Stop
Phase 2 events: PermissionRequest, PermissionDenied, Notification
Phase 3 events: PreToolUse, PostToolUse, PostToolUseFailure, PostToolBatch

Usage (called by Claude Code hooks):
  python scripts/update_state.py --event user_prompt_submit
  python scripts/update_state.py --event stop

Receives hook event JSON on stdin. Reads/writes state.json atomically.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_STATE_PATH = _PROJECT_ROOT / "state.json"

# Mutable module-level state path — initialized to default, may be changed by CLI
STATE_PATH = _DEFAULT_STATE_PATH

# Timeout for file lock acquisition (seconds)
LOCK_TIMEOUT = 5


def _read_hook_input() -> dict:
    """Read hook event JSON from stdin."""
    try:
        raw = sys.stdin.read()
        if raw.strip():
            return json.loads(raw)
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def _acquire_lock() -> bool:
    """Try to acquire file lock. Uses filelock if available, otherwise uses a simple pid-file approach."""
    lock_path = STATE_PATH.with_suffix(".json.lock")
    try:
        from filelock import FileLock

        global _filelock_instance
        _filelock_instance = FileLock(str(lock_path), timeout=LOCK_TIMEOUT)
        _filelock_instance.acquire()
        return True
    except ImportError:
        # Simple fallback: create lock file with PID
        try:
            pid = str(os.getpid())
            if lock_path.exists():
                stale_pid = lock_path.read_text().strip()
                # Check if stale process is still alive
                try:
                    import ctypes
                    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                    handle = ctypes.windll.kernel32.OpenProcess(
                        PROCESS_QUERY_LIMITED_INFORMATION, False, int(stale_pid)
                    )
                    if not handle:
                        # Stale lock, override
                        lock_path.write_text(pid)
                        return True
                    ctypes.windll.kernel32.CloseHandle(handle)
                    return False  # Lock held by active process
                except Exception:
                    lock_path.write_text(pid)
                    return True
            else:
                lock_path.write_text(pid)
                return True
        except OSError:
            return False


def _release_lock() -> None:
    """Release the file lock."""
    try:
        if hasattr(sys.modules[__name__], "_filelock_instance"):
            _filelock_instance.release()
            return
    except Exception:
        pass

    # Simple fallback
    lock_path = STATE_PATH.with_suffix(".json.lock")
    try:
        if lock_path.exists():
            lock_path.unlink()
    except OSError:
        pass


def _read_state() -> dict:
    """Read current state.json with error tolerance."""
    if not STATE_PATH.exists():
        return {}

    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _write_state(state: dict) -> None:
    """Atomically write state.json."""
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp_path = STATE_PATH.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(str(tmp_path), str(STATE_PATH))


def _ensure_state_structure(state: dict, hook_input: dict) -> dict:
    """Ensure state has the minimal required structure, merging hook-provided fields."""
    now = datetime.now(timezone.utc).isoformat()

    state.setdefault("schema_version", 1)
    state.setdefault("session_id", hook_input.get("session_id", "unknown"))
    state.setdefault("transcript_path", hook_input.get("transcript_path"))
    state.setdefault("cwd", hook_input.get("cwd", str(Path.cwd())))
    state.setdefault("started_at", now)

    turn = state.setdefault("turn", {})
    turn.setdefault("id", 0)
    turn.setdefault("started_at", None)
    turn.setdefault("tool_started", 0)
    turn.setdefault("tool_finished", 0)
    turn.setdefault("tool_failed", 0)
    turn.setdefault("active_tools", 0)
    turn.setdefault("last_tool_name", None)

    tokens = state.setdefault("tokens", {})
    tokens.setdefault("source", "unavailable")
    tokens.setdefault("source_status", "unavailable")
    tokens.setdefault("input", 0)
    tokens.setdefault("output", 0)
    tokens.setdefault("cache_creation_input", 0)
    tokens.setdefault("cache_read_input", 0)
    tokens.setdefault("total", 0)

    cost = state.setdefault("cost", {})
    cost.setdefault("provider", "deepseek")
    cost.setdefault("model", "deepseek-v4-pro")
    cost.setdefault("currency", "CNY")
    cost.setdefault("estimated", None)
    cost.setdefault("rate_source", "manual_config")

    state.setdefault("last_error", None)

    monitor = state.setdefault("monitor", {})
    monitor.setdefault("pid", None)
    monitor.setdefault("auto_close_delay", 30)
    monitor.setdefault("closing_started_at", None)
    monitor.setdefault("close_after_seconds", 30)

    # Enforce boundary constraints on counters (corrupted state protection)
    for field in ("tool_started", "tool_finished", "tool_failed", "active_tools"):
        turn[field] = max(turn.get(field, 0), 0)

    # Cross-check active_tools consistency
    expected = turn["tool_started"] - turn["tool_finished"] - turn["tool_failed"]
    if turn["active_tools"] != max(expected, 0):
        turn["active_tools"] = max(expected, 0)

    for field in ("input", "output", "cache_creation_input", "cache_read_input", "total"):
        tokens[field] = max(tokens.get(field, 0), 0)

    return state


# ── Event Handlers ─────────────────────────────────────────────────

def handle_user_prompt_submit(state: dict, hook_input: dict) -> dict:
    """User submitted a prompt: set working, increment turn, reset tool counters."""
    turn = state.get("turn", {})
    turn["id"] = turn.get("id", 0) + 1
    turn["started_at"] = datetime.now(timezone.utc).isoformat()
    turn["tool_started"] = 0
    turn["tool_finished"] = 0
    turn["tool_failed"] = 0
    turn["active_tools"] = 0
    turn["last_tool_name"] = None

    state["status"] = "working"
    state["status_text"] = "CLAUDE 工作中"
    state["error_level"] = None
    return state


def handle_stop(state: dict, hook_input: dict) -> dict:
    """Turn ended: set idle. Attempt transcript token parsing."""
    state["status"] = "idle"
    state["status_text"] = "就绪"
    state["error_level"] = None

    # Phase 4: Try to parse transcript for token data
    _refresh_tokens_from_transcript(state, hook_input)
    return state


def _resolve_transcript_path(state: dict, hook_input: dict) -> str | None:
    """Resolve transcript path from multiple possible sources.

    Priority:
      1. hook_input.transcript_path (provided by Claude Code hook)
      2. state.transcript_path (cached from previous hook)
      3. <cwd>/.claude/transcript.jsonl (derived)
      4. <cwd>/.claude/transcripts/<session_id>.jsonl (alternative location)
    """
    # Source 1: hook input
    path = hook_input.get("transcript_path")
    if path:
        return path

    # Source 2: cached in state
    path = state.get("transcript_path")
    if path:
        return path

    # Source 3 & 4: derive from cwd
    cwd = state.get("cwd") or hook_input.get("cwd")
    if not cwd:
        return None

    cwd_path = Path(cwd)

    # Common transcript locations
    candidates = [
        cwd_path / ".claude" / "transcript.jsonl",
        cwd_path / ".claude" / "transcripts" / f"{state.get('session_id', 'unknown')}.jsonl",
    ]

    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    return None


def _refresh_tokens_from_transcript(state: dict, hook_input: dict) -> None:
    """Attempt to read token usage from transcript file."""
    transcript_path = _resolve_transcript_path(state, hook_input)
    if not transcript_path:
        return

    # Cache the resolved path for future lookups
    state["transcript_path"] = transcript_path

    try:
        from monitor.transcript_parser import parse_transcript_tokens
        session_id = state.get("session_id") or hook_input.get("session_id")
        tokens = parse_transcript_tokens(transcript_path, session_id=session_id)
        if tokens["source_status"] == "available":
            state["tokens"] = tokens
        elif tokens["source_status"] == "partial":
            # File exists but no usage data yet — keep previous data if any
            if state["tokens"].get("source_status") != "available":
                state["tokens"] = tokens
    except ImportError:
        pass  # transcript_parser not available


def handle_permission_request(state: dict, hook_input: dict) -> dict:
    """Permission dialog shown: set waiting_user."""
    state["status"] = "waiting_user"
    # Preserve the permission tool info in status_text if available
    tool_name = hook_input.get("tool_name", "")
    if tool_name:
        state["status_text"] = f"需要人工操作: {tool_name}"
    else:
        state["status_text"] = "需要人工操作"
    state["error_level"] = None
    return state


def handle_permission_denied(state: dict, hook_input: dict) -> dict:
    """User denied permission: set permission_denied."""
    state["status"] = "permission_denied"
    state["status_text"] = "权限已拒绝"
    state["error_level"] = None
    return state


def handle_notification(state: dict, hook_input: dict) -> dict:
    """Notification sent: set waiting_user if user attention needed."""
    state["status"] = "waiting_user"
    message = hook_input.get("message", "")
    if message:
        state["status_text"] = f"通知: {message[:40]}"
    else:
        state["status_text"] = "需要关注"
    state["error_level"] = None
    return state


def handle_pre_tool_use(state: dict, hook_input: dict) -> dict:
    """Tool call started: increment counters, set tool_running."""
    turn = state.setdefault("turn", {})
    turn["tool_started"] = max(turn.get("tool_started", 0) + 1, 1)
    turn["active_tools"] = max(turn.get("active_tools", 0) + 1, 1)
    turn["last_tool_name"] = hook_input.get("tool_name", turn.get("last_tool_name"))
    state["status"] = "tool_running"
    n = turn["active_tools"]
    state["status_text"] = f"工具执行中 ({n} active)"
    state["error_level"] = None
    return state


def handle_post_tool_use(state: dict, hook_input: dict) -> dict:
    """Tool call completed: decrement active, increment finished."""
    turn = state.setdefault("turn", {})
    turn["tool_finished"] = turn.get("tool_finished", 0) + 1
    turn["active_tools"] = max(turn.get("active_tools", 0) - 1, 0)
    if turn["active_tools"] == 0:
        state["status"] = "working"
        state["status_text"] = "CLAUDE 工作中"
    else:
        state["status"] = "tool_running"
        state["status_text"] = f"工具执行中 ({turn['active_tools']} active)"
    # Refresh tokens after each tool — transcript has latest usage
    _refresh_tokens_from_transcript(state, hook_input)
    return state


def handle_post_tool_use_failure(state: dict, hook_input: dict) -> dict:
    """Tool call failed: decrement active, increment failed, record error."""
    turn = state.setdefault("turn", {})
    turn["tool_failed"] = turn.get("tool_failed", 0) + 1
    turn["active_tools"] = max(turn.get("active_tools", 0) - 1, 0)
    state["status"] = "recoverable_error"
    state["status_text"] = "工具调用异常"
    state["error_level"] = "recoverable"
    state["last_error"] = {
        "type": "recoverable_error",
        "message": hook_input.get("error", f"Tool {hook_input.get('tool_name', 'unknown')} failed"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "count": (state.get("last_error", {}) or {}).get("count", 0) + 1,
    }
    _refresh_tokens_from_transcript(state, hook_input)
    return state


def handle_post_tool_batch(state: dict, hook_input: dict) -> dict:
    """Batch tool resolution: recalibrate active_tools from started/finished/failed."""
    turn = state.setdefault("turn", {})
    expected_active = (
        turn.get("tool_started", 0)
        - turn.get("tool_finished", 0)
        - turn.get("tool_failed", 0)
    )
    turn["active_tools"] = max(expected_active, 0)
    if turn["active_tools"] > 0:
        state["status"] = "tool_running"
        state["status_text"] = f"工具执行中 ({turn['active_tools']} active)"
    else:
        state["status"] = "working"
    # Refresh tokens after batch completes
    _refresh_tokens_from_transcript(state, hook_input)
    return state


def handle_stop_failure(state: dict, hook_input: dict) -> dict:
    """Turn failed due to API error: set recoverable_error."""
    state["status"] = "recoverable_error"
    state["status_text"] = "轮次中断"
    state["error_level"] = "recoverable"
    state["last_error"] = {
        "type": "recoverable_error",
        "message": hook_input.get("error", "StopFailure: API error"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "count": (state.get("last_error", {}) or {}).get("count", 0) + 1,
    }
    return state


# ── Main ──────────────────────────────────────────────────────────

EVENT_HANDLERS = {
    "user_prompt_submit": handle_user_prompt_submit,
    "stop": handle_stop,
    "permission_request": handle_permission_request,
    "permission_denied": handle_permission_denied,
    "notification": handle_notification,
    "pre_tool_use": handle_pre_tool_use,
    "post_tool_use": handle_post_tool_use,
    "post_tool_use_failure": handle_post_tool_use_failure,
    "post_tool_batch": handle_post_tool_batch,
    "stop_failure": handle_stop_failure,
}


def main():
    parser = argparse.ArgumentParser(description="Claude Monitor State Updater")
    parser.add_argument(
        "--event", required=True,
        choices=list(EVENT_HANDLERS.keys()),
        help="Hook event type",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=_DEFAULT_STATE_PATH,
        help="Path to state.json",
    )
    args = parser.parse_args()

    global STATE_PATH
    STATE_PATH = args.state_file

    handler = EVENT_HANDLERS.get(args.event)
    if not handler:
        print(f"Unknown event: {args.event}", file=sys.stderr)
        sys.exit(1)

    hook_input = _read_hook_input()

    if not _acquire_lock():
        print(f"Could not acquire lock for {STATE_PATH}", file=sys.stderr)
        sys.exit(0)  # Don't block Claude Code

    try:
        state = _read_state()
        state = _ensure_state_structure(state, hook_input)
        state = handler(state, hook_input)
        _write_state(state)
    except Exception as exc:
        print(f"State update error: {exc}", file=sys.stderr)
    finally:
        _release_lock()


if __name__ == "__main__":
    main()
