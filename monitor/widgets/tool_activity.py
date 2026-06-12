"""Tool activity progress widget for Textual TUI.

Shows: "工具 finished/started | active N | rate%"
This is NOT task completion percentage — it tracks only triggered tool calls.
"""

from __future__ import annotations

from textual.widgets import Static

from monitor.state import calculate_tool_progress


class ToolActivity(Static):
    """Renders the tool activity progress bar and counts."""

    BAR_WIDTH = 20  # characters for the progress bar

    def on_mount(self) -> None:
        self.styles.width = "100%"

    def render(self) -> str:
        state = getattr(self.app, "_current_state", {})
        progress = calculate_tool_progress(state)

        filled = int(progress["rate"] * self.BAR_WIDTH)
        empty = self.BAR_WIDTH - filled

        # Use gradient colors: green for high completion, orange for medium, red for low
        rate = progress["rate"]
        if rate >= 0.8:
            bar_color = "#44cc44"
        elif rate >= 0.4:
            bar_color = "#ffaa00"
        else:
            bar_color = "#ff4444"

        bar = f"[{bar_color}]{'█' * filled}[/{bar_color}]{'░' * empty}"
        return f"{bar}  {progress['display_str']}"
