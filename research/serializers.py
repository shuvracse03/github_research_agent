from rest_framework import serializers

from .models import Finding, Repository, ResearchSession, ToolCallLog


class RepositorySerializer(serializers.ModelSerializer):
    session_count = serializers.SerializerMethodField()

    class Meta:
        model = Repository
        fields = [
            "id",
            "url",
            "name",
            "default_branch",
            "last_analyzed_at",
            "created_at",
            "session_count",
        ]

    def get_session_count(self, obj) -> int:
        return obj.sessions.count()


class FindingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Finding
        fields = [
            "id",
            "file_path",
            "line_start",
            "line_end",
            "note",
            "relevance_score",
            "created_at",
        ]


class ToolCallLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = ToolCallLog
        fields = [
            "id",
            "iteration",
            "tool_name",
            "arguments",
            "result_summary",
            "duration_ms",
            "called_at",
        ]


class ResearchSessionListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for list views — no nested findings."""

    repository_name = serializers.CharField(source="repository.name", read_only=True)

    class Meta:
        model = ResearchSession
        fields = [
            "id",
            "repository",
            "repository_name",
            "question",
            "status",
            "total_tool_calls",
            "input_tokens",
            "output_tokens",
            "started_at",
            "completed_at",
        ]


class ResearchSessionDetailSerializer(serializers.ModelSerializer):
    """Full detail with nested findings and tool call log."""

    repository = RepositorySerializer(read_only=True)
    findings = FindingSerializer(many=True, read_only=True)
    tool_calls = ToolCallLogSerializer(many=True, read_only=True)

    class Meta:
        model = ResearchSession
        fields = [
            "id",
            "repository",
            "question",
            "status",
            "final_answer",
            "total_tool_calls",
            "input_tokens",
            "output_tokens",
            "error_message",
            "started_at",
            "completed_at",
            "findings",
            "tool_calls",
        ]


class StartSessionSerializer(serializers.Serializer):
    """Input validation for POST /api/v1/sessions/."""

    repo_url = serializers.URLField()
    question = serializers.CharField(min_length=5, max_length=2000)
