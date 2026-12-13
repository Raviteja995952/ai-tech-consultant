import React from "react";
import { SERVICES } from "../api.js";
import { useApi, Card, Stat, Badge, Err } from "../ui.jsx";

function Service({ svc, statsPath, render }) {
  const h = useApi(svc, "/health"); const s = useApi(svc, statsPath);
  return (
    <Card title={SERVICES[svc].name} actions={<Badge tone={h.error ? "red" : "green"}>{h.error ? "offline" : "online"}</Badge>}>
      <Err msg={h.error || s.error} />
      {h.data && <p className="muted">{h.data.ai_provider} · {h.data.model}{h.data.embedding_model ? ` · ${h.data.embedding_model}` : ""}</p>}
      {s.data && <div className="stats">{render(s.data)}</div>}
    </Card>
  );
}
export default function Overview() {
  return (
    <div className="grid3">
      <Service svc="t1" statsPath="/stats" render={(d) => <>
        <Stat label="Articles indexed" value={d.articles} /><Stat label="Chunks" value={d.chunks} /><Stat label="Screenshots analyzed" value={d.screenshots_analyzed} />
        <Stat label="Open escalations" value={d.open_escalations} /><Stat label="LLM cost (USD)" value={d.llm_calls.cost_usd} /><Stat label="Avg query ms" value={d.avg_query_latency_ms} /></>} />
      <Service svc="t2" statsPath="/stats" render={(d) => <>
        <Stat label="Emails" value={d.emails_total} /><Stat label="Processed" value={d.processed} /><Stat label="Pending review" value={d.by_status.pending_review ?? 0} />
        <Stat label="Approved unchanged" value={d.approved_unchanged} /><Stat label="Approved edited" value={d.approved_edited} /><Stat label="Rejected" value={d.rejected} /></>} />
      <Service svc="t3" statsPath="/stats" render={(d) => <>
        <Stat label="Projects" value={d.projects} /><Stat label="Transcripts" value={d.transcripts} /><Stat label="Draft versions" value={d.versions_by_status.draft ?? 0} />
        <Stat label="Approved versions" value={d.versions_by_status.approved ?? 0} /><Stat label="LLM calls" value={d.llm_calls.count} /><Stat label="LLM cost (USD)" value={d.llm_calls.cost_usd} /></>} />
    </div>
  );
}
