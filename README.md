# Codebase Research Agent

An AI agent that answers technical questions about GitHub repositories by exploring the source code. Built with Django, Django REST Framework, and a pluggable LLM provider layer (Gemini or Ollama).

---

## Architecture

```
REST API (DRF)
    └── Agent Orchestrator  (research/agent/orchestrator.py)
            ├── Code Tools  (list_files, read_file, search_code, get_file_summary)
            └── DB Tools    (save_finding, get_previous_findings, list_past_sessions)
                    └── PostgreSQL  (Repository · ResearchSession · Finding · ToolCallLog)
```

The agent runs a tool-call loop (max 15 iterations) driven by the configured LLM provider. Every tool invocation is logged to `ToolCallLog`; meaningful conclusions are persisted as `Finding` records so future sessions can reuse prior knowledge.

---

## Design Review Notes

### Agent design decisions

The tool set is intentionally small and split by responsibility:

- Code tools (`list_files`, `read_file`, `search_code`, `get_file_summary`) gather evidence from the target repository.
- DB tools (`save_finding`, `get_previous_findings`, `list_past_sessions`) provide memory and reuse across runs.

The orchestrator controls when the agent stops in two ways:

- LLM-driven completion: the model can return a final answer once enough evidence is collected.
- System-enforced completion: the loop ends when `AGENT_MAX_ITERATIONS` is reached.

Infinite loops are prevented with hard guardrails:

- A strict iteration cap (`AGENT_MAX_ITERATIONS`).
- Bounded read/search sizes (`AGENT_MAX_FILE_LINES`, `AGENT_MAX_SEARCH_RESULTS`).
- Deterministic tool schemas and centralized tool dispatch, so each step is explicit and loggable.

### Database design

The schema is normalized where it matters and practical where it helps:

- `Repository` stores canonical repo identity.
- `ResearchSession` links one question to one run on a repository.
- `Finding` stores reusable insights from a session.
- `ToolCallLog` stores detailed execution traces for debugging and evaluation.

This avoids duplicating repository metadata across sessions while keeping session/finding history queryable. Denormalization was avoided early to keep writes simple and correctness clear; if scale required faster analytics, selective denormalization or materialized rollups would be introduced.

### Agent-DB interaction

Persistence is a first-class feature, not a bolt-on. The agent writes findings during research and can fetch prior findings/sessions to avoid re-discovering the same facts. This directly improves answer quality and consistency for repeated questions on the same repository.

### Context management for large codebases

The agent does not attempt to load full repositories into a single prompt. It follows a progressive retrieval flow:

1. Broad discovery via file listing and keyword search.
2. Targeted file reads with line limits.
3. Iterative narrowing guided by tool outputs.

This keeps each prompt focused and reduces context-window pressure while preserving traceability of why a file was read.

### Cost and latency awareness

Token and latency control are built into both architecture and configuration:

- Bounded tool outputs reduce token waste.
- Iteration caps bound total LLM calls.
- Findings reuse can reduce repeated investigation work.

Provider choice was also cost/latency driven in practice. Gemini was tested but hit HTTP 429 rate limits too quickly for reliable development. Grok was evaluated, but API usage required a paid setup in this environment. The final implementation uses Ollama locally to remove per-call cost and external rate-limit dependency. The selected default model, `qwen2.5:7b-instruct`, offered a good quality/speed trade-off on local hardware: strong instruction following for tool-calling workflows with materially lower latency than larger local models.

### Code quality and organization

The codebase is separated into clear Django app layers:

- API layer (serializers/views/urls) for transport concerns.
- Agent layer (orchestrator, context management, LLM client, tool registry) for reasoning flow.
- Model layer for persistence and auditability.

This separation keeps business logic out of views and makes agent behavior testable via focused unit/integration tests.

### Judgment: what was built deeply vs. left rough

Built with higher rigor:

- Tool-call orchestration, loop safety, and persistence.
- Reproducible data model and API shape.
- Deterministic limits for stable behavior.

Intentionally left rough (time-boxed):

- Advanced retrieval/indexing (e.g., embeddings/vector search).
- Async/background execution for long-running sessions.
- Rich observability dashboards beyond basic logs/admin.

The trade-off prioritized a correct, debuggable MVP that demonstrates core agent behavior end-to-end over premature optimization.

---

## Prerequisites

