import React, { useState } from "react";
import { api } from "../api.js";
import { useApi, useAction, Card, Badge, Err, tone } from "../ui.jsx";

const List = ({ items }) => <ul>{(items || []).map((x, i) => <li key={i}>{typeof x === "string" ? x : JSON.stringify(x)}</li>)}</ul>;

export function VersionView({ v }) {
  const p = v.payload; const est = p.estimate; const pr = p.proposal; const cr = p.change_report;
  return (
    <div className="stack">
      {cr && <Card title={`Change report vs approved v${cr.baseline_version}`}>
        <div className="row wrap"><Badge tone="green">added {cr.added.length}</Badge><Badge tone="red">removed {cr.removed.length}</Badge><Badge tone="amber">modified {cr.modified.length}</Badge>
          <Badge>unchanged {cr.unchanged.length}</Badge><Badge>timeline {cr.timeline.baseline} → {cr.timeline.new} ({cr.timeline.delta_days ?? "?"} days)</Badge>
          <Badge>likely hours Δ {cr.estimate_delta_hours?.likely}</Badge></div>
        <h4>Out of scope / change requests</h4><ul>{cr.out_of_scope.map((o, i) => <li key={i}><b>{o.requirement}</b> <span className="muted">— {o.reason} ({o.speaker} {o.timestamp})</span></li>)}</ul>
        <h4>Removed</h4><ul>{cr.removed.map((r, i) => <li key={i}>{r.baseline.id}: {r.baseline.description}</li>)}</ul>
        <h4>Modified</h4><ul>{cr.modified.map((m, i) => <li key={i}>{m.baseline.id}: {m.baseline.description} → <b>{m.followup.description}</b></li>)}</ul>
      </Card>}
      <Card title="Requirements & feasibility (Task 1)">
        <table><thead><tr><th>ID</th><th>Requirement</th><th>Source</th><th>Priority</th><th>Feasibility</th></tr></thead>
          <tbody>{p.requirements.map((r) => { const f = p.feasibility.find((x) => x.id === r.id); return <tr key={r.id}><td>{r.id}</td><td>{r.description}{!r.explicit && <Badge>inferred</Badge>}{r.status !== "proposed" && <Badge tone="amber">{r.status}</Badge>}</td>
            <td className="muted">{r.speaker} {r.timestamp}</td><td>{r.priority}</td><td>{f && <><Badge tone={tone(f.classification)}>{f.classification}</Badge>{f.evidence_urls.slice(0, 2).map((u) => <a key={u} href={u} target="_blank" rel="noreferrer"> [doc]</a>)}</>}</td></tr>; })}</tbody></table>
      </Card>
      <Card title="Scope of Work">
        <p><b>Objective:</b> {p.scope.objective}</p><p><b>Problem:</b> {p.scope.problem}</p><p><b>Solution:</b> {p.scope.solution}</p>
        <h4>Deliverables</h4><ul>{p.scope.deliverables.map((d) => <li key={d.id}><b>{d.id} {d.title}</b> — {d.description} <span className="muted">{(d.requirement_ids || []).join(", ")}</span></li>)}</ul>
        <div className="grid2">{["agreed_requirements", "exclusions", "assumptions", "dependencies", "acceptance_criteria", "client_responsibilities", "open_questions", "risks"].map((k) => <div key={k}><h4>{k.replace(/_/g, " ")}</h4><List items={p.scope[k]} /></div>)}</div>
      </Card>
      <Card title={`Estimate: ${est.totals.low} / ${est.totals.likely} / ${est.totals.high} hours (low / likely / high)`}>
        <table><thead><tr><th>Deliverable</th><th>Task</th><th>Low</th><th>Likely</th><th>High</th><th>Uncertainty</th><th>Reasoning</th></tr></thead>
          <tbody>{est.tasks.map((t, i) => <tr key={i}><td>{t.deliverable_id}</td><td>{t.task}</td><td>{t.low}</td><td>{t.likely}</td><td>{t.high}</td><td>{t.uncertainty}</td><td className="muted">{t.reasoning}</td></tr>)}</tbody></table>
      </Card>
      <Card title={pr.title || "Proposal"}>
        <p>{pr.executive_summary}</p><p className="pre">{pr.approach}</p><p><b>Timeline:</b> {typeof pr.timeline === "string" ? pr.timeline : JSON.stringify(pr.timeline)}</p>
        <p><b>Investment:</b> {pr.pricing.currency} {pr.pricing.price_low} – {pr.pricing.price_high} (likely {pr.pricing.price_likely}) at {pr.pricing.hourly_rate}/h · target {pr.target_delivery_date}</p>
        {pr.consistency_issues?.length > 0 && <Err msg={"Consistency issues: " + pr.consistency_issues.join("; ")} />}
      </Card>
    </div>
  );
}

