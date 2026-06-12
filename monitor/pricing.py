"""Pricing formatting and cost calculation for Claude Monitor.

Phase 4: Token-to-cost conversion from configured rates.
No network requests. All rates are user-configured.
"""

from __future__ import annotations

from typing import Any, Dict


def get_currency_symbol(currency: str) -> str:
    """Return display symbol for a currency code."""
    symbols: Dict[str, str] = {
        "CNY": "¥",
        "USD": "$",
        "EUR": "€",
        "GBP": "£",
        "JPY": "¥",
        "KRW": "₩",
    }
    return symbols.get(currency.upper(), currency.upper())


def format_estimated_cost(state: dict) -> str:
    """Format the estimated cost from state with currency symbol.

    Returns "--" when cost is unavailable.
    """
    cost = state.get("cost", {})
    estimated = cost.get("estimated")
    if estimated is None:
        return "--"

    currency = cost.get("currency", "CNY")
    symbol = get_currency_symbol(currency)

    if estimated < 0.01:
        val = f"{estimated:.4f}".rstrip("0").rstrip(".")
        return f"{symbol} {val}"
    if estimated < 1:
        val = f"{estimated:.3f}".rstrip("0").rstrip(".")
        return f"{symbol} {val}"
    val = f"{estimated:.2f}".rstrip("0").rstrip(".")
    return f"{symbol} {val}"


def calculate_cost_from_tokens(tokens: dict, cost_config: dict) -> float:
    """Calculate estimated cost from token counts and rate config.

    tokens: dict with input/output/cache_creation_input/cache_read_input (int)
    cost_config: dict with rates.input_per_1M, rates.output_per_1M, etc.

    Returns estimated cost in the configured currency.
    """
    rates = cost_config.get("rates", {})
    input_per_1m = rates.get("input_per_1M", 0)
    output_per_1m = rates.get("output_per_1M", 0)
    cache_creation_per_1m = rates.get("cache_creation_per_1M", 0)
    cache_read_per_1m = rates.get("cache_read_per_1M", 0)

    cost = 0.0
    cost += (tokens.get("input", 0) / 1_000_000) * input_per_1m
    cost += (tokens.get("output", 0) / 1_000_000) * output_per_1m
    cost += (tokens.get("cache_creation_input", 0) / 1_000_000) * cache_creation_per_1m
    cost += (tokens.get("cache_read_input", 0) / 1_000_000) * cache_read_per_1m
    return cost


def get_pricing_config(state: dict) -> dict:
    """Extract pricing config info for display."""
    cost = state.get("cost", {})
    return {
        "provider": cost.get("provider", "unknown"),
        "model": cost.get("model", "unknown"),
        "currency": cost.get("currency", "CNY"),
        "rate_source": cost.get("rate_source", "manual_config"),
        "estimated": cost.get("estimated"),
        "formatted": format_estimated_cost(state),
    }
