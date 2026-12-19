from django.urls import include, path
from o2c.jobs import views
urlpatterns = [
    path("internal/jobs/tick", views.tick, name="job-tick"),
    path("healthz", views.health, name="health"),
    path("internal/jobs/dispatch", views.dispatch, name="job-dispatch"),
    path("internal/jobs/reconcile", views.reconcile, name="job-reconcile"),
    path("", include("o2c.console.urls")),
]
