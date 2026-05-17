import re
import logging

from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .agent.orchestrator import ResearchAgent
from .models import Finding, Repository, ResearchSession
from .serializers import (
    FindingSerializer,
    RepositorySerializer,
    ResearchSessionDetailSerializer,
    ResearchSessionListSerializer,
    StartSessionSerializer,
)

logger = logging.getLogger(__name__)


def _get_or_create_repository(repo_url: str) -> Repository:
    """Derive a human-readable name from the URL and upsert the Repository row."""
    url = repo_url.rstrip("/")
    match = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    name = match.group(1).strip("/") if match else url
    repo, _ = Repository.objects.get_or_create(
        url=url,
        defaults={"name": name},
    )
    return repo


class SessionListCreateView(APIView):
    """
    GET  /api/v1/sessions/              — list sessions (filter with ?repo_url=)
    POST /api/v1/sessions/              — start a new research session (synchronous)
    """

    def get(self, request):
        qs = ResearchSession.objects.select_related("repository").all()
        repo_url = request.query_params.get("repo_url")
        if repo_url:
            qs = qs.filter(repository__url=repo_url.rstrip("/"))
        serializer = ResearchSessionListSerializer(qs, many=True)
        return Response({"count": qs.count(), "results": serializer.data})

    def post(self, request):
        input_serializer = StartSessionSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)

        repo_url = input_serializer.validated_data["repo_url"].rstrip("/")
        question = input_serializer.validated_data["question"]

        repository = _get_or_create_repository(repo_url)
        session = ResearchSession.objects.create(
            repository=repository,
            question=question,
            status=ResearchSession.Status.PENDING,
        )

        try:
            agent = ResearchAgent(session)
            agent.run()
        except Exception as exc:
            logger.exception("Agent failed for session %s", session.id)
            # Session status already set to failed inside agent.run()
            return Response(
                {"error": "Agent encountered an error.", "detail": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        session.refresh_from_db()
        return Response(
            ResearchSessionDetailSerializer(session).data,
            status=status.HTTP_201_CREATED,
        )


class SessionDetailView(APIView):
    """
    GET    /api/v1/sessions/{id}/  — full session detail
    DELETE /api/v1/sessions/{id}/  — delete a single session and its findings/tool-call logs
    """

    def _get_session(self, id):
        try:
            return ResearchSession.objects.select_related("repository").prefetch_related(
                "findings", "tool_calls"
            ).get(id=id)
        except ResearchSession.DoesNotExist:
            return None

    def get(self, request, id):
        session = self._get_session(id)
        if not session:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(ResearchSessionDetailSerializer(session).data)

    def delete(self, request, id):
        session = self._get_session(id)
        if not session:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)
        session.delete()
        return Response({"deleted": str(id)}, status=status.HTTP_200_OK)



class SessionBulkDeleteView(APIView):
    """
    DELETE /api/v1/sessions/?repo_url=<url>  — delete ALL sessions for a repo
    DELETE /api/v1/sessions/                  — delete ALL sessions (no filter)
    """

    def delete(self, request):
        qs = ResearchSession.objects.all()
        repo_url = request.query_params.get("repo_url")
        if repo_url:
            qs = qs.filter(repository__url=repo_url.rstrip("/"))
        count, _ = qs.delete()
        return Response({"deleted_count": count}, status=status.HTTP_200_OK)


class RepositoryListView(generics.ListAPIView):
    """GET /api/v1/repositories/"""

    queryset = Repository.objects.all()
    serializer_class = RepositorySerializer


class RepositoryDetailView(generics.RetrieveAPIView):
    """GET /api/v1/repositories/{id}/"""

    queryset = Repository.objects.all()
    serializer_class = RepositorySerializer
    lookup_field = "id"


class RepositoryFindingsView(APIView):
    """GET /api/v1/repositories/{id}/findings/ — all findings across all sessions."""

    def get(self, request, id):
        try:
            repository = Repository.objects.get(id=id)
        except Repository.DoesNotExist:
            return Response({"error": "Repository not found."}, status=status.HTTP_404_NOT_FOUND)
        findings = Finding.objects.filter(repository=repository).order_by(
            "-relevance_score", "file_path"
        )
        serializer = FindingSerializer(findings, many=True)
        return Response({"count": findings.count(), "results": serializer.data})
