from django.urls import path

from projects import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("map/", views.map_view, name="map"),
    path("projects/", views.project_list, name="project-list"),
    path("projects/<int:pk>/", views.project_detail, name="project-detail"),
    path("projects/<int:pk>/edit/", views.project_edit, name="project-edit"),
    path("projects/<int:pk>/rematch/", views.project_rematch, name="project-rematch"),
    path("projects/<int:pk>/request/", views.request_view, name="project-request"),
    path("projects/<int:pk>/records/new/", views.record_upload, name="record-upload"),
    path("projects/<int:pk>/close/", views.project_close, name="project-close"),
    path("projects/<int:pk>/reopen/", views.project_reopen, name="project-reopen"),
    path("projects/<int:pk>/field/", views.project_field, name="project-field"),
    path(
        "projects/<int:pk>/monuments.<str:fmt>",
        views.project_export,
        name="project-export",
    ),
    path(
        "perpetuations/<int:pk>/exclude/",
        views.perpetuation_exclude,
        name="perpetuation-exclude",
    ),
    path(
        "perpetuations/<int:pk>/restore/",
        views.perpetuation_restore,
        name="perpetuation-restore",
    ),
    path("perpetuations/<int:pk>/visits/", views.visit_create, name="visit-create"),
    path("ack/<str:token>/", views.request_ack, name="request-ack"),
    path("api/projects.geojson", views.projects_geojson, name="projects-geojson"),
    path("api/projects/<int:pk>.geojson", views.project_geojson, name="project-geojson"),
]
