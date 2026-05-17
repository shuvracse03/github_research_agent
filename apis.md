# API Testing Guide

Base URL: `http://localhost:8000/api/v1`

---

## 1. Start a Research Session — FastAPI DI Question

```bash
curl -X POST http://localhost:8000/api/v1/sessions/ \
  -H "Content-Type: application/json" \
  -d '{
    "repo_url": "https://github.com/tiangolo/fastapi",
    "question": "How does FastAPI handle dependency injection internally?"
  }'
```

> ⏳ This runs synchronously — expect 30–90s. Save the `"id"` from the response as `SESSION_ID_1`.

---

## 2. Start a Research Session — Celery Retry Question

```bash
curl -X POST http://localhost:8000/api/v1/sessions/ \
  -H "Content-Type: application/json" \
  -d '{
    "repo_url": "https://github.com/celery/celery",
    "question": "Where is task retry logic implemented, and what backoff strategies are supported?"
  }'
```

> ⏳ Save the `"id"` as `SESSION_ID_2`.

---

## 3. Get Session Result (Full Detail)

Replace `<SESSION_ID>` with an ID from above.

```bash
curl http://localhost:8000/api/v1/sessions/<SESSION_ID>/
```

Example with a real ID:

```bash
curl http://localhost:8000/api/v1/sessions/550e8400-e29b-41d4-a716-446655440000/
```

Response includes:

- `status` — `completed` / `failed`
- `final_answer` — the agent's answer
- `findings` — files/lines the agent cited
- `tool_calls` — full audit trail of every tool invocation

---

## 4. List All Sessions

```bash
curl http://localhost:8000/api/v1/sessions/
```

---

## 5. List Sessions for a Specific Repo

```bash
curl "http://localhost:8000/api/v1/sessions/?repo_url=https://github.com/tiangolo/fastapi"
```

```bash
curl "http://localhost:8000/api/v1/sessions/?repo_url=https://github.com/celery/celery"
```

---

## 6. List All Repositories

```bash
curl http://localhost:8000/api/v1/repositories/
```

> Save the `"id"` as `REPO_ID`.

---

## 7. Get Repository Detail

```bash
curl http://localhost:8000/api/v1/repositories/<REPO_ID>/
```

---

## 8. Get All Findings for a Repository (Cross-Session)

```bash
curl http://localhost:8000/api/v1/repositories/<REPO_ID>/findings/
```

---

## Postman Quick Setup

1. Import as a **cURL** collection: In Postman → **Import** → paste any curl command above.
2. Create a **Collection Variable** `base_url = http://localhost:8000/api/v1` and replace the base URL with `{{base_url}}`.
3. After step 1 or 2, copy the `id` from the response and set it as a variable `session_id` / `repo_id` to reuse in subsequent requests.

---

## Expected Response Shape — Completed Session

```json
{
  "id": "uuid",
  "status": "completed",
  "question": "How does FastAPI handle dependency injection internally?",
  "final_answer": "FastAPI's dependency injection is implemented in ...",
  "total_tool_calls": 8,
  "input_tokens": 12400,
  "output_tokens": 980,
  "findings": [
    {
      "file_path": "fastapi/dependencies/utils.py",
      "line_start": 42,
      "line_end": 98,
      "note": "Core dependency resolution — solve_dependencies() is the entry point.",
      "relevance_score": 0.95
    }
  ],
  "tool_calls": [
    {
      "iteration": 1,
      "tool_name": "list_past_sessions",
      "arguments": {},
      "result_summary": "No prior sessions found.",
      "duration_ms": 12
    }
  ]
}
```
