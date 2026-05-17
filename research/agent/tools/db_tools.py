"""
Database interaction tools: the agent reads/writes findings and session history
via these wrappers rather than raw ORM calls, so all DB access is auditable.
"""

from typing import Optional

from research.models import Finding, ResearchSession, Repository


def save_finding(
    session: ResearchSession,
    file_path: str,
    note: str,
    line_start: Optional[int] = None,
    line_end: Optional[int] = None,
    relevance_score: Optional[float] = None,
) -> dict:
    """Persist a finding for the current research session."""
    try:
        finding = Finding.objects.create(
            session=session,
            repository=session.repository,
            file_path=file_path,
            line_start=line_start,
            line_end=line_end,
            note=note,
            relevance_score=relevance_score,
        )
        return {
            "result": {
                "id": str(finding.id),
                "file_path": finding.file_path,
                "note": finding.note[:100],
            },
            "error": None,
        }
    except Exception as exc:
        return {"result": None, "error": str(exc)}


def get_previous_findings(
    repository: Repository,
    file_path: Optional[str] = None,
) -> dict:
    """
    Retrieve findings from past sessions for this repo.
    Optionally filter by file_path.
    """
    try:
        qs = Finding.objects.filter(repository=repository).select_related("session")
        if file_path:
            qs = qs.filter(file_path__icontains=file_path)
        qs = qs.order_by("-relevance_score", "-session__started_at")[:30]

        results = [
            {
                "id": str(f.id),
                "file_path": f.file_path,
                "line_start": f.line_start,
                "line_end": f.line_end,
                "note": f.note,
                "relevance_score": f.relevance_score,
                "session_question": f.session.question[:80],
                "session_status": f.session.status,
            }
            for f in qs
        ]
        return {"result": results, "error": None, "count": len(results)}
    except Exception as exc:
        return {"result": None, "error": str(exc)}


def list_past_sessions(repository: Repository) -> dict:
    """List prior research sessions for this repo with questions and answers."""
    try:
        sessions = ResearchSession.objects.filter(
            repository=repository,
            status=ResearchSession.Status.COMPLETED,
        ).order_by("-started_at")[:10]

        results = [
            {
                "id": str(s.id),
                "question": s.question,
                "status": s.status,
                "total_tool_calls": s.total_tool_calls,
                "final_answer_preview": (s.final_answer or "")[:300],
                "started_at": s.started_at.isoformat(),
                "completed_at": s.completed_at.isoformat() if s.completed_at else None,
            }
            for s in sessions
        ]
        return {"result": results, "error": None, "count": len(results)}
    except Exception as exc:
        return {"result": None, "error": str(exc)}
