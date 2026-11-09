from django.urls import path

from . import views

app_name = "processing"
urlpatterns = [
    path("<uuid:case_id>/findings/", views.finding_list, name="findings"),
    path("<uuid:case_id>/findings/<str:key>/", views.finding_detail, name="finding"),
]
