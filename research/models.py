import uuid

from django.db import models


class Repository(models.Model):
    """A GitHub repo (or local path) that has been researched at least once."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    url = models.TextField(unique=True)
    name = models.CharField(max_length=255)
    default_branch = models.CharField(max_length=100, default="main")
    last_analyzed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-last_analyzed_at"]
        verbose_name_plural = "repositories"

    def __str__(self):
        return self.name


class ResearchSession(models.Model):
    """One research session: a (repo, question) pair processed by the agent."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    repository = models.ForeignKey(
        Repository, on_delete=models.CASCADE, related_name="sessions"
    )
    question = models.TextField()
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    final_answer = models.TextField(null=True, blank=True)
    total_tool_calls = models.IntegerField(default=0)
    input_tokens = models.IntegerField(null=True, blank=True)
    output_tokens = models.IntegerField(null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.repository.name} — {self.question[:60]}"


class Finding(models.Model):
    """A meaningful fact the agent concludes about a specific file/location."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        ResearchSession, on_delete=models.CASCADE, related_name="findings"
    )
    # Redundant FK for fast cross-session lookup without joining through ResearchSession
    repository = models.ForeignKey(
        Repository, on_delete=models.CASCADE, related_name="findings", db_index=True
    )
    file_path = models.CharField(max_length=500, db_index=True)
    line_start = models.IntegerField(null=True, blank=True)
    line_end = models.IntegerField(null=True, blank=True)
    note = models.TextField()
    relevance_score = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-relevance_score", "file_path"]

    def __str__(self):
        return f"{self.file_path} ({self.session})"


class ToolCallLog(models.Model):
    """Audit trail of every tool call made during a session."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        ResearchSession, on_delete=models.CASCADE, related_name="tool_calls"
    )
    tool_name = models.CharField(max_length=100, db_index=True)
    arguments = models.JSONField(default=dict)
    result_summary = models.TextField(null=True, blank=True)
    duration_ms = models.IntegerField(null=True, blank=True)
    called_at = models.DateTimeField(auto_now_add=True)
    iteration = models.IntegerField(default=1)

    class Meta:
        ordering = ["called_at"]

    def __str__(self):
        return f"{self.tool_name} (iter {self.iteration}) — {self.session}"
