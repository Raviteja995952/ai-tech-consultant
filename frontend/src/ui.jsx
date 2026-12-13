import React, { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

export function useApi(svc, path, deps = []) {
  const [state, set] = useState({ data: null, error: null, loading: true });
  const load = useCallback(() => {
    if (!path) return;
    set((s) => ({ ...s, loading: true }));
    api(svc, path).then((data) => set({ data, error: null, loading: false })).catch((e) => set({ data: null, error: e.message, loading: false }));
  }, [svc, path]);
  useEffect(load, [load, ...deps]);
  return { ...state, reload: load };
}
export function useAction() {
  const [busy, setBusy] = useState(false); const [error, setError] = useState(null);
  const run = async (fn) => { setBusy(true); setError(null); try { return await fn(); } catch (e) { setError(e.message); } finally { setBusy(false); } };
  return { busy, error, run };
}
export const Badge = ({ tone = "neutral", children }) => <span className={`badge ${tone}`}>{children}</span>;
export const Err = ({ msg }) => (msg ? <div className="error">{msg}</div> : null);
export const Card = ({ title, actions, children }) => (
  <section className="card">{(title || actions) && <header><h3>{title}</h3><div className="row">{actions}</div></header>}{children}</section>
);
export const Stat = ({ label, value }) => <div className="stat"><div className="stat-v">{value ?? "—"}</div><div className="stat-l">{label}</div></div>;
export const tone = (s) => ({ answered: "green", approved: "green", auto_approved: "green", ok: "green", resolved: "green", existing_configuration: "green",
  pending_review: "amber", draft: "amber", open: "amber", existing_feature_with_limitations: "amber", needs_clarification: "amber",
  insufficient_evidence: "red", rejected: "red", potential_custom_development: "red", unreachable: "red", failed: "red" }[s] || "neutral");
