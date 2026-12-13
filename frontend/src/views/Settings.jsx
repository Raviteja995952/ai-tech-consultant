import React from "react";
import { SERVICES } from "../api.js";
import { useApi, Card, Badge, Err } from "../ui.jsx";
import { Autonomy } from "./Inbox.jsx";

function Row({ svc }) {
  const h = useApi(svc, "/health");
  return <tr><td>{SERVICES[svc].name}</td><td>{SERVICES[svc].url}</td><td>{h.error ? <Badge tone="red">offline</Badge> : <Badge tone="green">online</Badge>}</td>
    <td>{h.data?.ai_provider}</td><td>{h.data?.model}</td><td>{h.data?.task1 ? h.data.task1.status : h.data?.embedding_model}</td></tr>;
}
export default function Settings() {
  return <div className="stack">
    <Card title="Services"><table><thead><tr><th>Service</th><th>URL</th><th>Status</th><th>AI provider</th><th>Model</th><th>Task 1 link / embeddings</th></tr></thead>
      <tbody>{["t1", "t2", "t3"].map((s) => <Row key={s} svc={s} />)}</tbody></table>
      <p className="muted">Provider and models are set in the root .env (AI_PROVIDER, GEMINI_*/ANTHROPIC_* variables). API keys are never sent to the browser.</p></Card>
    <Autonomy />
  </div>;
}
