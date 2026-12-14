"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, api } from "@/lib/api";
import type { Limits } from "@/lib/types";

type Mode = "paste" | "upload" | "github";

export default function NewReview() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("paste");
  const [limits, setLimits] = useState<Limits | null>(null);
  const [waking, setWaking] = useState(false);
  const [filename, setFilename] = useState("app.py");
  const [content, setContent] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [ref, setRef] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // Render's free instance sleeps; the first request can take ~1 minute (doc 01 C8).
    const slow = setTimeout(() => setWaking(true), 2500);
    api.limits()
      .then(setLimits)
      .catch(() => setError("The API is not reachable right now. Demo reviews still work."))
      .finally(() => { clearTimeout(slow); setWaking(false); });
    return () => clearTimeout(slow);
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const created =
        mode === "paste" ? await api.paste(filename, content)
        : mode === "upload" ? await api.upload(file as File)
        : await api.github(url, ref);
      router.push(`/reviews/${created.review_id}`);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.title}: ${err.detail}` : "Request failed.");
      setBusy(false);
    }
  }

  const ready =
    (mode === "paste" && content.trim().length > 0 && filename.trim().length > 0) ||
    (mode === "upload" && file !== null) ||
    (mode === "github" && url.startsWith("https://github.com/"));

  return (
    <div className="stack" style={{ maxWidth: 900 }}>
      <h1>Review code</h1>
      {waking && <div className="banner info"><span className="spinner" /> Waking up the server (free tier, can take about a minute)…</div>}
      {limits && (
        <div className="banner warn small">
          {limits.llm_provider_notice}
          <div className="muted" style={{ marginTop: 4 }}>
            Limits: {limits.max_files} files, {limits.max_file_lines} lines per file, {limits.max_upload_mb} MB
            upload, {limits.live_reviews_per_day} live reviews per day.
            {!limits.llm_enabled && " LLM analysis is disabled on this server: reviews are static-only."}
          </div>
        </div>
      )}
      <form className="panel" onSubmit={submit}>
        <div className="tabs" role="tablist">
          {(["paste", "upload", "github"] as Mode[]).map((m) => (
            <button key={m} type="button" role="tab" className="tab" aria-selected={mode === m} onClick={() => setMode(m)}>
              {m === "paste" ? "Paste code" : m === "upload" ? "Upload file or ZIP" : "Public GitHub repo"}
            </button>
          ))}
        </div>
        {mode === "paste" && (
          <div className="stack">
            <div>
              <label htmlFor="fn">File name (sets the language: .py, .js, .ts, .tsx)</label>
              <input id="fn" type="text" value={filename} onChange={(e) => setFilename(e.target.value)} />
            </div>
            <div>
              <label htmlFor="code">Code</label>
              <textarea id="code" value={content} onChange={(e) => setContent(e.target.value)} spellCheck={false} placeholder="def handler(request): ..." />
            </div>
          </div>
        )}
        {mode === "upload" && (
          <div>
            <label htmlFor="file">A single .py/.js/.jsx/.ts/.tsx file, or a .zip of a project</label>
            <input id="file" type="file" accept=".py,.js,.jsx,.mjs,.cjs,.ts,.tsx,.zip" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </div>
        )}
        {mode === "github" && (
          <div className="stack">
            <div>
              <label htmlFor="url">Repository URL</label>
              <input id="url" type="url" placeholder="https://github.com/owner/repo" value={url} onChange={(e) => setUrl(e.target.value)} />
            </div>
            <div>
              <label htmlFor="ref">Branch, tag or commit (optional)</label>
              <input id="ref" type="text" value={ref} onChange={(e) => setRef(e.target.value)} />
            </div>
          </div>
        )}
        {error && <div className="banner error" style={{ marginTop: 12 }}>{error}</div>}
        <div className="row" style={{ marginTop: 16 }}>
          <button className="btn" type="submit" disabled={!ready || busy}>{busy ? "Submitting…" : "Start review"}</button>
        </div>
      </form>
    </div>
  );
}
