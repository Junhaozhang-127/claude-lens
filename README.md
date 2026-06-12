<p align="center">
  <img src="https://img.shields.io/badge/version-0.5.1-blue" alt="Version">
  <img src="https://img.shields.io/badge/hooks-12%2F12-brightgreen" alt="Hook Coverage">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey" alt="Platform">
</p>

<p align="center">
  <em>中文</em> &nbsp;|&nbsp;
  <a href="./README.zh-CN.md"><em>English?</em></a>
</p>

---

# Claude Lens

**A real-time Claude Code monitoring plugin — three-color signal light + token usage tracking, all in your status bar.**

```
● Working         | in:12.4K out:38.2K tot:50.6K
```

Claude Lens integrates directly into [Claude Code](https://docs.anthropic.com/en/docs/claude-code)'s native status bar. No separate terminal window, no network dependency — just a clean, compact status line that tells you what Claude is doing and how many tokens it's using right now.

## Features

- **Three-color signal light** — Green (idle/ready), Yellow (waiting/error), Red (working/tool-running)
- **Real-time token tracking** — Input/output/total token counts parsed from the session transcript
- **12/12 Hook coverage** — Every Claude Code lifecycle event is monitored: `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PermissionRequest`, `Stop`, `SessionEnd`, and more
- **Zero network** — File-bridge architecture (`state.json` + `watchfiles`), everything stays local
- **Native integration** — Uses Claude Code's built-in `statusLine` feature, no external TUI process
- **Fault-tolerant** — JSON corruption recovery, file locking for concurrent access, graceful degradation when token data is unavailable
- **Session-aware** — Token counts are filtered by `session_id`, so you only see current-session data

## Quick Start

### 1. Install

```bash
# Clone the repository
git clone https://github.com/Junhaozhang-127/claude-lens.git
cd claude-lens

# Install dependencies
pip install -r requirements.txt
```

### 2. Register as a Claude Code Plugin

```bash
claude plugin add /path/to/claude-lens
```

Or manually add the hook configuration from `.claude-plugin/plugin.json` to your `.claude/settings.local.json`.

### 3. Restart Claude Code

The monitor appears in the status bar automatically on your next session. Status refreshes every 2 seconds.

## What You'll See

| Status | Signal | Meaning |
|--------|--------|---------|
| `idle` | 🟢 Green | Ready, waiting for your prompt |
| `working` | 🔴 Red | Claude is processing your request |
| `tool_running` | 🔴 Red | Tools are actively executing |
| `waiting_user` | 🟡 Yellow | Needs your input or confirmation |
| `permission_denied` | 🟡 Yellow | You denied a permission request |
| `recoverable_error` | 🟡 Yellow | A tool failed, but work continues |
| `fatal_error` | 🔴 Red | Critical failure, needs attention |
| `closing` | 🟢 Green | Session ending, countdown to exit |

### Status Bar Format

```
● STATUS_TEXT | in:INPUT out:OUTPUT tot:TOTAL
```

Example:
```
● Working | in:12.4K out:38.2K tot:50.6K
```

When token data is not yet available:
```
● Working | Token: --
```

## Commands

| Command | Description |
|---------|-------------|
| `/claude-monitor status` | Show detailed session state (status, tokens, elapsed time) |
| `/claude-monitor reset` | Reset to default idle state (useful for debugging) |

## Configuration

All configurable via `.claude-plugin/plugin.json` or `.claude/settings.local.json`:

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `monitor_enabled` | boolean | `true` | Enable/disable the status bar monitor |
| `auto_close_delay` | number | `30` | Seconds before auto-close after session end |
| `token_source` | string | `"auto"` | Token data source: `auto`, `transcript`, or `off` |

> **Disclaimer:** Token counts are parsed from the Claude Code transcript and are cumulative for the current session.

## Architecture

```
Claude Code Process (lifecycle events)
        │
        ├─ SessionStart  ──→ launch_monitor.py  → init state.json
        ├─ UserPromptSubmit → update_state.py   → status = working
        ├─ PreToolUse ──────→ update_state.py   → tool_started++
        ├─ PostToolUse ─────→ update_state.py   → tool_finished++
        ├─ PermissionRequest → update_state.py  → status = waiting_user
        ├─ ... (12 hooks total)
        └─ SessionEnd ──────→ write_closing_state.py → status = closing
                  │
          state.json (file bridge)
                  │
        Claude Code statusLine ← status_line.py (every 2s)
                  │
        ┌──────────────────────────────┐
        │ ● Working | in:12.4K out:... │
        └──────────────────────────────┘
              Status Bar
```

**Key design decisions:**
- **File bridge** — Hooks write to `state.json`; the status line reads it. No shared memory, no sockets.
- **Atomic writes** — `tmp + os.replace()` ensures the reader never sees a half-written file.
- **File locking** — `filelock` prevents race conditions from concurrent hook triggers.
- **Session filtering** — Transcript parser filters by `session_id` so token counts are session-scoped.
- **Offline-first** — The TUI (`monitor/app.py`) works standalone for development and testing without any Hook dependency.

## Project Structure

```
claude-lens/
├── .claude-plugin/
│   └── plugin.json              # Plugin manifest + 12 hook registrations
├── commands/
│   └── claude-monitor.md        # /claude-monitor slash command spec
├── monitor/
│   ├── app.py                   # Standalone Textual TUI (dev/test use)
│   ├── state.py                 # State I/O, validation, formatting
│   ├── transcript_parser.py     # Transcript JSONL parser (session-aware)
│   └── widgets/
│       ├── signal_light.py      # Three-color signal light component
│       └── token_stats.py       # Token display component
├── scripts/
│   ├── launch_monitor.py        # SessionStart: initialize state.json
│   ├── update_state.py          # Core hook handler: update state.json
│   ├── write_closing_state.py   # SessionEnd: set closing status
│   ├── status_line.py           # Status bar formatter (no deps, <50ms)
│   └── demo_update_state.py     # Offline demo: simulate state changes
├── requirements.txt
└── state.example.json
```

## Requirements

- **Python** ≥ 3.8
- **Claude Code** (any version with Hook + statusLine support)
- Python packages: `textual >= 0.50.0`, `watchfiles >= 0.20.0`, `filelock >= 3.13.0`

## Development

```bash
# Run the TUI standalone (no Claude Code needed)
cd claude-lens
python monitor/app.py

# In another terminal, simulate state changes:
python scripts/demo_update_state.py working
python scripts/demo_update_state.py tool_running
python scripts/demo_update_state.py waiting_user
python scripts/demo_update_state.py idle
```

The TUI reads `state.json`, watches for changes via `watchfiles`, and renders the compact panel. Press `q` to quit.

## License

MIT © Junhaozhang-127

---

<p align="center">
  <sub>Token counts are parsed from the Claude Code session transcript and are for reference only.</sub>
</p>
