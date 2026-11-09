from django.urls import path

from . import views

app_name = "accounts"
urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("mfa/verify/", views.mfa_verify_view, name="mfa_verify"),
    path("account/mfa/", views.mfa_home, name="mfa"),
    path("account/mfa/enrol/", views.mfa_enrol, name="mfa_enrol"),
    path("account/mfa/recovery-codes/", views.mfa_regenerate, name="mfa_codes"),
    path("account/password/", views.password_view, name="password"),
    path("manage/users/", views.user_list, name="users"),
    path("manage/users/new/", views.user_create, name="user_create"),
    path("manage/users/<uuid:user_id>/", views.user_edit, name="user_edit"),
    path("manage/users/<uuid:user_id>/active/", views.user_active, name="user_active"),
]
