import type {
  FileContent,
  FileInfo,
  Finding,
  Limits,
  ReportSummary,
  ReviewBundle,
  ReviewDetail,
  TelemetryRow,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(
  /\/$/,
  "",
);
const TOKEN_KEY = "cg_session";

/** RFC 9457 problem details from the API. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly title: string,
    readonly detail: string,
    readonly requestId?: string,
  ) {
    super(detail || title);
  }
}

async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let body: { title?: string; detail?: string; request_id?: string } = {};
    try {
      body = await res.json();
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, body.title ?? res.statusText, body.detail ?? "", body.request_id);
  }
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("json") ? res.json() : res.text()) as Promise<T>;
}

/**
 * Anonymous session token (Decision E, option 1). Kept in sessionStorage: it is only a
 * quota key, and the tab-scoped lifetime limits how long it can leak.
 */
export async function sessionToken(): Promise<string> {
  const existing = sessionStorage.getItem(TOKEN_KEY);
  if (existing) return existing;
  const res = await fetch(`${API_URL}/api/v1/sessions`, { method: "POST" });
  const { token } = await parse<{ token: string }>(res);
  sessionStorage.setItem(TOKEN_KEY, token);
  return token;
}

async function request<T>(path: string, init: RequestInit = {}, auth = true): Promise<T> {
  const headers = new Headers(init.headers);
  if (auth) headers.set("Authorization", `Bearer ${await sessionToken()}`);
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (res.status === 401 && auth) {
    sessionStorage.removeItem(TOKEN_KEY); // expired: get a fresh one once
    headers.set("Authorization", `Bearer ${await sessionToken()}`);
    return parse<T>(await fetch(`${API_URL}${path}`, { ...init, headers }));
  }
  return parse<T>(res);
}

type Created = { review_id: string; ws_url: string };

export const api = {
  health: () => fetch(`${API_URL}/healthz`, { cache: "no-store" }).then((r) => r.ok),
  limits: () => request<Limits>("/api/v1/meta/limits", {}, false),
  paste: (filename: string, content: string) =>
    request<Created>("/api/v1/reviews/paste", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename, content }),
    }),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Created>("/api/v1/reviews/upload", { method: "POST", body: form });
  },
  github: (url: string, ref?: string) =>
    request<Created>("/api/v1/reviews/github", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, ref: ref || null }),
    }),
  review: (id: string) => request<ReviewDetail>(`/api/v1/reviews/${id}`),
  cancel: (id: string) => request<unknown>(`/api/v1/reviews/${id}/cancel`, { method: "POST" }),
  remove: (id: string) => request<unknown>(`/api/v1/reviews/${id}`, { method: "DELETE" }),
  ticket: (id: string) =>
    request<{ ticket: string }>(`/api/v1/reviews/${id}/ws-ticket`, { method: "POST" }),
  events: (id: string, afterSeq: number) =>
    request<{ events: { seq: number; type: string; payload: Record<string, unknown> }[]; last_seq: number; status: string }>(
      `/api/v1/reviews/${id}/events?after_seq=${afterSeq}`,
    ),
  reportMarkdownUrl: (id: string) => `${API_URL}/api/v1/reviews/${id}/report?format=md`,

  /** Load everything for the finished-review view. */
  async bundle(id: string): Promise<ReviewBundle> {
    const [detail, files, findings, report, telemetry] = await Promise.all([
      request<ReviewDetail>(`/api/v1/reviews/${id}`),
      request<FileInfo[]>(`/api/v1/reviews/${id}/files`),
      request<{ items: Finding[] }>(
        `/api/v1/reviews/${id}/findings?include_uncertain=true&limit=200`,
      ),
      request<ReportSummary>(`/api/v1/reviews/${id}/report`).catch(() => null),
      request<TelemetryRow[]>(`/api/v1/reviews/${id}/telemetry`),
    ]);
    return { detail, files, contents: {}, findings: findings.items, report, telemetry };
  },
  file: (id: string, fileId: string) =>
    request<FileContent>(`/api/v1/reviews/${id}/files/${fileId}`),
  async reportMarkdown(id: string): Promise<string> {
    return request<string>(`/api/v1/reviews/${id}/report?format=md`);
  },
};
