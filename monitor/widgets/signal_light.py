"""Three-color signal light widget for Textual TUI."""

from __future__ import annotations

from textual.widgets import Static

from monitor.state import get_signal_color, get_signal_color_hex, get_status_text


class SignalLight(Static):
    """Renders the signal light + status text line.

    Color mapping:
      Green:  starting, idle, closing
      Yellow: waiting_user, permission_denied, recoverable_error, state_file_error
      Red:    working, tool_running, fatal_error
    """

    def on_mount(self) -> None:
        self.styles.width = "100%"

    def render(self) -> str:
        state = getattr(self.app, "_current_state", {})
        status = state.get("status", "idle")
        color_name = get_signal_color(status)
        color_hex = get_signal_color_hex(status)
        text = get_status_text(state)
        return f"[{color_hex}]●[/{color_hex}] [{color_name}]{text}[/{color_name}]"
