"""Top-level URLs. Everything my app offers lives under /api/."""

from django.urls import include, path

urlpatterns = [
    path("api/", include("trips.urls")),
]
