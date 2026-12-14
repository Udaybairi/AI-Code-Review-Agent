from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    unit_price: Decimal

    def __post_init__(self) -> None:
        if self.unit_price < 0:
            raise ValueError("unit_price must be non-negative")


@dataclass
class StockLevel:
    product: Product
    quantity: int = 0
    reserved: int = 0

    @property
    def available(self) -> int:
        return self.quantity - self.reserved

    def reserve(self, amount: int) -> None:
        if amount <= 0:
            raise ValueError("amount must be positive")
        if amount > self.available:
            raise InsufficientStock(self.product.sku, amount, self.available)
        self.reserved += amount

    def release(self, amount: int) -> None:
        self.reserved = max(0, self.reserved - amount)


@dataclass
class Warehouse:
    name: str
    levels: dict[str, StockLevel] = field(default_factory=dict)

    def add(self, product: Product, quantity: int) -> None:
        level = self.levels.setdefault(product.sku, StockLevel(product))
        level.quantity += quantity

    def value(self) -> Decimal:
        return sum(
            (lvl.product.unit_price * lvl.quantity for lvl in self.levels.values()),
            start=Decimal(0),
        )


class InsufficientStock(Exception):
    def __init__(self, sku: str, requested: int, available: int) -> None:
        super().__init__(f"{sku}: requested {requested}, available {available}")
        self.sku = sku
        self.requested = requested
        self.available = available
