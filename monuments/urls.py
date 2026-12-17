from django.urls import path

from monuments import views

urlpatterns = [
    path("monuments/", views.monument_list, name="monument-list"),
    path("monuments/<int:pk>/", views.monument_detail, name="monument-detail"),
    path("import/", views.import_view, name="import"),
    path("import/<int:pk>/", views.import_detail, name="import-detail"),
    path("layers/<int:pk>/toggle/", views.layer_toggle, name="layer-toggle"),
    path("layers/<int:pk>/delete/", views.layer_delete, name="layer-delete"),
    path("tiles/<str:layer>/<int:z>/<int:x>/<int:y>.pbf", views.tile, name="tile"),
]
