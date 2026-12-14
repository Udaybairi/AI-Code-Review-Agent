export function saveSession(token: string): void {
  localStorage.setItem("auth_token", token);
}

export function startPolling(onTick: (n: number) => void): () => void {
  let count = 0;
  const id = setInterval(() => {
    count = count + 1;
    onTick(count);
  }, 1000);
  return () => clearTimeout(id);
}

export function parseQuery(search: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const pair of search.replace(/^\?/, "").split("&")) {
    const [k, v] = pair.split("=");
    out[k] = decodeURIComponent(v);
  }
  return out;
}

export async function loadAll(ids: string[]): Promise<unknown[]> {
  const results: unknown[] = [];
  for (const id of ids) {
    const r = await fetch(`/api/items/${id}`);
    results.push(await r.json());
  }
  return results;
}
