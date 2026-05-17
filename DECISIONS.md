# DECISIONS.md

## Architecture Overview

The system is designed as a Django API plus an iterative research agent. A request comes in as a `(repo_url, question)` pair, a `ResearchSession` is created, and the orchestrator in `research/agent/orchestrator.py` runs a tool-calling loop until the model has enough evidence to answer.

The architecture has clear layers:

- API layer (`research/views.py`, serializers, URLs): validates inputs and returns session results.
- Agent orchestration (`research/agent/orchestrator.py`): controls iteration, stopping rules, token accounting, and failure handling.
- LLM abstraction (`research/agent/llm_client.py`): provider-independent interface with pluggable backends (`gemini` and `ollama`).
- Tool execution (`research/agent/tool_registry.py` and `research/agent/tools/*`): performs code search, file reads, and DB interactions.
- Persistence (`research/models.py`): stores sessions, findings, and tool-call logs.

This shape keeps business logic out of the API layer and makes provider switching practical without touching orchestration logic. The most important design point is that the orchestrator owns behavior (when to continue, when to stop, when to force a final answer), while the model is treated as a planner that requests tools.

## Database Schema Rationale

The schema is intentionally small: `Repository`, `ResearchSession`, `Finding`, and `ToolCallLog`.

- `Repository` is the anchor entity for all historical knowledge by URL.
- `ResearchSession` represents one question-answer run with status (`pending/running/completed/failed`), token counters, and final output.
- `Finding` stores high-value conclusions (not raw logs) with file path and optional line spans.
- `ToolCallLog` captures complete tool traceability for debugging and evaluation.

I modeled `Finding` with both `session` and `repository` foreign keys. This is mildly redundant, but it avoids repeated joins when retrieving cross-session knowledge for the same repo. The trade-off is extra write complexity and duplication risk; the benefit is simpler and faster reads for the main retrieval path.

I also kept denormalized session-level counters (`total_tool_calls`, token fields) so list endpoints do not need aggregation queries each time. For this assignment scale, this is a pragmatic trade-off: cheaper reads and easier observability in exchange for slightly more bookkeeping in orchestration.

At larger scale, I would add retention strategy (archival/TTL) for `ToolCallLog`, optional partitioning by date, and semantic indexing (vector embeddings) for `Finding` so prior knowledge retrieval is semantic rather than exact-match based.

## Key Design Decisions and Trade-offs

### LLM provider decision path

We initially tried Gemini, but API limits caused HTTP 429 errors too quickly for iterative tool loops. We also considered Grok, but the available setup required a paid plan/key before practical use in this project workflow. Because of those constraints, we moved to Ollama for stable local inference and zero per-request rate-limit friction during development.

### Why `qwen2.5:7b-instruct` on Ollama

We selected `qwen2.5:7b-instruct` because it gave the best balance we needed for this assignment:

- Reliable instruction-following for structured tool-call workflows.
- Good coding and reasoning quality relative to its size.
- Fast enough local latency to keep the loop interactive.
- Manageable hardware footprint compared to larger local models.

In practice, this model was strong enough to plan searches, request tools in sensible order, and produce coherent final answers while still being cheap and always available offline.

### Github PAT Token

When running without a GitHub PAT token, calls to the GitHub API frequently returned HTTP 429 (rate-limited) during repository exploration. After configuring a PAT (`GITHUB_TOKEN`), the effective rate limit improved substantially, making tool-driven search and file retrieval much more stable for iterative agent runs.

### Execution model

Execution is synchronous (request waits for completion). This is not ideal for production latency, but it dramatically reduces infrastructure complexity for an assignment setting. The trade-off is occasional long-running requests; the gain is easier setup, fewer moving parts, and deterministic demo behavior.

### Loop safety

The orchestrator uses explicit stop controls: natural stop when no tool calls are requested, hard iteration cap, and duplicate-tool-call warnings to prevent loops. This sacrifices some open-ended exploration depth, but gives predictable runtime and avoids runaway token/tool usage.

## What I Would Do Differently With More Time

First, I would move agent execution to async workers (Celery/RQ) and expose progress streaming (SSE/WebSocket). Second, I would add better retrieval memory by indexing findings semantically and ranking them before each run. Third, I would build richer evaluation: deterministic test repositories, benchmark questions, and quality metrics (citation accuracy, answer completeness, tool efficiency). Finally, I would improve resilience around external APIs with retries, exponential backoff, and clearer provider fallback logic.

## How I Used AI Coding Tools

I used GitHub Copilot in VS Code as the primary coding assistant for scaffolding and acceleration. It worked well for repetitive structure: serializers, boilerplate models/views/tests, and first-draft function signatures. It also helped quickly draft and refactor tool schemas and guard conditions.

What did not work as well was higher-level control flow. For orchestrator behavior (loop termination, context pruning, duplicate-call protection, and final-answer forcing), I had to manually reason through edge cases and rewrite portions of AI-generated drafts. I also manually validated environment/provider behavior and adjusted configuration based on real runtime constraints (Gemini 429 behavior, Grok access limitations, and Ollama fallback).

In short, AI tools were effective for speed, but system correctness and trade-off decisions were handled manually.

## Limitations and Known Issues

- Synchronous execution can lead to slow API responses for complex questions.
- Local-model quality can vary by prompt complexity compared with top hosted models.
- Retrieval from past findings is currently basic and can be improved with semantic ranking.
- Tool logs can grow quickly without archival policies.
- Provider fallback is operationally manual via configuration rather than automatic runtime switching.
