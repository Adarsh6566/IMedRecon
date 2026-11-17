"""Structured operational logging: one JSON object per line on stdout, a request id on every line, and nothing that could carry clinical content.

* Records carry ids and facts only (the application's own log calls already follow that rule; `audit` refuses content keys). Exceptions are logged as the class name and the stack
  *frames* (file, line, function), never the exception message or local values, because a message can quote the data that failed.
* The request id comes from the proxy's X-Request-ID when it is well-formed, else is generated; it is returned in the response so a user report can be matched to the log.
* One access line per request: method, route path (ids only, no query string), status, duration, signed-in user id. No headers, cookies or bodies.
"""
import contextvars
import json
import logging
import re
import time
import traceback
import uuid

request_id_var = contextvars.ContextVar("request_id", default="-")
RESERVED = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "request_id"}
SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestIdFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + ".%03dZ" % (record.msecs), "level": record.levelname, "logger": record.name,
               "msg": record.getMessage(), "request_id": getattr(record, "request_id", request_id_var.get())}
        for key, value in record.__dict__.items():
            if key not in RESERVED and not key.startswith("_"):
                out[key] = value if isinstance(value, (str, int, float, bool, type(None))) else str(value)
        if record.exc_info and record.exc_info[0] is not None:
            out["exc_type"] = record.exc_info[0].__name__
            exc = record.exc_info[1]
            sqlstate = getattr(exc, "sqlstate", None) or getattr(getattr(exc, "__cause__", None), "sqlstate", None)         # the database's 5-character error class (a deadlock is 40P01): a code, never a message
            if isinstance(sqlstate, str) and len(sqlstate) == 5:
                out["sqlstate"] = sqlstate
            out["frames"] = ["%s:%d:%s" % (f.filename.replace("\\", "/").split("/clinixmr/")[-1], f.lineno, f.name)
                             for f in traceback.extract_tb(record.exc_info[2])][-12:]
        return json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=str)


class RequestLogMiddleware:
    """Outermost middleware: assigns the request id, logs one access line, and returns the id in X-Request-ID."""

    log = logging.getLogger("clinixmr.access")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.META.get("HTTP_X_REQUEST_ID", "")
        rid = incoming if SAFE_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        started = time.monotonic()
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            response["X-Request-ID"] = rid
            return response
        finally:
            user = getattr(request, "user", None)
            self.log.info("request", extra={"method": request.method, "path": request.path, "status": status, "ms": int((time.monotonic() - started) * 1000),
                                            "user": str(user.pk) if user is not None and getattr(user, "is_authenticated", False) else None})
            request_id_var.reset(token)
