import React, { useState } from "react";
import { api } from "../api.js";
import { useApi, useAction, Card, Badge, Err, tone } from "../ui.jsx";

export default function Knowledge() {
  const [q, setQ] = useState(""); const [mode, setMode] = useState("hybrid"); const [ans, setAns] = useState(null);
  const [limit, setLimit] = useState(10); const [inc, setInc] = useState(true);
  const ask = useAction(); const ing = useAction();
  const status = useApi("t1", "/ingestion/status"); const arts = useApi("t1", "/articles?limit=200");
  return (
    <div className="stack">
      <Card title="Ask the Knowledge Brain">
        <form className="row" onSubmit={(e) => { e.preventDefault(); ask.run(async () => setAns(await api("t1", "/query", { method: "POST", body: { question: q, mode } }))); }}>
          <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. How do I import members via CSV?" />
          <select value={mode} onChange={(e) => setMode(e.target.value)}><option>hybrid</option><option>vector</option><option>keyword</option></select>
          <button disabled={ask.busy || q.length < 3}>{ask.busy ? "Thinking…" : "Ask"}</button>
        </form>
        <Err msg={ask.error} />
        {ans && <div className="answer">
          <div className="row"><Badge tone={tone(ans.status)}>{ans.status}</Badge>{ans.needs_human && <Badge tone="amber">needs human{ans.escalation_id ? ` · escalation #${ans.escalation_id}` : ""}</Badge>}
            <span className="muted">{ans.retrieval.mode} · {ans.latency_ms} ms · {ans.model}</span></div>
          <p className="pre">{ans.answer}</p>
          {ans.citations.length > 0 && <ol className="cites">{ans.citations.map((c) => <li key={c.source_id}><a href={c.url} target="_blank" rel="noreferrer">{c.title}</a> <span className="muted">— {c.section} ({c.source_type})</span></li>)}</ol>}
          <details><summary>Retrieved chunks ({ans.retrieval.hits.length})</summary><table><thead><tr><th>#</th><th>Title</th><th>Type</th><th>KW rank</th><th>Vec rank</th><th>Cosine</th></tr></thead>
            <tbody>{ans.retrieval.hits.map((h) => <tr key={h.chunk_id}><td>{h.source_id}</td><td>{h.title} · {h.section}</td><td>{h.source_type}</td><td>{h.keyword_rank ?? "—"}</td><td>{h.vector_rank ?? "—"}</td><td>{h.vector_score ?? "—"}</td></tr>)}</tbody></table></details>
        </div>}
      </Card>
      <Card title="Ingestion" actions={<>
        <label className="muted">Limit <input type="number" min="1" value={limit} onChange={(e) => setLimit(+e.target.value)} style={{ width: 70 }} /></label>
        <label className="muted"><input type="checkbox" checked={inc} onChange={(e) => setInc(e.target.checked)} /> incremental</label>
        <button disabled={ing.busy} onClick={() => ing.run(async () => { await api("t1", "/ingestion/run", { method: "POST", body: { limit, incremental: inc } }); status.reload(); })}>Run ingestion</button>
        <button className="ghost" onClick={() => { status.reload(); arts.reload(); }}>Refresh</button></>}>
        <Err msg={ing.error || status.error} />
        {status.data && <>
          <p className="muted">Embedding model: {status.data.embedding_model} · next scheduled sync: {status.data.next_scheduled_sync || "scheduler off"} {status.data.running && <Badge tone="amber">running</Badge>}</p>
          <div className="row wrap">{Object.entries(status.data.pages_by_crawl_status).map(([k, v]) => <Badge key={k} tone={tone(k)}>{k}: {v}</Badge>)}
            {Object.entries(status.data.images).map(([k, v]) => <Badge key={"i" + k}>images {k}: {v}</Badge>)}
            {Object.entries(status.data.chunks).map(([k, v]) => <Badge key={"c" + k}>{k} chunks: {v}</Badge>)}</div>
          <table><thead><tr><th>Run</th><th>Mode</th><th>Status</th><th>Indexed</th><th>Failed</th><th>Started</th></tr></thead>
            <tbody>{status.data.runs.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.mode}</td><td><Badge tone={tone(r.status)}>{r.status}</Badge></td><td>{r.stats.pages_indexed ?? "—"}</td><td>{r.stats.pages_failed ?? "—"}</td><td>{r.started_at}</td></tr>)}</tbody></table>
        </>}
      </Card>
      <Card title={`Indexed articles (${arts.data?.total ?? 0})`}>
        <Err msg={arts.error} />
        <table><thead><tr><th>Title</th><th>Chunks</th><th>Images</th><th>Analyzed</th><th>Updated</th></tr></thead>
          <tbody>{arts.data?.items.map((a) => <tr key={a.url}><td><a href={a.url} target="_blank" rel="noreferrer">{a.title}</a></td><td>{a.chunks}</td><td>{a.images}</td><td>{a.images_analyzed}</td><td>{a.updated_at?.slice(0, 10)}</td></tr>)}</tbody></table>
      </Card>
    </div>
  );
}
