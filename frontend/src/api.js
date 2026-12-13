const env = import.meta.env;
export const SERVICES = {
  t1: { name: "Knowledge Brain", url: env.VITE_TASK1_URL || (env.PROD ? "/api/t1" : "http://localhost:8001") },
  t2: { name: "Inbox Agent", url: env.VITE_TASK2_URL || (env.PROD ? "/api/t2" : "http://localhost:8002") },
  t3: { name: "Meeting to Scope", url: env.VITE_TASK3_URL || (env.PROD ? "/api/t3" : "http://localhost:8003") },
};
export async function api(svc, path, { method = "GET", body } = {}) {
  let res;
  try {
    res = await fetch(SERVICES[svc].url + path, { method, headers: body ? { "content-type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new Error(`${SERVICES[svc].name} is offline (${SERVICES[svc].url})`);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  return data;
}
