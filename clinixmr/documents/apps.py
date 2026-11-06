from django.apps import AppConfig
from django.core.exceptions import ImproperlyConfigured


class DocumentsConfig(AppConfig):
    name = "clinixmr.documents"
    label = "documents"

    def ready(self):
        from .storage import StorageError, get_storage
        try:
            get_storage()                        # creates the private directories (0700) and refuses a root inside the code or static trees
        except StorageError as exc:
            raise ImproperlyConfigured(str(exc))
