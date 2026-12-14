import Link from "next/link";

export default function Home() {
  return (
    <div className="stack" style={{ gap: 28 }}>
      <section style={{ maxWidth: 760 }}>
        <h1>Code review findings you can check.</h1>
        <p className="muted" style={{ fontSize: 17 }}>
          CodeGuardian runs deterministic analyzers (Ruff, Bandit, Semgrep, ESLint, AST checks) and
          five specialist LLM agents over Python and JavaScript/TypeScript. Every LLM claim must
          quote the code it refers to, and a deterministic validator checks that quote before you
          see it. Confidence is computed, not taken from the model.
        </p>
        <div className="row" style={{ marginTop: 18 }}>
          <Link className="btn" href="/demo">See a demo review</Link>
          <Link className="btn secondary" href="/review/new">Review your code</Link>
        </div>
      </section>
      <section className="grid2">
        <div className="panel">
          <h3>Verified, evidence-backed, or uncertain</h3>
          <p className="muted small">
            Tool findings and LLM findings that agree with a tool are <b>verified</b>. LLM findings whose
            quoted code exists are <b>evidence-backed</b>. Anything without checkable evidence is an
            <b> uncertain</b> suggestion, capped at medium severity and shown separately.
          </p>
        </div>
        <div className="panel">
          <h3>Hallucinations are rejected and counted</h3>
          <p className="muted small">
            Findings with invented line numbers or quotes that do not exist are rejected and kept
            only as a metric per agent and prompt version.
          </p>
        </div>
        <div className="panel">
          <h3>Safe with untrusted input</h3>
          <p className="muted small">
            Submitted code is never executed. Archives are checked for zip-slip and bombs, analyzer
            configs inside your code are ignored, and secrets are redacted before any model call.
          </p>
        </div>
        <div className="panel">
          <h3>Measured, not claimed</h3>
          <p className="muted small">
            An evaluation harness compares static-only, LLM-only and combined reviews on a labeled
            benchmark. Reports live in <code>eval/reports/</code>.
          </p>
        </div>
      </section>
    </div>
  );
}
