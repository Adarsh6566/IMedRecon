"""Private file storage: opaque random keys, no user-controlled path component, no URL.

Layout under PRIVATE_STORAGE_ROOT:  incoming/<random>  (quarantine while an upload is being read and validated)
                                    objects/<k0k1>/<k2k3>/<key>   (committed files; key = 32 lower-case hex characters)
A key is validated against a strict pattern and the resulting path is checked to lie inside `objects/` before any file operation, so a crafted key cannot leave the directory.
The root must not be inside the code tree, the static tree or any app's static directory. Files are created 0600 and directories 0700 (a no-op on Windows).
"""
import contextlib
import os
import re
import secrets
import shutil
import tempfile

from django.conf import settings

KEY_RE = re.compile(r"^[0-9a-f]{32}$")


class StorageError(Exception):
    pass


def _inside(child, parent):
    child, parent = os.path.normcase(os.path.realpath(child)), os.path.normcase(os.path.realpath(parent))
    return child == parent or child.startswith(parent + os.sep)


def forbidden_roots():
    from django.apps import apps
    code = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # the clinixmr package
    roots = [code, str(settings.STATIC_ROOT)]
    roots += [os.path.join(c.path, "static") for c in apps.get_app_configs()]
    roots += [str(p) for p in getattr(settings, "STATICFILES_DIRS", [])]
    return roots


class PrivateStorage:
    def __init__(self, root):
        root = os.path.abspath(str(root))
        for bad in forbidden_roots():
            if _inside(root, bad):
                raise StorageError("the private storage root must not be inside %s" % bad)
        self.root = root
        self.incoming = os.path.join(root, "incoming")
        self.objects = os.path.join(root, "objects")
        self.work = os.path.abspath(str(settings.WORK_ROOT)) if getattr(settings, "WORK_ROOT", None) else os.path.join(root, "work")
        for d in (self.root, self.incoming, self.objects, self.work):
            os.makedirs(d, mode=0o700, exist_ok=True)               # existing directories are left alone, so a read-only mount of the storage root works for reading

    def new_incoming(self):
        """(file object opened for binary writing, path) in quarantine. The caller commits or discards it."""
        fd, path = tempfile.mkstemp(prefix="up-", dir=self.incoming)
        return os.fdopen(fd, "wb"), path

    def discard(self, path):
        try:
            if _inside(path, self.incoming):
                os.remove(path)
        except FileNotFoundError:
            pass

    def path_for(self, key):
        if not isinstance(key, str) or not KEY_RE.match(key):
            raise StorageError("invalid storage key")
        path = os.path.join(self.objects, key[:2], key[2:4], key)
        if not _inside(path, self.objects):
            raise StorageError("storage key escapes the object directory")
        return path

    def commit(self, incoming_path):
        """Move a validated quarantine file to its final place under a fresh random key; returns the key. Never overwrites."""
        if not _inside(incoming_path, self.incoming):
            raise StorageError("only quarantined files can be committed")
        for _ in range(5):
            key = secrets.token_hex(16)
            dest = self.path_for(key)
            if os.path.exists(dest):
                continue
            os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
            os.replace(incoming_path, dest)
            try:
                os.chmod(dest, 0o600)
            except OSError:
                pass
            return key
        raise StorageError("could not allocate a storage key")

    def open(self, key):
        return open(self.path_for(key), "rb")

    @contextlib.contextmanager
    def stage(self, key, extension):
        """A private scratch copy of a stored file with a fixed, safe extension (readers choose by suffix; stored files have none). The extension comes from the detected file
        type, never from the client. The scratch directory is removed on exit, also on error."""
        if not re.fullmatch(r"\.[a-z0-9]{2,5}", extension):
            raise StorageError("invalid staging extension")
        scratch = tempfile.mkdtemp(prefix="job-", dir=self.work)
        try:
            dest = os.path.join(scratch, "input" + extension)
            with self.open(key) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            yield dest
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def exists(self, key):
        return os.path.isfile(self.path_for(key))

    def delete(self, key):
        try:
            os.remove(self.path_for(key))
        except FileNotFoundError:
            pass


def get_storage():
    return PrivateStorage(settings.PRIVATE_STORAGE_ROOT)
