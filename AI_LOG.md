# AI-assisted development log

**Tooling.** The code was written with an AI coding agent (Grok Bot / Mochi) on a Linux box, directed and reviewed by Raviteja through chat. The capstone brief was split into two passes: build and verify, then evaluate, document and push.

**Human decisions**
- Gemini instead of Claude, because only a Gemini key was available. The provider layer keeps Claude as a drop-in switch.
- SQLite per service as the zero-setup default, with Postgres + pgvector documented as the production path.
- Eval budget: avoid `gemini-2.5-pro`, pace calls, and report 429s rather than retry them away.
- Real crawl of the live Brilliant Directories help center rather than mocked data.

**Bugs found and fixed**
1. **Gemini Vision returned a JSON list instead of an object.** 5 pages failed with `'list' object has no attribute 'get'`. Fixed in `extract_json` and `describe()`, and the pages were re-indexed from cached analyses.
2. **Gemini quota (429).** Added `LLM_MAX_ATTEMPTS`, eval pacing and honest 429 reporting. 15 screenshot analyses failed with 429 during the crawl and are recorded as `failed`.
3. **Parser kept nested list text twice.** Simplified the skip rules for nested blocks.
4. **Enum drift from the models** (`required_action`, `urgency`) broke Zod validation. Added safe fallbacks.
5. **Safety gap found by evaluation:** a misclassified complaint could have been auto-sent. Added a keyword safety net and a test.
6. **`gemini-2.5-flash-lite` returned 404** for this key. Switched the comparison model to `gemini-flash-lite-latest`.
7. TypeScript typing errors (`req.params` string unions, UUID template type) and test expectations that wrongly assumed unsorted estimates.

**Verification**
- Task 1: pytest, 12 passed. Task 2: vitest, 10 passed, and `tsc` builds clean. Task 3: pytest, 5 passed. `vite build` succeeds.
- Live smoke tests: Task 1 query with citations, Task 2 email processed through Task 1, Task 3 Meeting A run through all 5 agents.
- 60 × 2 evaluation cases recorded in EVALS.md.
- Secret scan of the working tree and the full git history; `.env` is git-ignored.

**Not claimed:** Docker Compose and the start scripts were not run end to end here; no real emails are sent.
