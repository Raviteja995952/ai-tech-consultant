import { dbPath, env } from "./config.js";
import { createApp } from "./app.js";
import { FeedbackStore, openDb } from "./feedback/store.js";
import { KnowledgeClient } from "./knowledge-client/client.js";
import { ProviderLLM } from "./llm.js";

const db = openDb(dbPath());
const fb = new FeedbackStore(db);
const llm = new ProviderLLM((u) => fb.logLlm(u));
const kb = new KnowledgeClient({ baseUrl: env("TASK1_URL", "http://localhost:8001"), timeoutMs: Number(env("TASK1_TIMEOUT_MS", "45000")) });
const { app } = createApp({ db, llm, kb });
const port = Number(env("TASK2_PORT", "8002"));
if (!process.env.VERCEL) app.listen(port, () => console.log(`Inbox Agent listening on http://localhost:${port}`));

export default app;
