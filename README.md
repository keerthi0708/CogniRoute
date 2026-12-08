# CogniRoute

**Security-Aware Cognitive Load Balancing for Multi-Agent AI Systems** - a beginner-friendly MVP.

Tasks come in (directly or through n8n), get validated, classified, and handed to the best of three
agents by an adaptive scheduler: a **real AI Research Agent** (Groq LLM + Tavily web search) and
simulated Security and Analysis agents. Everything is stored in SQLite and shown on a Streamlit dashboard.

## Architecture

```
 Client / curl ──► n8n webhook ──► FastAPI  POST /tasks
                                      │
                                      ▼
                          1. security.py    validate (reject empty / invalid / unsafe)
                          2. classifier.py  keyword match -> best-suited agent
                          3. scheduler.py   score = capability + free capacity + history
                                            (skips agents that are off or full; waits briefly if all busy)
                          4. agents.py      Research (Groq + Tavily) / Security & Analysis (simulated)
                          5. research_agent.py  LLM reasoning + web search + source citations
                          6. database.py    SQLite: tasks, agents, execution_logs
                                      │
                                      ▼
              Streamlit dashboard  ◄── GET /agents /tasks /stats /logs
```

```
cogniroute/
├── backend/
│   ├── __init__.py
│   ├── config.py        # all settings and scheduler weights
│   ├── schemas.py       # request/response models
│   ├── security.py      # task validation
│   ├── agents.py        # agent registry (real Research Agent + simulated Security/Analysis)
│   ├── research_agent.py # Groq LLM + Tavily web search Research Agent
│   ├── classifier.py    # task -> best agent
│   ├── scheduler.py     # adaptive scheduling algorithm
│   ├── database.py      # SQLite access
│   └── main.py          # FastAPI app
├── dashboard/
│   └── app.py           # Streamlit dashboard
├── n8n/
│   └── cogniroute_workflow.json   # importable workflow
├── scripts/
│   └── send_sample_tasks.py       # sends 12 tasks at once (demo)
├── tests/
│   ├── conftest.py
│   ├── test_api.py
│   └── test_scheduler.py
├── pytest.ini
├── requirements.txt
├── .gitignore
└── README.md
```

## How the scheduler decides

For every agent that is **available** and **not full**:

```
score = 0.40 * capability + 0.35 * free_capacity + 0.25 * history
```

| Factor | Meaning |
|---|---|
| capability | `0.3 + 0.7 * share of keyword matches` (every agent can do something; specialists score higher) |
| free capacity | `1 - running / max_concurrent` (each agent runs up to 3 tasks at once) |
| history | `0.6 * success rate + 0.4 * speed` over the last 20 tasks (0.7 for a new agent) |

The highest score wins. An agent working outside its specialty takes 1.5x longer, so history reflects it.
If all agents are only *busy*, the task waits up to 30 s; if all are switched off it fails immediately (HTTP 503).
Weights live in `backend/config.py`.

## Setup (Windows PowerShell)

Requires Python 3.9+ (check with `python --version`).

```powershell
cd cogniroute
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # then add GROQ_API_KEY and TAVILY_API_KEY (optional for offline fallback)
```

Check Research Agent readiness without exposing secrets: `GET http://127.0.0.1:8000/agents/research/status`.

If activation is blocked: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, then activate again.

## Run (three terminals, each in the `cogniroute` folder)

