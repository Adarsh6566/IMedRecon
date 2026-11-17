from django.urls import path

from . import views

app_name = "cases"
urlpatterns = [
    path("", views.case_list, name="list"),
    path("new/", views.case_create, name="create"),
    path("<uuid:case_id>/", views.case_detail, name="detail"),
    path("<uuid:case_id>/edit/", views.case_edit, name="edit"),
    path("<uuid:case_id>/activity/", views.case_activity, name="activity"),
    path("<uuid:case_id>/members/", views.case_members, name="members"),
    path("<uuid:case_id>/members/<uuid:user_id>/revoke/", views.case_member_revoke, name="member_revoke"),
    path("access/", views.access_overview, name="access"),
]
