"""Token stats widget for Textual TUI.

Handles available/partial/unavailable states.
"""

from __future__ import annotations

from textual.widgets import Static

from monitor.state import format_tokens
from monitor.pricing import format_estimated_cost


class TokenStats(Static):
    """Renders token usage and cost estimate line.

    Available:   📥 12.4K  📤 38.2K  📦 50.6K  ¥ 0.28
    Unavailable: Token: unavailable  ¥ --
    """

    def on_mount(self) -> None:
        self.styles.width = "100%"

    def render(self) -> str:
        state = getattr(self.app, "_current_state", {})
        tokens = format_tokens(state)

        if not tokens["available"]:
            return f"{tokens['display_str']}  ¥ --"

        cost_str = format_estimated_cost(state)
        return f"{tokens['display_str']}  {cost_str}"
