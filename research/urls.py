from django.urls import path

from .views import (
    RepositoryDetailView,
    RepositoryFindingsView,
    RepositoryListView,
    SessionBulkDeleteView,
    SessionDetailView,
    SessionListCreateView,
)

urlpatterns = [
    # GET list + POST new session
    path("sessions/", SessionListCreateView.as_view(), name="session-list-create"),
    # DELETE all sessions (optional ?repo_url= filter)
    path("sessions/bulk-delete/", SessionBulkDeleteView.as_view(), name="session-bulk-delete"),
    # GET detail + DELETE single session
    path("sessions/<uuid:id>/", SessionDetailView.as_view(), name="session-detail"),
    path("repositories/", RepositoryListView.as_view(), name="repository-list"),
    path("repositories/<uuid:id>/", RepositoryDetailView.as_view(), name="repository-detail"),
    path(
        "repositories/<uuid:id>/findings/",
        RepositoryFindingsView.as_view(),
        name="repository-findings",
    ),
]
