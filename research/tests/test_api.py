"""Tests for REST API endpoints."""

import uuid
from unittest.mock import patch

from django.urls import reverse
from rest_framework.test import APITestCase

from research.models import Finding, Repository, ResearchSession


class SessionAPITest(APITestCase):
    def setUp(self):
        self.repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        self.session = ResearchSession.objects.create(
            repository=self.repo,
            question="How does FastAPI handle DI?",
            status=ResearchSession.Status.COMPLETED,
            final_answer="FastAPI uses Depends() for dependency injection.",
            total_tool_calls=5,
        )

    def test_list_sessions(self):
        url = "/api/v1/sessions/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

    def test_list_sessions_filter_by_repo_url(self):
        url = "/api/v1/sessions/?repo_url=https://github.com/tiangolo/fastapi"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

    def test_list_sessions_filter_returns_empty_for_unknown_repo(self):
        url = "/api/v1/sessions/?repo_url=https://github.com/unknown/repo"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)

    def test_session_detail(self):
        url = f"/api/v1/sessions/{self.session.id}/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["question"], self.session.question)
        self.assertIn("findings", response.data)
        self.assertIn("tool_calls", response.data)

    def test_session_detail_404(self):
        url = f"/api/v1/sessions/{uuid.uuid4()}/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    @patch("research.views.ResearchAgent")
    def test_start_session(self, MockAgent):
        """POST /sessions/ should create a session and run the agent."""
        mock_instance = MockAgent.return_value
        mock_instance.run.return_value = None

        url = "/api/v1/sessions/"
        payload = {
            "repo_url": "https://github.com/celery/celery",
            "question": "Where is task retry logic implemented?",
        }
        response = self.client.post(url, payload, format="json")
        self.assertEqual(response.status_code, 201)
        MockAgent.assert_called_once()
        mock_instance.run.assert_called_once()

    def test_start_session_invalid_payload(self):
        url = "/api/v1/sessions/"
        response = self.client.post(url, {"repo_url": "not-a-url"}, format="json")
        self.assertEqual(response.status_code, 400)


class RepositoryAPITest(APITestCase):
    def setUp(self):
        self.repo = Repository.objects.create(
            url="https://github.com/tiangolo/fastapi",
            name="tiangolo/fastapi",
        )
        self.session = ResearchSession.objects.create(
            repository=self.repo,
            question="Test question",
            status=ResearchSession.Status.COMPLETED,
        )
        self.finding = Finding.objects.create(
            session=self.session,
            repository=self.repo,
            file_path="fastapi/dependencies/utils.py",
            note="Core DI logic.",
            relevance_score=0.9,
        )

    def test_list_repositories(self):
        response = self.client.get("/api/v1/repositories/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["name"], "tiangolo/fastapi")

    def test_repository_detail(self):
        response = self.client.get(f"/api/v1/repositories/{self.repo.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["session_count"], 1)

    def test_repository_findings(self):
        response = self.client.get(f"/api/v1/repositories/{self.repo.id}/findings/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["file_path"], "fastapi/dependencies/utils.py")

    def test_repository_not_found(self):
        response = self.client.get(f"/api/v1/repositories/{uuid.uuid4()}/findings/")
        self.assertEqual(response.status_code, 404)
