from django.urls import path

from . import views

app_name = "processing"
urlpatterns = [
    path("<uuid:case_id>/processing/", views.status, name="status"),
    path("<uuid:case_id>/processing/retry/", views.retry_all, name="retry_all"),
    path("<uuid:case_id>/processing/analyse/", views.reanalyse, name="reanalyse"),
    path("<uuid:case_id>/processing/<uuid:document_id>/retry/", views.retry, name="retry"),
    path("<uuid:case_id>/findings/", views.finding_list, name="findings"),
    path("<uuid:case_id>/findings/<str:key>/", views.finding_detail, name="finding"),
    path("<uuid:case_id>/findings/<str:key>/decide/", views.decide, name="decide"),
]
