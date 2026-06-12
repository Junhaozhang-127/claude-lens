"""Transcript file parser for Token usage extraction.

Phase 4: Parse Claude Code transcript JSONL files to extract token/usage data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional


def parse_transcript_tokens(
    transcript_path: str | Path,
    session_id: str | None = None,
) -> dict:
    """Parse a transcript JSONL file and extract cumulative token usage.

    If session_id is provided, tries filtering first. If that yields 0 results,
    falls back to counting all entries (session_id may not match across
    Claude Code versions).

    Returns dict with:
        source, source_status, input, output, cache_creation_input,
        cache_read_input, total

    If the file cannot be read or parsed, returns source_status="unavailable".
    """
    path = Path(transcript_path)
    empty_result = {
        "source": "transcript",
        "source_status": "unavailable",
        "input": 0,
        "output": 0,
        "cache_creation_input": 0,
        "cache_read_input": 0,
        "total": 0,
    }

    if not path.exists() or not path.is_file():
        return empty_result

    def _count_entries(filter_by_session: bool) -> tuple[int, int, int, int, int]:
        total_input = 0
        total_output = 0
        total_cache_creation = 0
        total_cache_read = 0
        lines_parsed = 0

        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if filter_by_session and session_id:
                    if entry.get("session_id") != session_id:
                        continue

                usage = _extract_usage(entry)
                if usage:
                    total_input += usage.get("input_tokens", 0)
                    total_output += usage.get("output_tokens", 0)
                    total_cache_creation += usage.get("cache_creation_input_tokens", 0)
                    total_cache_read += usage.get("cache_read_input_tokens", 0)
                    lines_parsed += 1

        return total_input, total_output, total_cache_creation, total_cache_read, lines_parsed

    try:
        # First pass: try with session_id filter
        if session_id:
            inp, out, cc, cr, parsed = _count_entries(filter_by_session=True)
            if parsed == 0:
                # Session ID didn't match anything — fall back to unfiltered
                inp, out, cc, cr, parsed = _count_entries(filter_by_session=False)
        else:
            inp, out, cc, cr, parsed = _count_entries(filter_by_session=False)

    except (OSError, UnicodeDecodeError):
        return empty_result

    if parsed > 0:
        return {
            "source": "transcript",
            "source_status": "available",
            "input": inp,
            "output": out,
            "cache_creation_input": cc,
            "cache_read_input": cr,
            "total": inp + out + cc + cr,
        }
    else:
        result = dict(empty_result)
        result["source_status"] = "partial"
        return result


def _extract_usage(entry: dict) -> Optional[dict]:
    """Try to extract usage dict from a transcript entry.

    Attempts multiple known JSON paths, ranked by likelihood.
    """
    # Path 1: entry.usage (most common)
    usage = entry.get("usage")
    if isinstance(usage, dict):
        return usage

    # Path 2: entry.message.usage
    message = entry.get("message", {})
    if isinstance(message, dict):
        usage = message.get("usage")
        if isinstance(usage, dict):
            return usage

    # Path 3: entry.response.usage
    response = entry.get("response", {})
    if isinstance(response, dict):
        usage = response.get("usage")
        if isinstance(usage, dict):
            return usage

    # Path 4: entry.content[].usage (Anthropic API format)
    content = entry.get("content", [])
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict):
                usage = block.get("usage")
                if isinstance(usage, dict):
                    return usage

    return None


def get_transcript_path_from_hook(hook_input: dict) -> Optional[str]:
    """Extract transcript_path from hook input JSON.

    Attempts multiple known field names.
    """
    for key in ("transcript_path", "transcriptPath", "transcript", "log_path"):
        val = hook_input.get(key)
        if val and isinstance(val, str):
            return val
    return None
