"""Container health check for the web process: GET /readyz/ on the local port with the Host and forwarded-protocol headers the application expects. Exit 0 healthy, 1 not."""
import os
import sys
import urllib.request

host = os.environ.get("CLINIXMR_ALLOWED_HOSTS", "localhost").split(",")[0].strip()
req = urllib.request.Request("http://127.0.0.1:8000/readyz/", headers={"Host": host, "X-Forwarded-Proto": "https"})
try:
    with urllib.request.urlopen(req, timeout=4) as resp:
        sys.exit(0 if resp.status == 200 else 1)
except Exception:
    sys.exit(1)
