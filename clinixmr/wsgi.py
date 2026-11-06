import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", os.environ.get("CLINIXMR_SETTINGS", "clinixmr.settings.prod"))
application = get_wsgi_application()
