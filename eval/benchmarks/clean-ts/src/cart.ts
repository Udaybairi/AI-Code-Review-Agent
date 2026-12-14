export type LineItem = { sku: string; unitPriceCents: number; quantity: number };

export class Cart {
  private readonly items = new Map<string, LineItem>();

  add(item: LineItem): void {
    if (item.quantity <= 0) {
      throw new Error("quantity must be positive");
    }
    const existing = this.items.get(item.sku);
    if (existing) {
      this.items.set(item.sku, { ...existing, quantity: existing.quantity + item.quantity });
    } else {
      this.items.set(item.sku, { ...item });
    }
  }

  remove(sku: string): boolean {
    return this.items.delete(sku);
  }

  get lines(): LineItem[] {
    return [...this.items.values()];
  }

  totalCents(): number {
    let total = 0;
    for (const line of this.items.values()) {
      total += line.unitPriceCents * line.quantity;
    }
    return total;
  }
}

export function formatCents(cents: number, currency = "USD"): string {
  return new Intl.NumberFormat("en-US", { style: "currency", currency }).format(cents / 100);
}

export function applyDiscount(totalCents: number, percent: number): number {
  if (percent < 0 || percent > 100) {
    throw new RangeError("percent must be between 0 and 100");
  }
  return Math.round(totalCents * (1 - percent / 100));
}
