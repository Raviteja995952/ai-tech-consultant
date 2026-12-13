import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApi, useAction, Card, Badge, Err, tone } from "../ui.jsx";

export function Autonomy() {
  const a = useApi("t2", "/autonomy"); const act = useAction();
  if (a.error) return <Err msg={a.error} />;
  if (!a.data) return null;
  return (
    <Card title={`Autonomy (needs ${a.data.threshold} consecutive unchanged approvals)`} actions={
      <button className={a.data.kill_switch ? "danger" : "ghost"} onClick={() => act.run(async () => { await api("t2", "/autonomy/toggle", { method: "POST", body: { kill_switch: !a.data.kill_switch } }); a.reload(); })}>
        Kill switch: {a.data.kill_switch ? "ON" : "off"}</button>}>
      <table><thead><tr><th>Category</th><th>Streak</th><th>Approved</th><th>Edited</th><th>Rejected</th><th>State</th></tr></thead>
        <tbody>{a.data.categories.map((c) => <tr key={c.category}><td>{c.category}</td><td>{c.consecutive_unchanged}/{a.data.threshold}</td><td>{c.total_approved}</td><td>{c.total_edited}</td><td>{c.total_rejected}</td>
          <td>{c.locked ? <Badge tone="red">locked: human only</Badge> : c.eligible ? <Badge tone="green">eligible</Badge> : <Badge>{c.remaining} to go</Badge>}</td></tr>)}</tbody></table>
    </Card>
  );
}

export default function Inbox() {
  const [cat, setCat] = useState(""); const [sel, setSel] = useState(null); const [text, setText] = useState(""); const [reason, setReason] = useState("");
  const list = useApi("t2", `/emails${cat ? "?category=" + cat : ""}`); const act = useAction();
  const email = list.data?.items.find((e) => e.id === sel);
  useEffect(() => setText(email?.draft?.generated_draft || ""), [email?.draft?.id]);
  const call = (path, body) => act.run(async () => { await api("t2", `/emails/${sel}/${path}`, { method: "POST", body: body || {} }); list.reload(); });
  return (
    <div className="stack">
      <div className="split">
        <Card title={`Inbox (${list.data?.total ?? 0})`} actions={<select value={cat} onChange={(e) => setCat(e.target.value)}><option value="">All categories</option>
          {["how_to", "troubleshooting", "project_request", "refund_cancellation", "complaint", "quote_request", "follow_up"].map((c) => <option key={c}>{c}</option>)}</select>}>
          <Err msg={list.error} />
          <ul className="list">{list.data?.items.map((e) => <li key={e.id} className={e.id === sel ? "active" : ""} onClick={() => setSel(e.id)}>
            <div className="row between"><b>{e.subject}</b><Badge tone={tone(e.draft?.status)}>{e.draft?.status || "new"}</Badge></div>
            <div className="muted">{e.from} · {e.draft?.predicted_category || e.expected_category}{e.is_holdout ? " · holdout" : ""}</div></li>)}</ul>
        </Card>
        <Card title={email ? email.subject : "Select an email"}>
          {email && <>
            <p className="muted">{email.from}</p><p className="pre">{email.body}</p>
            <div className="row"><button disabled={act.busy} onClick={() => call(email.draft ? "regenerate" : "process")}>{act.busy ? "Working…" : email.draft ? "Regenerate" : "Process with AI"}</button></div>
            <Err msg={act.error} />
            {email.draft && <>
              <div className="row wrap"><Badge>{email.draft.classification?.category}</Badge><Badge tone={tone(email.draft.classification?.risk_level === "high" ? "rejected" : "ok")}>risk {email.draft.classification?.risk_level}</Badge>
                <Badge>{email.draft.classification?.required_action}</Badge><Badge tone={tone(email.draft.knowledge?.status)}>Task 1: {email.draft.knowledge?.status}</Badge>
                {email.draft.autonomy?.decision && <Badge tone={email.draft.autonomy.decision === "eligible_auto_send" ? "green" : "amber"}>{email.draft.autonomy.decision}</Badge>}</div>
              {email.draft.autonomy?.reasons?.length > 0 && <p className="muted">Human review because: {email.draft.autonomy.reasons.join("; ")}</p>}
              {email.draft.sources?.length > 0 && <ol className="cites">{email.draft.sources.map((s) => <li key={s.source_id}><a href={s.url} target="_blank" rel="noreferrer">{s.title}</a></li>)}</ol>}
              <textarea rows={10} value={text} onChange={(e) => setText(e.target.value)} disabled={email.draft.status !== "pending_review"} />
              {email.draft.status === "pending_review" ? <div className="row">
                <button onClick={() => call("approve", { final_reply: text })}>{text.trim() === (email.draft.generated_draft || "").trim() ? "Approve unchanged" : "Approve edited"}</button>
                <input className="grow" placeholder="Reject reason" value={reason} onChange={(e) => setReason(e.target.value)} />
                <button className="danger" disabled={reason.length < 3} onClick={() => call("reject", { reason })}>Reject</button></div>
                : <p className="muted">Decision: {email.draft.status} {email.draft.feedback_reason ? `— ${email.draft.feedback_reason}` : ""}</p>}
              <p className="muted">{email.draft.model} · prompt {email.draft.prompt_version} · {email.draft.usage?.total_latency_ms} ms · ${email.draft.usage?.total_cost_usd}</p>
            </>}
          </>}
        </Card>
      </div>
      <Autonomy />
    </div>
  );
}
