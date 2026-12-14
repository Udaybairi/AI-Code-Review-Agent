import Link from "next/link";

import { demoIndex } from "./data";

export default async function DemoList() {
  const demos = await demoIndex();
  return (
    <div className="stack">
      <h1>Demo reviews</h1>
      <p className="muted">Pre-computed reviews of small sample projects written for this demo. No sign-up, no waiting.</p>
      {demos.length === 0 && <div className="panel muted">No demo data exported yet.</div>}
      <div className="grid2">
        {demos.map((d) => (
          <Link key={d.id} href={`/demo/${d.demo_slug}`} className="panel" style={{ color: "inherit" }}>
            <h3>{d.demo_slug}</h3>
            <p className="muted small" style={{ margin: "0 0 8px" }}>{d.description}</p>
            <div className="row small">
              {(["critical", "high", "medium", "low"] as const).map((s) => (
                <span key={s}><span className={`sev ${s}`}>{d.counts[s]}</span> {s}</span>
              ))}
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
