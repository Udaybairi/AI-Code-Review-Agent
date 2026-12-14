from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from inventory.models import Product


class ProductRepository:
    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path)
        try:
            yield conn
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get(self, sku: str) -> Product | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT sku, name, unit_price FROM products WHERE sku = ?", (sku,)
            ).fetchone()
        if row is None:
            return None
        return Product(row[0], row[1], Decimal(row[2]))

    def search(self, term: str, limit: int = 50) -> list[Product]:
        pattern = f"%{term}%"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT sku, name, unit_price FROM products WHERE name LIKE ? LIMIT ?",
                (pattern, limit),
            ).fetchall()
        return [Product(r[0], r[1], Decimal(r[2])) for r in rows]

    def get_many(self, skus: list[str]) -> dict[str, Product]:
        if not skus:
            return {}
        placeholders = ",".join("?" for _ in skus)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT sku, name, unit_price FROM products WHERE sku IN ({placeholders})",  # noqa: S608
                skus,
            ).fetchall()
        return {r[0]: Product(r[0], r[1], Decimal(r[2])) for r in rows}

    def save(self, product: Product) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO products (sku, name, unit_price) VALUES (?, ?, ?) "
                "ON CONFLICT(sku) DO UPDATE SET name = excluded.name, "
                "unit_price = excluded.unit_price",
                (product.sku, product.name, str(product.unit_price)),
            )
