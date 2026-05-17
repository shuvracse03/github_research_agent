#!/usr/bin/env python
"""
Seed script — runs two real agent sessions against fastapi to populate sample data.

Usage:
    python seed.py

Requirements:
    - .env configured with GITHUB_TOKEN
    - Database migrated: python manage.py migrate
"""

import os
import sys
import django

# Bootstrap Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "codebase_agent.settings")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
django.setup()

from research.models import Repository, ResearchSession
from research.views import _get_or_create_repository
from research.agent.orchestrator import ResearchAgent

REPO_URL = "https://github.com/tiangolo/fastapi"

QUESTIONS = [
    "How does FastAPI handle dependency injection internally?",
    "Where are path operations (routes) registered and how does the router work?",
]


def run():
    print(f"\n{'='*60}")
    print("Codebase Research Agent — Seed Script")
    print(f"{'='*60}\n")

    repo = _get_or_create_repository(REPO_URL)
    print(f"Repository: {repo.name} (id={repo.id})\n")

    for i, question in enumerate(QUESTIONS, 1):
        print(f"[{i}/{len(QUESTIONS)}] Starting session...")
        print(f"  Question: {question}")

        session = ResearchSession.objects.create(
            repository=repo,
            question=question,
        )
        print(f"  Session ID: {session.id}")

        try:
            agent = ResearchAgent(session)
            agent.run()
            session.refresh_from_db()
            print(f"  Status: {session.status}")
            print(f"  Tool calls: {session.total_tool_calls}")
            print(f"  Tokens: {session.input_tokens} in / {session.output_tokens} out")
            print(f"  Answer preview: {(session.final_answer or '')[:300]}")
        except Exception as exc:
            print(f"  ERROR: {exc}")

        print()

    print("Seeding complete.")
    print(f"  Total sessions in DB: {ResearchSession.objects.count()}")
    print(f"  Total findings in DB: ", end="")
    from research.models import Finding
    print(Finding.objects.count())


if __name__ == "__main__":
    run()
