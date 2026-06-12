"""Claude Monitor — Phase 0 Offline TUI.

Usage: python monitor/app.py [--state-file state.json]

No Claude Code Hook dependency. Reads state.json and watches for changes.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Static

# Ensure the project root is on sys.path so monitor.* imports work
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from monitor.state import (  # noqa: E402
    get_default_state,
    load_state,
    normalize_state,
    format_elapsed,
    calculate_tool_progress,
)
from monitor.widgets.signal_light import SignalLight  # noqa: E402
from monitor.widgets.tool_activity import ToolActivity  # noqa: E402
from monitor.widgets.token_stats import TokenStats  # noqa: E402


class ClaudeMonitorApp(App):
    """Miniature TUI panel for Claude Code workflow monitoring.

    Three lines:
      1. Signal light + status text + elapsed time
      2. Tool activity progress bar
      3. Token usage + cost estimate
    """

    CSS = """
    ClaudeMonitorApp {
        background: #1a1a2e;
    }

    #panel {
        margin: 0;
        padding: 0;
    }

    #status-line {
        height: 1;
        margin: 0;
        padding: 0;
        color: #e0e0e0;
    }

    #tool-line {
        height: 1;
        margin: 0;
        padding: 0;
        color: #ccc;
    }

    #token-line {
        height: 1;
        margin: 0;
        padding: 0;
        color: #aaa;
    }

    #elapsed {
        color: #888;
    }

    #closing-countdown {
        color: #ffaa00;
        text-style: bold;
    }

    SignalLight, ToolActivity, TokenStats {
        height: auto;
    }
    """

    TITLE = "Claude Monitor"
    BINDINGS = [
        ("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        state_file: Path | None = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._state_file = state_file or Path.cwd() / "state.json"
        self._current_state: dict = get_default_state()
        self._last_valid_state: dict = get_default_state()
        self._use_default_state: bool = True
        self._closing_countdown: int | None = None
        self._closing_timer: str = ""
        self._watch_task = None  # asyncio task handle (handled by Textual workers)

    # ── lifecycle ────────────────────────────────────────────────

    def on_mount(self) -> None:
        """Load initial state and start watcher."""
        self._load_and_apply_state()

        # Start watchfiles in a Textual worker
        self.run_worker(self._watch_state_file(), exclusive=False)

        # Start elapsed-time refresh timer (1 Hz)
        self.set_interval(1, self._refresh_elapsed)

    # ── compose ───────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        with Vertical(id="panel"):
            yield Static(id="status-line")
            yield Static(id="tool-line")
            yield Static(id="token-line")
            yield Static(id="closing-countdown")

    # ── state loading ─────────────────────────────────────────────

    def _load_and_apply_state(self) -> None:
        """Load state.json, normalize, and refresh UI."""
        state, is_valid = load_state(self._state_file)
        if is_valid:
            self._last_valid_state = state
            self._use_default_state = False
        else:
            # JSON parse failed or file missing: use last valid or default
            if self._last_valid_state and not self._use_default_state:
                state = normalize_state(self._last_valid_state)
                state["status"] = "state_file_error"
                state["status_text"] = "状态文件异常，显示上次有效数据"
                state["error_level"] = "state_file"
            else:
                state = get_default_state()
                self._use_default_state = True

        self._current_state = state
        self._check_closing()
        self._refresh_ui()

    def _check_closing(self) -> None:
        """If status is closing, set up the countdown timer."""
        if self._current_state.get("status") == "closing":
            monitor = self._current_state.get("monitor", {})
            close_after = monitor.get("close_after_seconds", 30)
            closing_started = monitor.get("closing_started_at")

            if closing_started:
                try:
                    started = datetime.fromisoformat(closing_started)
                    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
                    remaining = max(int(close_after - elapsed), 0)
                except (ValueError, TypeError):
                    remaining = close_after
            else:
                remaining = close_after

            self._closing_countdown = remaining
            self._start_closing_countdown()
        else:
            self._closing_countdown = None

    def _start_closing_countdown(self) -> None:
        """Start countdown that updates every second and exits when done."""
        def tick():
            if self._closing_countdown is None:
                return

            self._closing_countdown -= 1
            if self._closing_countdown <= 0:
                self._closing_countdown = 0
                self.exit()

        self.set_interval(1, tick)

    # ── file watcher ──────────────────────────────────────────────

    async def _watch_state_file(self) -> None:
        """Watch state.json for changes using watchfiles.

        Runs as a Textual worker (background task).
        """
        try:
            from watchfiles import awatch
        except ImportError:
            self.notify(
                "watchfiles not installed. Install with: pip install watchfiles",
                severity="warning",
            )
            return

        try:
            async for changes in awatch(self._state_file.parent):
                for change_type, changed_path in changes:
                    if Path(changed_path).name == self._state_file.name:
                        self._load_and_apply_state()
        except Exception:
            # watcher died silently; state will still update on next interval
            pass

    # ── UI refreshers ─────────────────────────────────────────────

    def _refresh_ui(self) -> None:
        """Refresh all UI lines from current state."""
        state = self._current_state

        # Line 1: signal light + status text + elapsed
        self._refresh_status_line(state)

        # Line 2: tool activity
        self._refresh_tool_line(state)

        # Line 3: token stats
        self._refresh_token_line(state)

        # Closing countdown
        self._refresh_closing_line(state)

    def _refresh_status_line(self, state: dict) -> None:
        status = state.get("status", "idle")
        status_text = state.get("status_text", "就绪")
        elapsed = format_elapsed(state)

        # Signal color
        from monitor.state import get_signal_color, get_signal_color_hex
        color_name = get_signal_color(status)
        color_hex = get_signal_color_hex(status)

        widget = self.query_one("#status-line", Static)
        widget.update(
            f"[{color_hex}]●[/{color_hex}] [{color_name}]{status_text}[/{color_name}]    "
            f"[#888]{elapsed}[/#888]"
        )

    def _refresh_tool_line(self, state: dict) -> None:
        progress = calculate_tool_progress(state)
        bar_width = 20
        filled = int(progress["rate"] * bar_width)
        empty = bar_width - filled

        rate = progress["rate"]
        if rate >= 0.8:
            bar_color = "#44cc44"
        elif rate >= 0.4:
            bar_color = "#ffaa00"
        else:
            bar_color = "#ff4444"

        widget = self.query_one("#tool-line", Static)
        widget.update(
            f"[{bar_color}]{'█' * filled}[/{bar_color}]{'░' * empty}  "
            f"{progress['display_str']}"
        )

    def _refresh_token_line(self, state: dict) -> None:
        from monitor.state import format_tokens
        from monitor.pricing import format_estimated_cost

        tokens = format_tokens(state)
        if not tokens["available"]:
            widget = self.query_one("#token-line", Static)
            widget.update("Token: unavailable  ¥ --")
            return

        cost_str = format_estimated_cost(state)
        widget = self.query_one("#token-line", Static)
        widget.update(
            f"📥 {tokens['input_str']}  📤 {tokens['output_str']}  "
            f"📦 {tokens['total_str']}  {cost_str}"
        )

    def _refresh_closing_line(self, state: dict) -> None:
        widget = self.query_one("#closing-countdown", Static)
        if state.get("status") == "closing" and self._closing_countdown is not None:
            widget.update(f"将在 {self._closing_countdown} 秒后关闭")
        else:
            widget.update("")

    def _refresh_elapsed(self) -> None:
        """Periodic refresh of the elapsed time display (called every 1s)."""
        self._refresh_status_line(self._current_state)
        if self._current_state.get("status") == "closing":
            self._refresh_closing_line(self._current_state)


# ── entry point ─────────────────────────────────────────────────

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Claude Monitor TUI")
    parser.add_argument(
        "--state-file",
        type=Path,
        default=Path.cwd() / "state.json",
        help="Path to state.json (default: ./state.json)",
    )
    args = parser.parse_args()

    app = ClaudeMonitorApp(state_file=args.state_file)
    app.run()


if __name__ == "__main__":
    main()
