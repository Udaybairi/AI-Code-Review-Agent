from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal

from inventory.models import StockLevel


def low_stock(levels: Iterable[StockLevel], threshold: int) -> list[StockLevel]:
    return sorted(
        (lvl for lvl in levels if lvl.available < threshold),
        key=lambda lvl: lvl.available,
    )


def category_counts(names: Iterable[str]) -> Counter[str]:
    return Counter(name.split("-", 1)[0] for name in names)


def to_csv(levels: Iterable[StockLevel]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["sku", "name", "available", "value"])
    for lvl in levels:
        value = lvl.product.unit_price * lvl.available
        writer.writerow([lvl.product.sku, lvl.product.name, lvl.available, f"{value:.2f}"])
    return buf.getvalue()


def average_price(levels: list[StockLevel]) -> Decimal | None:
    if not levels:
        return None
    total = sum((lvl.product.unit_price for lvl in levels), start=Decimal(0))
    return total / len(levels)


def paginate(items: list[str], page: int, size: int) -> list[str]:
    if page < 1 or size < 1:
        raise ValueError("page and size must be positive")
    start = (page - 1) * size
    return items[start : start + size]
