from django.urls import path

from . import views

app_name = "documents"
urlpatterns = [
    path("<uuid:case_id>/documents/", views.document_list, name="list"),
    path("<uuid:case_id>/documents/upload/", views.document_upload, name="upload"),
    path("<uuid:case_id>/documents/<uuid:document_id>/download/", views.document_download, name="download"),
]
