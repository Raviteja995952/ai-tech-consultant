# Design: AI Tech Consultant

## 1. Goal
A small agency builds directory sites on Brilliant Directories (BD). It spends staff time on three repetitive jobs: finding product answers, replying to customer email, and turning client meetings into priced scopes. We built **one shared knowledge service** and **two applications that use it**, all behind one UI.

## 2. Architecture
```mermaid
flowchart LR
  UI["React UI :5173<br/>7 views"]
  T1["Task 1 Knowledge Brain<br/>FastAPI :8001"]
  T2["Task 2 Inbox Agent<br/>Express/TS :8002"]
  T3["Task 3 Meeting to Scope<br/>FastAPI :8003"]
  BD[("support.brilliantdirectories.com<br/>sitemap + articles + screenshots")]
  DB1[("knowledge.db<br/>FTS5 + vectors")]
  DB2[("inbox.db")]
  DB3[("scope.db")]
  AI["Gemini 2.5 Flash / Flash-Lite<br/>(or Claude)"]
  UI --> T1 & T2 & T3
  T2 -- "POST /query, POST /escalations, GET /health" --> T1
  T3 -- "POST /query" --> T1
  T1 --> BD
  T1 --- DB1
  T2 --- DB2
  T3 --- DB3
  T1 & T2 & T3 --> AI
```

**Service boundary rule.** Tasks 2 and 3 never import Task 1 code or read its database. They use typed HTTP clients (`knowledge-client/client.ts`, `app/knowledge_client.py`). These clients send request IDs and use timeouts and a small number of retries. They validate response shapes and raise a clear "Task 1 unavailable" error rather than inventing an answer. When Task 1 is down, Task 2 produces a holding reply flagged for a human, and Task 3 marks the affected requirements `needs_clarification`. Both behaviours are covered by tests.

**Storage.** Each service owns one SQLite file under `data/`: `knowledge.db`, `inbox.db` and `scope.db`. SQLite is the **active** database because it needs no setup on Windows or Linux and lets all tests and evaluations run locally. `database/init.sql` and the `postgres` profile in `docker-compose.yml` (PostgreSQL 16 + pgvector, one schema per service, HNSW and GIN indexes) are the documented path to production scale. That adapter is **not wired into the code yet**.

**AI provider layer.** `app/ai.py` (Python) and `src/llm.ts` (TypeScript) share one interface: `generate_json` / `generateJson` returns parsed JSON plus tokens, latency and estimated cost. `AI_PROVIDER` selects Gemini or Claude, and so does whichever key is present. Gemini is called with `responseMimeType: application/json`, and Claude through the Messages API. Every call is logged to an `llm_calls` table, which feeds the cost and latency figures in the UI. `LLM_MAX_ATTEMPTS` limits retries on 429/5xx errors.

## 3. Task 1: Knowledge Brain
- **Sitemap and manifest.** `ingestion/sitemap.py` parses the sitemap (1,560 article URLs) and keeps only `/solutions/articles/` pages, deduplicated by article ID. Every URL is stored in `pages` with a status of new, updated, unchanged or removed. Pages missing from the sitemap are **soft-deactivated**, meaning their chunks are hidden but nothing is deleted. A safety rule blocks mass removal when the sitemap looks truncated (more than 20% of pages missing).
- **Crawler.** `ingestion/crawler.py` is an async crawler with a concurrency cap (2) and a minimum interval between requests (0.75 s). It backs off exponentially on 429/5xx. Each page is written in one transaction (chunks, article and status together), so a crash resumes exactly where it stopped. Failed pages are retried up to 3 times without stopping the run. A SHA-256 content hash means unchanged pages are not re-embedded.
- **Parser.** BeautifulSoup reads `article.article-body`. It strips navigation, footers, banners, countdown timers and share/vote widgets. It keeps heading hierarchy, paragraphs, lists, tables (as `a | b` rows) and images together with nearby text.
- **Screenshots (multimodal).** `multimodal/vision.py` skips icons, logos, SVGs, GIFs and images under 200×120 px or 6 KB, and analyses up to 4 screenshots per article. Gemini Vision returns a description plus UI labels, settings, buttons, steps and an `uncertainty` field. Results are cached by URL hash. Each analysed screenshot becomes its own `screenshot` chunk, so a question can match what is only visible in an image.
- **Chunking and retrieval.** Chunks follow headings: about 1,200 characters with a one-block overlap, prefixed with article and section names. Three search modes are available, chosen per request: **keyword** (SQLite FTS5 BM25 weighting title > section > text), **vector** (`gemini-embedding-001` 768-d, normalised, cosine similarity in numpy) and **hybrid** (Reciprocal Rank Fusion, k=60). A deterministic hashing embedder is the offline fallback. The index records its embedding model and refuses to mix models.
- **Grounded RAG.** The evidence gate abstains *without calling the model* when nothing relevant is retrieved. Evidence is wrapped in `<evidence><source id="S1">…`. The system prompt treats all evidence and question text as untrusted data, and closing tags are escaped. The model must return JSON with `status` and `citations`. The code removes citations that were not retrieved, and downgrades an "answered" response with no valid citation to `insufficient_evidence`. Unanswered questions create an **escalation**. `POST /escalations/{id}/resolve` stores a versioned expert answer and indexes it, replacing the previous version, so the next identical question is answered from it.
- **Daily updates.** An APScheduler cron job (02:00) runs an incremental sync. `POST /ingestion/run` accepts `limit` and `incremental`.
- **Current index:** 92 articles, 803 chunks (557 article text + 246 screenshot), 249 screenshots analysed. The remaining 1,468 sitemap pages are queued for the scheduled sync.

