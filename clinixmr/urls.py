"""Project URLs. No admin site, no media route, no debug toolbar. Anything not marked @public requires a signed-in user (web.middleware)."""
from django.conf import settings
from django.urls import include, path

urlpatterns = [
    path("", include("clinixmr.web.urls")),
    path("", include("clinixmr.accounts.urls")),
    path("cases/", include("clinixmr.cases.urls")),
    path("cases/", include("clinixmr.documents.urls")),
    path("cases/", include("clinixmr.processing.urls")),
]
handler403 = "clinixmr.web.errors.forbidden"
handler404 = "clinixmr.web.errors.not_found"
handler500 = "clinixmr.web.errors.server_error"
if settings.DEBUG:
    from django.contrib.staticfiles.urls import staticfiles_urlpatterns
    urlpatterns += staticfiles_urlpatterns()
