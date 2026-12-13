import React from "react";
import { SERVICES } from "../api.js";
import { useApi, Card, Badge, Err } from "../ui.jsx";

function EvalCard({ svc }) {
  const r = useApi(svc, "/evals/latest");
  return <Card title={`${SERVICES[svc].name} evaluations`}>
    {r.error ? <p className="muted">{r.error}</p> : r.data && <>
      <p className="muted">Run at {r.data.run_at} · {r.data.cases} cases</p>
      <table><thead><tr><th>Model</th><th>Pass rate</th><th>p50 ms</th><th>p95 ms</th><th>Cost USD</th><th>429s</th><th>Metrics</th></tr></thead>
        <tbody>{(r.data.models || []).map((m) => <tr key={m.model}><td>{m.model}</td><td><Badge tone={m.pass_rate >= 0.8 ? "green" : "amber"}>{(m.pass_rate * 100).toFixed(0)}%</Badge></td><td>{m.p50_ms ?? m.avg_latency_ms}</td><td>{m.p95_ms ?? "—"}</td><td>{m.cost_usd}</td><td>{m.errors_429 ?? 0}</td>
          <td className="muted">{Object.entries(m.metrics || {}).map(([k, v]) => `${k}: ${v}`).join(" · ")}</td></tr>)}</tbody></table>
      {r.data.failures?.length > 0 && <details><summary>Failures ({r.data.failures.length})</summary><ul>{r.data.failures.map((f, i) => <li key={i}>{f.model} · {f.case_id}: {f.reason.slice(0, 160)}</li>)}</ul></details>}
    </>}
  </Card>;
}
export default function Evals() { return <div className="stack">{["t1", "t2", "t3"].map((s) => <EvalCard key={s} svc={s} />)}</div>; }
