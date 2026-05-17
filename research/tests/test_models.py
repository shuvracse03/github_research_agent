"""Tests for database models."""

import uuid

from django.test import TestCase
from django.utils import timezone

from research.models import Finding, Repository, ResearchSession, ToolCallLog


class RepositoryModelTest(TestCase):
    def test_create_repository(self):
        repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        self.assertIsInstance(repo.id, uuid.UUID)
        self.assertEqual(str(repo), "tiangolo/fastapi")
        self.assertIsNone(repo.last_analyzed_at)

    def test_url_is_unique(self):
        Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        with self.assertRaises(Exception):
            Repository.objects.create(
                url="https://github.com/tiangolo/fastapi",
                name="tiangolo/fastapi",
            )


class ResearchSessionModelTest(TestCase):
    def setUp(self):
        self.repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )

    def test_create_session_defaults(self):
        session = ResearchSession.objects.create(
            repository=self.repo,
            question="How does FastAPI handle DI?",
        )
        self.assertEqual(session.status, ResearchSession.Status.PENDING)
        self.assertEqual(session.total_tool_calls, 0)
        self.assertIsNone(session.final_answer)

    def test_str_representation(self):
        session = ResearchSession.objects.create(
            repository=self.repo,
            question="How does FastAPI handle dependency injection internally?",
        )
        self.assertIn("tiangolo/fastapi", str(session))

    def test_fk_cascade_delete(self):
        session = ResearchSession.objects.create(
            repository=self.repo,
            question="Test question",
        )
        session_id = session.id
        self.repo.delete()
        self.assertFalse(ResearchSession.objects.filter(id=session_id).exists())


class FindingModelTest(TestCase):
    def setUp(self):
        self.repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        self.session = ResearchSession.objects.create(
            repository=self.repo,
            question="Test question",
        )

    def test_create_finding(self):
        finding = Finding.objects.create(
            session=self.session,
            repository=self.repo,
            file_path="fastapi/dependencies/utils.py",
            note="Core DI logic here.",
            relevance_score=0.95,
        )
        self.assertIsInstance(finding.id, uuid.UUID)
        self.assertEqual(finding.repository, self.repo)
        self.assertEqual(finding.session, self.session)

    def test_repository_fk_enables_cross_session_query(self):
        """The redundant repository FK should allow filtering without joining sessions."""
        Finding.objects.create(
            session=self.session,
            repository=self.repo,
            file_path="fastapi/routing.py",
            note="Route registration.",
        )
        count = Finding.objects.filter(repository=self.repo).count()
        self.assertEqual(count, 1)


class ToolCallLogModelTest(TestCase):
    def setUp(self):
        repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        self.session = ResearchSession.objects.create(
            repository=repo,
            question="Test question",
        )

    def test_create_tool_call_log(self):
        log = ToolCallLog.objects.create(
            session=self.session,
            tool_name="list_files",
            arguments={"path": ""},
            result_summary="[{name: fastapi, type: dir}]",
            duration_ms=42,
            iteration=1,
        )
        self.assertIsInstance(log.id, uuid.UUID)
        self.assertIn("list_files", str(log))