## 4. Task 2: Inbox Agent
- **Dataset.** 50 hand-written emails: 12 how-to, 10 troubleshooting, 6 project requests, 6 refund/cancellation, 6 complaints, 5 quote requests and 5 follow-ups. Each has the expected category, risk level, key facts and expected behaviour. 10 are marked holdout.
- **Pipeline.** The classifier (Zod-validated JSON: category, intent, urgency, risk level, required action, risk flags, knowledge query) feeds Task 1 `/query`, then the drafter. The drafter may use only Task 1 evidence, must never promise refunds, prices or dates, and lists any unsupported claims. Email text is delimited and tag-stripped against prompt injection. Unknown enum values fall back to the safest option (`human_review`, risk `high`) instead of failing.
- **Human loop and feedback.** Approve (unchanged or edited), reject with a reason, or regenerate. `drafts` stores the original email, predicted category, sources, generated draft, human edit, final reply, prompt version, model, outcome and reason. Recent reviewer reasons are fed back into later drafts as preferences.
- **Sending is simulated.** Approved replies go to a simulated outbox; no email is actually sent.
- **Autonomy.** Each category has a counter of consecutive **unchanged** approvals. "Unchanged" means an exact match after whitespace normalisation. Any edit or rejection resets the counter to 0 and writes an audit-log entry with a line diff. A draft becomes `eligible_auto_send` only when all of these hold: streak ≥ 20, the reply is grounded in Task 1 evidence, risk is not high, the admin kill switch is off, and no lock applies. **Hard locks:** `refund_cancellation` and `complaint` categories; `security`, `legal` and `prompt_injection` flags; and, added after the evaluations, a deterministic keyword safety net (refund, chargeback, GDPR, breach, password, unacceptable, …) that holds an email even when the model misclassifies it.

## 5. Task 3: Meeting to Scope
- **Transcripts.** Three role-played meetings. A: a contractor directory redesign (31 turns). B: a multi-vendor marketplace (20 turns). C: a follow-up to A that adds a booking calendar and SMS alerts, removes Mailchimp, changes the Premium plan, and moves the launch from 15 Mar to 10 Apr 2027.
- **Five agents, one job each.**
  1. **Transcript Analyst** splits the transcript into windows of whole turns with a 2-turn overlap, extracts requirements from each window, then merges them. Each requirement gets an ID (`REQ-001`), the speaker and timestamp, a quote, a priority and an explicit/inferred flag.
  2. **Feasibility** calls Task 1 for each requirement and classifies it as `existing_configuration`, `existing_feature_with_limitations`, `potential_custom_development` or `needs_clarification`. The code downgrades "existing" to `needs_clarification` when Task 1 returned no citations.
  3. **Scope** writes a 12-section Scope of Work.
  4. **Estimation** produces tasks with low/likely/high hours. The code enforces low ≤ likely ≤ high and calculates the totals.
  5. **Proposal** writes the narrative. Prices are calculated in code (hours × `HOURLY_RATE`), and the model is asked to report any inconsistencies.
- **Versions and approval.** Every analysis creates a **draft** version. Only drafts can be approved or rejected, and a reviewer name is required. Approving a version supersedes the previous approved one.
- **Follow-ups.** A follow-up is refused (HTTP 409) unless an **approved** baseline exists. `scope_diff/differ.py` is deterministic: it uses the analyst's per-item `change_type` and `baseline_ref` to build the lists of added, removed, modified and unchanged requirements. Added and modified items are flagged as out-of-scope change requests. It also reports the timeline change in days and the change in estimated hours. The merged requirement set produces a new draft for approval.

## 6. Limitations and trade-offs
- Only 92 of 1,560 articles are indexed so far, because of time and the Gemini quota. Answers about unindexed topics correctly abstain and escalate.
- The Gemini quota returns HTTP 429 when calls come in bursts. The evaluations ran with pacing and a 2-attempt limit, and every 429 is reported rather than hidden.
- `gemini-2.5-flash-lite` returned 404 for this key, so the cheaper comparison model is `gemini-flash-lite-latest`. Its prices are estimated from the 2.5 Flash-Lite list price.
- Vector search loads all embeddings into memory, which is fine at this scale. Postgres + pgvector is the path to scale.
- Docker Compose and the start scripts are provided but were not run end to end in the build environment (no Docker available).
- The Task 2 classifier sometimes confuses troubleshooting and how-to, and complaint and troubleshooting (see EVALS.md). The keyword safety net covers the dangerous direction of these errors.