export function ApproveBar({ pid, v, onDone }) {
  const [rev, setRev] = useState(""); const act = useAction();
  if (v.status !== "draft") return <p className="muted">v{v.version} is <Badge tone={tone(v.status)}>{v.status}</Badge> {v.reviewer && `by ${v.reviewer}`}</p>;
  const go = (decision) => act.run(async () => { await api("t3", `/projects/${pid}/approve`, { method: "POST", body: { version: v.version, reviewer: rev, decision } }); onDone(); });
  return <div className="row"><Badge tone="amber">v{v.version} awaiting human approval</Badge><input placeholder="Reviewer name" value={rev} onChange={(e) => setRev(e.target.value)} />
    <button disabled={rev.length < 2 || act.busy} onClick={() => go("approve")}>Approve</button><button className="danger" disabled={rev.length < 2 || act.busy} onClick={() => go("reject")}>Reject</button><Err msg={act.error} /></div>;
}

export default function Scope() {
  const projects = useApi("t3", "/projects"); const samples = useApi("t3", "/transcripts/samples");
  const [pid, setPid] = useState(null); const [name, setName] = useState(""); const [vsel, setVsel] = useState(null);
  const proj = useApi("t3", pid ? `/projects/${pid}` : null, [pid]); const act = useAction();
  const p = projects.data?.items.find((x) => x.id === pid);
  const reload = () => { projects.reload(); proj.reload(); };
  const versions = proj.data?.versions || []; const v = versions.find((x) => x.version === vsel) || versions[versions.length - 1];
  return (
    <div className="stack">
      <Card title="Projects" actions={<form className="row" onSubmit={(e) => { e.preventDefault(); act.run(async () => { const n = await api("t3", "/projects", { method: "POST", body: { name } }); setName(""); projects.reload(); setPid(n.id); }); }}>
        <input placeholder="New project name" value={name} onChange={(e) => setName(e.target.value)} /><button disabled={name.length < 2}>Create</button></form>}>
        <Err msg={projects.error || act.error} />
        <div className="row wrap">{projects.data?.items.map((x) => <button key={x.id} className={x.id === pid ? "" : "ghost"} onClick={() => { setPid(x.id); setVsel(null); }}>{x.name} · v{x.versions}</button>)}</div>
      </Card>
      {p && <Card title={`Transcripts for ${p.name}`} actions={<select defaultValue="" onChange={(e) => e.target.value && act.run(async () => { await api("t3", `/projects/${pid}/transcripts`, { method: "POST", body: { sample: e.target.value } }); projects.reload(); })}>
        <option value="">+ Add sample transcript</option>{samples.data?.items.map((s) => <option key={s.key} value={s.key}>{s.title}</option>)}</select>}>
        <table><tbody>{p.transcripts.map((t) => <tr key={t.id}><td>#{t.id}</td><td>{t.title}</td><td>{t.meeting_date}</td><td className="row">
          <button disabled={act.busy} onClick={() => act.run(async () => { const r = await api("t3", `/projects/${pid}/analyze`, { method: "POST", body: { transcript_id: t.id } }); setVsel(r.version); reload(); })}>Analyze (5 agents)</button>
          <button className="ghost" disabled={act.busy || !p.approved_version} title={p.approved_version ? "" : "Needs an approved baseline"} onClick={() => act.run(async () => { const r = await api("t3", `/projects/${pid}/followup`, { method: "POST", body: { transcript_id: t.id } }); setVsel(r.version); reload(); })}>Compare as follow-up</button></td></tr>)}</tbody></table>
        {act.busy && <p className="muted">Running agents… this calls Task 1 for every requirement and can take a minute.</p>}
      </Card>}
      {versions.length > 0 && <Card title="Versions" actions={<div className="row">{versions.map((x) => <button key={x.version} className={v && x.version === v.version ? "" : "ghost"} onClick={() => setVsel(x.version)}>v{x.version} {x.kind}</button>)}</div>}>
        <ApproveBar pid={pid} v={v} onDone={reload} /></Card>}
      {v && <VersionView v={v} />}
    </div>
  );
}
