"""Paid-tier prices, USD per 1M tokens (doc 09 §1.1, checked 2026-12-14). Config, not truth:
re-check aistudio.google.com/docs/pricing before relying on these numbers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

# model -> list of (effective_from, input_price, output_price), newest last
PRICES: dict[str, list[tuple[date, Decimal, Decimal]]] = {
    "gemini-3.5-flash-lite": [(date(2026, 1, 1), Decimal("0.30"), Decimal("2.50"))],
    "gemini-3.1-flash-lite": [(date(2026, 1, 1), Decimal("0.25"), Decimal("1.50"))],
    "gemini-2.5-flash-lite": [(date(2025, 1, 1), Decimal("0.10"), Decimal("0.40"))],
    "gemini-3.6-flash": [
        (date(2026, 1, 1), Decimal("0.75"), Decimal("3.75")),
        (date(2027, 1, 1), Decimal("1.50"), Decimal("7.50")),
    ],
    "gemini-3.8-flash": [
        (date(2026, 1, 1), Decimal("0.75"), Decimal("3.75")),
        (date(2027, 1, 1), Decimal("1.50"), Decimal("7.50")),
    ],
    "gemini-embedding-001": [(date(2025, 1, 1), Decimal("0.15"), Decimal("0"))],
}
FALLBACK = (Decimal("1.50"), Decimal("7.50"))  # unknown model: assume the expensive tier


def price_for(model: str, on: date | None = None) -> tuple[Decimal, Decimal]:
    on = on or date.today()
    entries = PRICES.get(model)
    if not entries:
        return FALLBACK
    current = entries[0]
    for e in entries:
        if e[0] <= on:
            current = e
    return current[1], current[2]


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    thinking_tokens: int = 0,
    on: date | None = None,
) -> Decimal:
    """Thinking tokens are billed as output."""
    pin, pout = price_for(model, on)
    total = Decimal(input_tokens) * pin + Decimal(output_tokens + thinking_tokens) * pout
    return (total / Decimal(1_000_000)).quantize(Decimal("0.000001"))
