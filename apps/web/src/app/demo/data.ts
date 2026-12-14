import { readFile } from "node:fs/promises";
import path from "node:path";

import type { ReviewBundle, ReviewSummary } from "@/lib/types";

// Demo reviews are exported by `python -m codeguardian.demo export apps/web/public/demo`
// and served as static JSON, so they load instantly even while the API is asleep.
const DIR = path.join(process.cwd(), "public", "demo");

export type DemoIndexEntry = ReviewSummary & { description?: string };

export async function demoIndex(): Promise<DemoIndexEntry[]> {
  try {
    return JSON.parse(await readFile(path.join(DIR, "index.json"), "utf8"));
  } catch {
    return [];
  }
}

export async function demoBundle(slug: string): Promise<ReviewBundle | null> {
  if (!/^[a-z0-9-]+$/.test(slug)) return null;
  try {
    return JSON.parse(await readFile(path.join(DIR, `${slug}.json`), "utf8"));
  } catch {
    return null;
  }
}