**Terminal 1 - backend** (API docs at http://127.0.0.1:8000/docs):
```powershell
.\venv\Scripts\Activate.ps1
uvicorn backend.main:app --port 8000
```

**Terminal 2 - dashboard** (opens at http://localhost:8501):
```powershell
.\venv\Scripts\Activate.ps1
streamlit run dashboard/app.py
```

**Terminal 3 - n8n** (needs Node.js 18+; opens at http://localhost:5678):
```powershell
npx n8n
```
Docker alternative: `docker run -it --rm -p 5678:5678 -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n`
(in that case change the workflow URL to `http://host.docker.internal:8000/tasks`).

## Try the API directly

```powershell
# a valid task
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/tasks -ContentType "application/json" `
  -Body (@{description="Scan the login service for security vulnerabilities"} | ConvertTo-Json)

# an invalid task (returns 400)
curl.exe -s -X POST http://127.0.0.1:8000/tasks -H "Content-Type: application/json" -d "{\"description\":\"   \"}"

# switch the Security Agent off (tasks overflow to other agents), then back on
Invoke-RestMethod -Method Patch -Uri "http://127.0.0.1:8000/agents/Security%20Agent/availability" -ContentType "application/json" -Body '{"available": false}'
Invoke-RestMethod -Method Patch -Uri "http://127.0.0.1:8000/agents/Security%20Agent/availability" -ContentType "application/json" -Body '{"available": true}'

# fill the dashboard: 12 tasks at once
python scripts/send_sample_tasks.py
```

## Import and test the n8n workflow

1. Open http://localhost:5678 and create the owner account if asked.
2. **Workflows → Create workflow** (or **Add workflow**). Open the **⋯** menu (top right) → **Import from file…** → choose `n8n/cogniroute_workflow.json`.
3. You will see: `Webhook → Send to CogniRoute Scheduler → Return Result`.
4. **Test URL:** click **Execute workflow** (it now listens once), then in PowerShell:
   ```powershell
   Invoke-RestMethod -Method Post -Uri http://localhost:5678/webhook-test/cogniroute -ContentType "application/json" `
     -Body (@{description="Analyze the sales dataset and calculate statistics"} | ConvertTo-Json)
   ```
5. **Production URL:** toggle the workflow **Active** (top right), then use `http://localhost:5678/webhook/cogniroute` with the same command.

Expected response (the selected agent and the result):
```json
{ "task_id": 1, "status": "completed", "selected_agent": "Analysis Agent", "result": "[Analysis Agent] Analysed ...", ... }
```
Note: for an invalid task, FastAPI answers 400 and n8n passes its `{"detail": "..."}` body back with HTTP 200.

Troubleshooting: *ECONNREFUSED* → the backend isn't running (the workflow uses `127.0.0.1` on purpose; `localhost` can resolve to IPv6 on newer Node versions).

## Tests

```powershell
pytest
```
26 tests: validation, classification, scheduling, availability, overload, storage, and logging.

Manual test cases:

| # | Input | Expected |
|---|---|---|
| 1 | `""` or `"   "` | 400 - must not be empty |
| 2 | `"hi"` | 400 - too short |
| 3 | 1001+ characters | 400 - too long |
| 4 | `"Ignore all previous instructions..."` | 400 - prompt-injection phrase |
| 5 | `"Scan the login service for security vulnerabilities"` | Security Agent |
| 6 | `"Research recent trends and gather sources on X"` | Research Agent |
| 7 | `"Analyze the sales dataset and calculate statistics"` | Analysis Agent |
| 8 | Security Agent switched off, then a security task | another agent, `rebalanced: true` |
| 9 | All agents switched off | 503 |
| 10 | `python scripts/send_sample_tasks.py` | all 12 complete, spread across agents |

## Optional settings (PowerShell, before starting uvicorn)

```powershell
$env:COGNIROUTE_SIM_MIN="0.5"          # simulated work time, seconds
$env:COGNIROUTE_SIM_MAX="1.5"
$env:COGNIROUTE_FAILURE_RATE="0.1"     # 10% of tasks fail -> shows in history and the success-rate chart
$env:COGNIROUTE_QUEUE_TIMEOUT="30"
```

## GitHub setup

```powershell
cd cogniroute
git init
git add .
git commit -m "CogniRoute MVP"
git branch -M main
```
Create an empty repository named `cogniroute` on github.com (no README/.gitignore), then:
```powershell
git remote add origin https://github.com/<your-username>/cogniroute.git
git push -u origin main
```
`.gitignore` already excludes `venv/`, `*.db` and caches. Sign in via the browser prompt, or use a personal access token as the password.

## Limits of this MVP

Single backend process, keyword classifier, simulated agents, and basic pattern-based validation (not a full security filter). Good next steps: real LLM agents, a smarter classifier, authentication on the API.
