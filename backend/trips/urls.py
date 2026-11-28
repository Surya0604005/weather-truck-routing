from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health),
    path("plan/", views.plan_trip),
    path("heatmap/", views.heatmap),
]
