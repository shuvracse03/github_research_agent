from django.contrib import admin

from .models import Finding, Repository, ResearchSession, ToolCallLog


@admin.register(Repository)
class RepositoryAdmin(admin.ModelAdmin):
    list_display = ["name", "url", "default_branch", "last_analyzed_at", "created_at"]
    search_fields = ["name", "url"]
    list_filter = ["default_branch"]


@admin.register(ResearchSession)
class ResearchSessionAdmin(admin.ModelAdmin):
    list_display = [
        "repository",
        "status",
        "total_tool_calls",
        "input_tokens",
        "output_tokens",
        "started_at",
        "completed_at",
    ]
    list_filter = ["status", "repository"]
    search_fields = ["question", "final_answer"]
    readonly_fields = ["started_at", "completed_at"]


@admin.register(Finding)
class FindingAdmin(admin.ModelAdmin):
    list_display = ["file_path", "repository", "session", "relevance_score", "created_at"]
    list_filter = ["repository"]
    search_fields = ["file_path", "note"]


@admin.register(ToolCallLog)
class ToolCallLogAdmin(admin.ModelAdmin):
    list_display = ["tool_name", "iteration", "duration_ms", "called_at", "session"]
    list_filter = ["tool_name", "session__repository"]
    search_fields = ["tool_name"]
