"""Tests for agent tools and orchestrator logic (all external calls mocked)."""

import json
from unittest.mock import MagicMock, patch

from django.test import TestCase

from research.models import Finding, Repository, ResearchSession, ToolCallLog
from research.agent.context_manager import truncate_tool_result, summarize_old_messages
from research.agent.tools.db_tools import (
    get_previous_findings,
    list_past_sessions,
    save_finding,
)


# ---------------------------------------------------------------------------
# Context manager tests
# ---------------------------------------------------------------------------

class TruncateToolResultTest(TestCase):
    def test_short_text_unchanged(self):
        text = "hello world"
        self.assertEqual(truncate_tool_result(text), text)

    def test_long_text_truncated(self):
        text = "x" * 20000
        result = truncate_tool_result(text, max_chars=12000)
        self.assertLess(len(result), 20000)
        self.assertIn("truncated", result)

    def test_summarize_old_messages_preserves_recent(self):
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "question"},
        ]
        for i in range(20):
            messages.append({"role": "tool", "name": f"tool_{i}", "content": f"result_{i}"})
        result = summarize_old_messages(messages, keep_last_n=5)
        # System + user must always be present
        self.assertEqual(result[0]["role"], "system")
        self.assertEqual(result[1]["role"], "user")


# ---------------------------------------------------------------------------
# DB tools tests
# ---------------------------------------------------------------------------

class DBToolsTest(TestCase):
    def setUp(self):
        self.repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        self.session = ResearchSession.objects.create(
            repository=self.repo,
            question="How does FastAPI handle DI?",
        )

    def test_save_finding(self):
        result = save_finding(
            session=self.session,
            file_path="fastapi/dependencies/utils.py",
            note="Core DI logic lives here.",
            relevance_score=0.95,
        )
        self.assertIsNone(result["error"])
        self.assertEqual(Finding.objects.filter(session=self.session).count(), 1)

    def test_get_previous_findings_empty(self):
        result = get_previous_findings(self.repo)
        self.assertIsNone(result["error"])
        self.assertEqual(result["count"], 0)

    def test_get_previous_findings_with_data(self):
        Finding.objects.create(
            session=self.session,
            repository=self.repo,
            file_path="fastapi/routing.py",
            note="Route registration.",
        )
        result = get_previous_findings(self.repo)
        self.assertEqual(result["count"], 1)

    def test_get_previous_findings_file_path_filter(self):
        Finding.objects.create(
            session=self.session, repository=self.repo,
            file_path="fastapi/routing.py", note="routes",
        )
        Finding.objects.create(
            session=self.session, repository=self.repo,
            file_path="fastapi/dependencies/utils.py", note="DI",
        )
        result = get_previous_findings(self.repo, file_path="routing")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["result"][0]["file_path"], "fastapi/routing.py")

    def test_list_past_sessions_empty(self):
        result = list_past_sessions(self.repo)
        self.assertIsNone(result["error"])
        self.assertEqual(result["count"], 0)  # session is pending, not completed

    def test_list_past_sessions_completed(self):
        self.session.status = ResearchSession.Status.COMPLETED
        self.session.final_answer = "FastAPI uses Depends()."
        self.session.save()
        result = list_past_sessions(self.repo)
        self.assertEqual(result["count"], 1)


# ---------------------------------------------------------------------------
# Orchestrator loop tests (Grok API mocked)
# ---------------------------------------------------------------------------

class OrchestratorTest(TestCase):
    def setUp(self):
        self.repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        self.session = ResearchSession.objects.create(
            repository=self.repo,
            question="How does FastAPI handle DI?",
        )

    def _make_mock_response(self, content="Final answer here.", tool_calls=None):
        choice = MagicMock()
        choice.message.content = content
        choice.message.tool_calls = tool_calls
        choice.message.model_dump.return_value = {
            "role": "assistant",
            "content": content,
            "tool_calls": tool_calls,
        }
        resp = MagicMock()
        resp.choices = [choice]
        resp.usage.prompt_tokens = 100
        resp.usage.completion_tokens = 50
        return resp

    @patch("research.agent.orchestrator.OpenAI")
    def test_agent_completes_without_tool_calls(self, MockOpenAI):
        mock_client = MockOpenAI.return_value
        mock_client.chat.completions.create.return_value = self._make_mock_response(
            content="FastAPI uses Depends() for DI.", tool_calls=None
        )

        from research.agent.orchestrator import ResearchAgent
        agent = ResearchAgent(self.session)
        agent.run()

        self.session.refresh_from_db()
        self.assertEqual(self.session.status, ResearchSession.Status.COMPLETED)
        self.assertIn("Depends", self.session.final_answer)

    @patch("research.agent.orchestrator.OpenAI")
    def test_token_usage_accumulated(self, MockOpenAI):
        mock_client = MockOpenAI.return_value
        mock_client.chat.completions.create.return_value = self._make_mock_response(
            content="Answer.", tool_calls=None
        )

        from research.agent.orchestrator import ResearchAgent
        agent = ResearchAgent(self.session)
        agent.run()

        self.session.refresh_from_db()
        self.assertEqual(self.session.input_tokens, 100)
        self.assertEqual(self.session.output_tokens, 50)
