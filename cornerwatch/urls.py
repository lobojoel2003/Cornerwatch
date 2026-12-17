from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from cornerwatch import views

admin.site.site_header = "Cornerwatch administration"
admin.site.site_title = "Cornerwatch"

urlpatterns = [
    path("healthz", views.healthz, name="healthz"),
    path("version.json", views.version, name="version"),
    path("sw.js", views.service_worker, name="service-worker"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("offline/", views.offline, name="offline"),
    path("files/<path:path>", views.protected_file, name="protected-file"),
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(redirect_authenticated_user=True),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("", include("monuments.urls")),
    path("", include("projects.urls")),
]
