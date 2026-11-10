"""Liveness and readiness for the container runtime and the reverse proxy. Public, GET only, no body detail: a monitor learns "up / not up", an attacker learns nothing about versions,
hosts, queues or the database."""
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .middleware import public


@public
@require_GET
def liveness(request):
    """The process is up and can answer. Does not touch the database (a database outage must not make the runtime restart healthy web processes)."""
    return JsonResponse({"status": "ok"})


@public
@require_GET
def readiness(request):
    """Ready to serve: the database answers and every migration has been applied (a web process started before the migrate job finished must not receive traffic)."""
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except Exception:                                                  # noqa: BLE001  the reason is logged by the caller's logging, never returned
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok" if not pending else "unavailable"}, status=200 if not pending else 503)
