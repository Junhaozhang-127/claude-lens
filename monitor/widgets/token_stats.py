"""Token stats widget for Textual TUI.

Handles available/partial/unavailable states.
"""

from __future__ import annotations

from textual.widgets import Static

from monitor.state import format_tokens


class TokenStats(Static):
    """Renders token usage line.

    Available:   in:12.4K  out:38.2K  tot:50.6K
    Unavailable: Token: unavailable
    """

    def on_mount(self) -> None:
        self.styles.width = "100%"

    def render(self) -> str:
        state = getattr(self.app, "_current_state", {})
        tokens = format_tokens(state)

        if not tokens["available"]:
            return "Token: unavailable"

        return f"in:{tokens['input_str']}  out:{tokens['output_str']}  tot:{tokens['total_str']}"
