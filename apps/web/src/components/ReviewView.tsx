"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";

import type { FileContent, Finding, ReviewBundle } from "@/lib/types";

const CodeViewer = dynamic(() => import("./CodeViewer").then((m) => m.CodeViewer), {
  ssr: false,
  loading: () => <div className="panel muted">Loading editor…</div>,
});

const SEVERITIES = ["critical", "high", "medium", "low"] as const;
const CATEGORIES = ["security", "bug", "performance", "quality", "testing"] as const;

type Props = {
  bundle: ReviewBundle;
  loadFile?: (fileId: string) => Promise<FileContent>;
  markdownHref?: string;
  actions?: React.ReactNode;
};

export function ReviewView({ bundle, loadFile, markdownHref, actions }: Props) {
  const { detail, files, findings, report, telemetry } = bundle;
  const [sev, setSev] = useState<Set<string>>(new Set(SEVERITIES));
  const [cat, setCat] = useState<string>("all");
  const [showUncertain, setShowUncertain] = useState(false);
  const [fileId, setFileId] = useState<string | null>(null);
  const [selected, setSelected] = useState<Finding | null>(null);
  const [contents, setContents] = useState<Record<string, FileContent>>(bundle.contents);
  const [fileError, setFileError] = useState<string | null>(null);

  const visible = useMemo(
    () =>
      findings.filter(
        (f) =>
          (showUncertain || f.verification_status !== "uncertain") &&
          sev.has(f.severity) &&
          (cat === "all" || f.category.startsWith(`${cat}.`) || (cat === "other" &&
            !CATEGORIES.some((c) => f.category.startsWith(`${c}.`)))) &&
          (!fileId || f.file_id === fileId),
      ),
    [findings, sev, cat, showUncertain, fileId],
  );

  const activeFileId = selected?.file_id ?? fileId ?? files.find((f) => !f.skipped)?.id ?? null;
  const activeFile = files.find((f) => f.id === activeFileId);

  useEffect(() => {
    if (!activeFileId || contents[activeFileId] || !loadFile) return;
    setFileError(null);
    loadFile(activeFileId)
      .then((c) => setContents((prev) => ({ ...prev, [activeFileId]: c })))
      .catch((e: Error) => setFileError(e.message));
  }, [activeFileId, contents, loadFile]);

  const counts = detail.counts;
  const llmProvider = report?.config?.llm_provider ?? (detail.config as { llm_provider?: string }).llm_provider;
  const totalTokens = detail.total_input_tokens + detail.total_output_tokens;

  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div>
          <h1 style={{ marginBottom: 4 }}>{detail.source_label ?? "Review"}</h1>
          <div className="muted small">
            {detail.input_kind} · {detail.status}
            {detail.completed_at ? ` · ${new Date(detail.completed_at).toLocaleString()}` : ""}
            {report ? ` · health score ${report.health_score}/100` : ""}
          </div>
        </div>
        <div className="row">
          {markdownHref && (
            <a className="btn secondary" href={markdownHref} target="_blank" rel="noreferrer">
              Markdown report
            </a>
          )}
          {actions}
        </div>
      </div>

      {detail.degraded && (
        <div className="banner warn" role="status">
          <b>LLM analysis partially skipped</b>{" "}
          ({detail.degraded_reason === "llm_disabled"
            ? "no LLM configured: this review shows deterministic static-analysis findings only"
            : detail.degraded_reason === "quota_exhausted"
              ? `daily model quota reached${report?.skipped_agents?.length ? `; skipped agents: ${report.skipped_agents.join(", ")}` : ""}`
              : `${report?.agent_failures ?? "some"} agent call(s) failed`}
          ). Static-tool findings are complete.
        </div>
      )}
      {detail.purged && (
        <div className="banner info">Code for this review was deleted by the retention policy; findings and metrics remain.</div>
      )}

      <div className="stats">
        {SEVERITIES.map((s) => (
          <div className="stat" key={s}>
            <div className="n">{counts[s]}</div>
            <div className="l"><span className={`sev ${s}`}>{s}</span></div>
          </div>
        ))}
        <div className="stat">
          <div className="n">{counts.uncertain}</div>
          <div className="l"><span className="sev uncertain">uncertain</span></div>
        </div>
        <div className="stat">
          <div className="n">${Number(detail.total_cost_usd).toFixed(4)}</div>
          <div className="l">LLM cost · {totalTokens.toLocaleString()} tok</div>
        </div>
      </div>

      <div className="panel row small">
        <span className="muted">Severity</span>
        {SEVERITIES.map((s) => (
          <label key={s} className="row" style={{ gap: 4, margin: 0 }}>
            <input
              type="checkbox"
              checked={sev.has(s)}
              onChange={() => {
                const next = new Set(sev);
                if (next.has(s)) next.delete(s);
                else next.add(s);
                setSev(next);
              }}
            />
            {s}
          </label>
        ))}
        <span className="muted" style={{ marginLeft: 12 }}>Category</span>
        <select value={cat} onChange={(e) => setCat(e.target.value)} style={{ width: 150 }}>
          <option value="all">all</option>
          {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
          <option value="other">other</option>
        </select>
        <label className="row" style={{ gap: 4, margin: "0 0 0 12px" }}>
          <input type="checkbox" checked={showUncertain} onChange={(e) => setShowUncertain(e.target.checked)} />
          show uncertain suggestions
        </label>
        <span className="muted" style={{ marginLeft: "auto" }}>{visible.length} shown</span>
      </div>

      <div className="layout">
        <aside className="panel">
          <h3>Files</h3>
          <ul className="files">
            <li>
              <button className="file-btn" aria-current={fileId === null} onClick={() => { setFileId(null); setSelected(null); }}>
                <span>All files</span>
              </button>
            </li>
            {files.map((f) => {
              const n = Object.values(f.finding_counts).reduce((a, b) => a + b, 0);
              return (
                <li key={f.id}>
                  <button
                    className="file-btn"
                    aria-current={fileId === f.id}
                    disabled={f.skipped}
                    title={f.skipped ? `skipped: ${f.skip_reason}` : f.path}
                    onClick={() => { setFileId(f.id); setSelected(null); }}
                  >
                    <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{f.path}</span>
                    <span className="count">{f.skipped ? "skip" : n}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </aside>

        <section className="findings" aria-label="Findings">
          {visible.length === 0 && <div className="panel muted">No findings match these filters.</div>}
          {visible.map((f) => (
            <button
              key={f.id}
              className={`finding${f.likely_false_positive ? " fp" : ""}`}
              aria-current={selected?.id === f.id}
              onClick={() => setSelected(f)}
            >
              <div className="row" style={{ gap: 6 }}>
                <span className={`sev ${f.verification_status === "uncertain" ? "uncertain" : f.severity}`}>
                  {f.verification_status === "uncertain" ? "suggestion" : f.severity}
                </span>
                <span className={`chip ${f.verification_status}`}>{f.verification_status.replace("_", " ")}</span>
                <span className="chip">{f.category}</span>
                {f.confidence !== null && <span className="muted small">conf {f.confidence.toFixed(2)}</span>}
              </div>
              <div className="title">{f.title}</div>
              <div className="muted small mono">{f.path}:{f.start_line}{f.end_line !== f.start_line ? `-${f.end_line}` : ""}</div>
            </button>
          ))}
        </section>

        <section className="stack">
          {selected && <FindingDetail f={selected} />}
          {activeFile && contents[activeFile.id] ? (
            <CodeViewer
              path={activeFile.path}
              language={activeFile.language}
              content={contents[activeFile.id].content}
              findings={findings.filter((f) => f.file_id === activeFile.id && (showUncertain || f.verification_status !== "uncertain"))}
              focusLine={selected?.start_line}
            />
          ) : (
            <div className="panel muted">{fileError ?? (activeFile ? "Loading file…" : "Select a file.")}</div>
          )}
        </section>
      </div>

      <div className="grid2">
        <section className="panel">
          <h2>How this review was produced</h2>
          <ul className="small" style={{ paddingLeft: 18, margin: 0 }}>
            <li>Static tools and AST checks: Ruff, Bandit, Semgrep, ESLint (with CodeGuardian&apos;s own configs).</li>
            <li>LLM provider: <code>{llmProvider ?? "?"}</code>{report?.config?.models ? ` (${Object.values(report.config.models).join(", ")})` : ""}.</li>
            <li>Every LLM claim must quote the code; quotes are checked deterministically before anything is shown.</li>
            {report && report.rejected_llm_findings.length > 0 && (
              <li>
                Rejected LLM findings (not shown):{" "}
                {report.rejected_llm_findings.map((r) => `${r.agent}/${r.reason} × ${r.count}`).join(", ")}
              </li>
            )}
            {report && report.files_skipped.length > 0 && (
              <li>Skipped files: {report.files_skipped.map((s) => `${s.path} (${s.reason})`).join(", ")}</li>
            )}
          </ul>
        </section>
        <section className="panel">
          <h2>Telemetry</h2>
          <TelemetryTable rows={telemetry} />
        </section>
      </div>
    </div>
  );
}

function FindingDetail({ f }: { f: Finding }) {
  return (
    <article className="panel detail stack" aria-label="Finding detail">
      <div className="row" style={{ gap: 6 }}>
        <span className={`sev ${f.verification_status === "uncertain" ? "uncertain" : f.severity}`}>{f.severity}</span>
        <span className={`chip ${f.verification_status}`}>{f.verification_status.replace("_", " ")}</span>
        {f.confidence !== null && <span className="chip">confidence {f.confidence.toFixed(2)}</span>}
      </div>
      <h2 style={{ margin: 0 }}>{f.title}</h2>
      {f.likely_false_positive && (
        <div className="banner warn small">An agent disputed this tool finding and the reviewer model agreed. It is kept (static findings are never removed by an LLM) but likely a false positive.</div>
      )}
      {f.explanation && <p style={{ margin: 0 }}>{f.explanation}</p>}
      {f.why_it_matters && <p className="small" style={{ margin: 0 }}><b>Why it matters:</b> {f.why_it_matters}</p>}
      {f.recommended_fix && <p className="small" style={{ margin: 0 }}><b>Fix:</b> {f.recommended_fix}</p>}
      {f.suggested_code && <pre>{f.suggested_code}</pre>}
      <div className="small">
        <b>Sources</b>{" "}
        {f.sources.map((s, i) => (
          <span key={i} className="chip" style={{ marginRight: 4 }}>
            {s.type}:{s.name}{s.rule_id ? ` ${s.rule_id}` : ""}
          </span>
        ))}
      </div>
      {(f.evidence ?? []).length > 0 && (
        <div className="small">
          <b>Evidence</b>
          {(f.evidence ?? []).map((e, i) => (
            <div key={i} className="muted" style={{ marginTop: 4 }}>
              <span className="chip">{e.kind}</span> {e.source_name ?? ""}{" "}
              {e.start_line ? `L${e.start_line}` : ""}: <span className="mono">{e.content}</span>
            </div>
          ))}
        </div>
      )}
      {f.conflict_note && <div className="muted small">{f.conflict_note}</div>}
    </article>
  );
}

function TelemetryTable({ rows }: { rows: ReviewBundle["telemetry"] }) {
  const agg = new Map<string, { runs: number; failed: number; cached: number; tin: number; tout: number; cost: number; ms: number; model: string | null }>();
  for (const r of rows) {
    const a = agg.get(r.agent) ?? { runs: 0, failed: 0, cached: 0, tin: 0, tout: 0, cost: 0, ms: 0, model: r.model };
    a.runs += 1;
    a.failed += ["failed", "invalid_output", "skipped_quota", "timeout"].includes(r.status) ? 1 : 0;
    a.cached += r.status === "cached" ? 1 : 0;
    a.tin += r.input_tokens;
    a.tout += r.output_tokens + r.thinking_tokens;
    a.cost += Number(r.cost_usd);
    a.ms += r.latency_ms;
    agg.set(r.agent, a);
  }
  return (
    <table>
      <thead>
        <tr><th>Agent / tool</th><th>Runs</th><th>Failed</th><th>Tokens in/out</th><th>Cost</th><th>Time</th></tr>
      </thead>
      <tbody>
        {[...agg.entries()].map(([name, a]) => (
          <tr key={name}>
            <td>{name}{a.model ? <span className="muted"> · {a.model}</span> : null}</td>
            <td>{a.runs}{a.cached ? ` (${a.cached} cached)` : ""}</td>
            <td>{a.failed}</td>
            <td>{a.tin.toLocaleString()} / {a.tout.toLocaleString()}</td>
            <td>${a.cost.toFixed(4)}</td>
            <td>{(a.ms / 1000).toFixed(1)}s</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
