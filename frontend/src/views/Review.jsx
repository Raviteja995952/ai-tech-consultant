import React, { useState } from "react";
import { api } from "../api.js";
import { useApi, useAction, Card, Badge, Err } from "../ui.jsx";

function Escalation({ e, onDone }) {
  const [ans, setAns] = useState(""); const [who, setWho] = useState(""); const act = useAction();
  return <li><b>#{e.id}</b> {e.question} <span className="muted">({e.source}, {e.created_at})</span>
    <div className="row"><input className="grow" placeholder="Expert answer (will be indexed into Task 1)" value={ans} onChange={(x) => setAns(x.target.value)} />
      <input placeholder="Expert" value={who} onChange={(x) => setWho(x.target.value)} />
      <button disabled={ans.length < 5 || act.busy} onClick={() => act.run(async () => { await api("t1", `/escalations/${e.id}/resolve`, { method: "POST", body: { answer: ans, expert: who || "support-expert" } }); onDone(); })}>Resolve</button></div><Err msg={act.error} /></li>;
}
export default function Review() {
  const esc = useApi("t1", "/escalations?status=open"); const inbox = useApi("t2", "/emails?status=pending_review"); const proj = useApi("t3", "/projects");
  return (
    <div className="stack">
      <Card title={`Knowledge escalations (${esc.data?.items.length ?? 0} open)`}><Err msg={esc.error} /><ul className="plain">{esc.data?.items.map((e) => <Escalation key={e.id} e={e} onDone={esc.reload} />)}</ul></Card>
      <Card title={`Email drafts awaiting review (${inbox.data?.total ?? 0})`}><Err msg={inbox.error} /><ul>{inbox.data?.items.map((e) => <li key={e.id}>{e.subject} <Badge>{e.draft?.predicted_category}</Badge> <span className="muted">open in Inbox Agent to edit/approve</span></li>)}</ul></Card>
      <Card title="Scopes & proposals awaiting approval"><Err msg={proj.error} /><ul>{proj.data?.items.filter((p) => p.latest_status === "draft").map((p) => <li key={p.id}>{p.name} — v{p.versions} draft <span className="muted">approve in Meeting to Scope</span></li>)}</ul></Card>
    </div>
  );
}
