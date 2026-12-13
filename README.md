# AI Tech Consultant

One integrated application with three connected AI services for a Brilliant Directories web agency, plus a React UI.

| Service | Stack | Port | Job |
|---|---|---|---|
| Task 1 Knowledge Brain | Python, FastAPI, SQLite FTS5 + Gemini embeddings | 8001 | Crawls the Brilliant Directories help center (text + screenshots), answers grounded questions with citations, escalates what it can't answer |
| Task 2 Inbox Agent | TypeScript, Express, Zod, better-sqlite3 | 8002 | Classifies 50 customer emails, drafts replies **via Task 1's API**, human approve/edit/reject, 20-approval autonomy tracker with safety locks |
| Task 3 Meeting to Scope | Python, FastAPI, Pydantic | 8003 | 5 agents turn meeting transcripts into requirements, feasibility (**via Task 1's API**), Scope of Work, estimates, proposal, and change reports against the approved baseline |
| Frontend | React 18 + Vite, plain CSS | 5173 | Overview, Knowledge Brain, Inbox Agent, Meeting to Scope, Evaluations, Human Review, Settings |

AI: Google Gemini by default (`gemini-2.5-flash`); Anthropic Claude is wired in too and is used automatically when `ANTHROPIC_API_KEY` is set.

## Run it (one command)
Prerequisites: Git, Python 3.11+, Node.js 22+ (VS Code recommended).

**Windows (PowerShell, in VS Code: Terminal → New Terminal)**
```powershell
git clone https://github.com/Raviteja995952/ai-tech-consultant.git
cd ai-tech-consultant
copy .env.example .env      # then open .env and paste GEMINI_API_KEY=...
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```
**macOS / Linux**
```bash
git clone https://github.com/Raviteja995952/ai-tech-consultant.git && cd ai-tech-consultant
cp .env.example .env        # add GEMINI_API_KEY
./scripts/start.sh
```
Open http://localhost:5173. API docs: http://localhost:8001/docs and http://localhost:8003/docs. Docker alternative: `docker compose up --build`.

First run: the knowledge base starts empty on a fresh clone. Open **Knowledge Brain → Run ingestion** (for example limit 30) to crawl and index articles.

## Configuration
All settings live in the root `.env` (template: `.env.example`): `AI_PROVIDER` (empty = auto), `GEMINI_API_KEY` / `ANTHROPIC_API_KEY`, model tiers, `EMBEDDING_PROVIDER` (`gemini` or offline `hash`), crawler limits, ports. `.env` is git-ignored; never commit keys.

## Tests and evaluations
```bash
cd backend/task1-knowledge-brain && python -m pytest        # 12 tests
cd backend/task2-inbox-agent && npm test && npm run build    # 10 tests
cd backend/task3-meeting-to-scope && python -m pytest        # 5 tests
python -m evals.run_evals  (Task 1/3)   |   npm run evals  (Task 2)
```

## Documents
[DESIGN.md](DESIGN.md) architecture and trade-offs · [EVALS.md](EVALS.md) measured results · [AI_LOG.md](AI_LOG.md) AI-assisted development log
