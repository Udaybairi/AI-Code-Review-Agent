"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ReviewView } from "@/components/ReviewView";
import { ApiError, api } from "@/lib/api";
import type { ReviewBundle, ReviewDetail } from "@/lib/types";
import { useReviewEvents } from "@/lib/useReviewEvents";

const NODES = [
  ["repository_parser", "Parse files"],
  ["static_analysis", "Static analysis"],
  ["redact_and_chunk", "Redact secrets & chunk"],
  ["orchestrator", "Plan agent work"],
  ["finding_validation", "Validate LLM claims"],
  ["dedup_and_conflicts", "Merge duplicates"],
  ["conflict_resolution", "Resolve conflicts"],
  ["scoring", "Score confidence"],
  ["report_generation", "Write report"],
] as const;

export function LiveReview({ id }: { id: string }) {
  const [detail, setDetail] = useState<ReviewDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.review(id).then(setDetail).catch((e) =>
      setError(e instanceof ApiError && e.status === 404 ? "Review not found (or it belongs to another session)." : "Could not load the review."),
    );
  }, [id]);
  if (error) return <div className="banner error">{error}</div>;
  if (!detail) return <div className="panel"><span className="spinner" /> Loading review…</div>;
  return <Progress id={id} initial={detail} />;
}

function Progress({ id, initial }: { id: string; initial: ReviewDetail }) {
  const router = useRouter();
  const live = useReviewEvents(id, initial.status);
  const [bundle, setBundle] = useState<ReviewBundle | null>(null);
  const done = ["completed", "failed", "cancelled"].includes(live.status);
  const loadFile = useCallback((fileId: string) => api.file(id, fileId), [id]);

  useEffect(() => {
    if (done) void api.bundle(id).then(setBundle);
  }, [done, id]);

  const actions = (
    <button
      className="btn danger"
      onClick={async () => {
        if (!confirm("Delete this review and its code now?")) return;
        await api.remove(id);
        router.push("/review/new");
      }}
    >
      Delete now
    </button>
  );

  if (bundle) {
    return (
      <div className="stack">
        {live.status === "failed" && <div className="banner error">The review failed: {bundle.detail.error ?? live.error}</div>}
        {live.status === "cancelled" && <div className="banner warn">The review was cancelled.</div>}
        <ReviewView bundle={bundle} loadFile={loadFile} markdownHref={undefined} actions={
          <>
            <button className="btn secondary" onClick={async () => {
              const md = await api.reportMarkdown(id);
              const blob = new Blob([md], { type: "text/markdown" });
              const a = document.createElement("a");
              a.href = URL.createObjectURL(blob);
              a.download = `codeguardian-${id}.md`;
              a.click();
            }}>Download report (.md)</button>
            {actions}
          </>
        } />
      </div>
    );
  }

  const agents = Object.entries(live.agents);
  return (
    <div className="stack" style={{ maxWidth: 960 }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>Reviewing {initial.source_label}</h1>
        <div className="row">
          <span className="muted small">
            {live.connection === "live" ? "live" : live.connection === "polling" ? "polling (reconnecting)" : live.connection}
          </span>
          {!done && <button className="btn secondary" onClick={() => api.cancel(id)}>Cancel</button>}
        </div>
      </div>
      {live.status === "queued" && <div className="banner info"><span className="spinner" /> Queued: another review is running. It will start shortly.</div>}
      {live.degraded && <div className="banner warn">LLM analysis partially skipped ({live.degraded}). Static findings will be complete.</div>}
      <section className="panel stack">
        <h2>Pipeline</h2>
        <div className="steps">
          {NODES.map(([key, label]) => {
            const st = live.nodes[key];
            return (
              <div key={key} className={`step ${st ?? ""}`}>
                {st === "running" ? <span className="spinner" /> : st === "done" ? "✓" : "·"} {label}
              </div>
            );
          })}
        </div>
      </section>
      {Object.keys(live.tools).length > 0 && (
        <section className="panel">
          <h2>Static tools</h2>
          <div className="row small">
            {Object.entries(live.tools).map(([tool, t]) => (
              <span key={tool} className="chip">{tool}: {t.status === "ok" ? `${t.findings} findings` : t.status}</span>
            ))}
          </div>
        </section>
      )}
      {agents.length > 0 && (
        <section className="panel stack">
          <h2>Specialist agents</h2>
          {agents.map(([name, a]) => (
            <div key={name}>
              <div className="row small" style={{ justifyContent: "space-between" }}>
                <span>{name}</span>
                <span className="muted">{a.done}/{a.total ?? "?"} chunks{a.failed ? ` · ${a.failed} failed` : ""}</span>
              </div>
              <div className="progress"><div style={{ width: `${a.total ? Math.min(100, (a.done / a.total) * 100) : 5}%` }} /></div>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