- Python 3.12+
- PostgreSQL (or set `USE_SQLITE=True` in `.env` for SQLite)
- An LLM provider setup:
  - Gemini API key (`GEMINI_API_KEY`) if `LLM_PROVIDER=gemini`, or
  - Local Ollama server if `LLM_PROVIDER=ollama`
- _(Optional)_ A GitHub Personal Access Token to avoid rate limits — `GITHUB_TOKEN`

---

## Setup

```bash
# 1. Clone
git clone <your-repo-url>
cd codebase_agent

# 2. Create & activate virtual environment
python3.12 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env — set LLM provider variables, DB_* credentials, etc.

# 5. Create the database (PostgreSQL)
createdb codebase_agent
# -- OR set USE_SQLITE=True in .env to skip this step

# 6. Run migrations
python manage.py migrate

# 7. Create a superuser (optional, for Django admin)
python manage.py createsuperuser

# 8. Start the dev server
python manage.py runserver
```

---

## Generate Sample Data

```bash
python seed.py
```

This runs two real agent sessions against `https://github.com/tiangolo/fastapi` and populates the database with sessions, findings, and tool call logs.

---

## API Endpoints

Base URL: `http://localhost:8000/api/v1/`

### Start a research session

```bash
curl -X POST http://localhost:8000/api/v1/sessions/ \
  -H "Content-Type: application/json" \
  -d '{
    "repo_url": "https://github.com/tiangolo/fastapi",
    "question": "How does FastAPI handle dependency injection internally?"
  }'
```

> **Note:** The agent runs synchronously. Expect 30–90 seconds for complex questions. See DECISIONS.md for the trade-off rationale.

### Get session result

```bash
curl http://localhost:8000/api/v1/sessions/<session_id>/
```

### List sessions (optionally filtered by repo)

```bash
curl "http://localhost:8000/api/v1/sessions/?repo_url=https://github.com/tiangolo/fastapi"
```

### List all repositories

```bash
curl http://localhost:8000/api/v1/repositories/
```

### Repository detail

```bash
curl http://localhost:8000/api/v1/repositories/<repo_id>/
```

### All findings for a repository (cross-session)

```bash
curl http://localhost:8000/api/v1/repositories/<repo_id>/findings/
```

---

## Run Tests

```bash
python manage.py test research
```

---

## Environment Variables

See `.env.example` for the full list. Key variables:

| Variable               | Required  | Description                                         |
| ---------------------- | --------- | --------------------------------------------------- |
| `LLM_PROVIDER`         | ✅        | `gemini` or `ollama`                                |
| `GEMINI_API_KEY`       | If Gemini | Google Gemini API key                               |
| `GEMINI_MODEL`         | No        | Gemini model name                                   |
| `OLLAMA_BASE_URL`      | If Ollama | Ollama OpenAI-compatible endpoint                   |
| `OLLAMA_MODEL`         | If Ollama | Local Ollama model (default: `qwen2.5:7b-instruct`) |
| `GITHUB_TOKEN`         | No        | GitHub PAT — avoids rate limits                     |
| `DB_NAME`              | ✅\*      | PostgreSQL database name                            |
| `USE_SQLITE`           | No        | Set `True` to use SQLite instead                    |
| `AGENT_MAX_ITERATIONS` | No        | Hard cap on tool-call rounds (default: 15)          |

---

## Django Admin

Visit `http://localhost:8000/admin/` to browse repositories, sessions, findings, and tool call logs.

---

## Agent Workflow Diagram

Below is a text-based diagram showing the workflow of the agent and the tools it uses:

```
User Request (API Call)
        |
        v
+-------------------+
|  Agent Orchestrator |
+-------------------+
        |
        v
+-------------------+       +-------------------+
|   Code Tools      |<----->|   DB Tools        |
| - list_files      |       | - save_finding    |
| - read_file       |       | - get_previous    |
| - search_code     |       |   _findings       |
| - get_file_summary|       | - list_sessions   |
+-------------------+       +-------------------+
        |
        v
+-------------------+
|   LLM Provider    |
| - Gemini          |
| - Ollama          |
+-------------------+
        |
        v
Final Answer (API Response)
```

This diagram represents the flow of a user request through the agent orchestrator, which coordinates between code tools, database tools, and the LLM provider to generate a final answer. Each component plays a specific role in the workflow, ensuring modularity and traceability.
