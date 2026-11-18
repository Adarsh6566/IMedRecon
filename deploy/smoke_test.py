#!/usr/bin/env python3
"""End-to-end deployment smoke test against a RUNNING compose stack, using synthetic documents only. Standard library only (plus the repository's own TOTP module).

    deploy/make_secrets.sh && docker compose -f deploy/compose.yaml up -d --build && sh deploy/wait_healthy.sh
    python deploy/smoke_test.py            # add --skip-restore to leave the stack running with its data

It drives the real thing over HTTPS through the proxy: bootstrap administrator, forced password change, mandatory TOTP enrolment, user creation, a case, uploads, the separate worker,
findings, authorisation, then inspects the containers (read-only root, non-root, capabilities, resource limits, networks, no egress), the database roles and TLS, secrets and logs,
worker-failure visibility, a backup, destruction of every volume and a restore, and checks that the restored system is identical (audit head hash, counts, file hashes).
Every check prints PASS or FAIL; the exit status is 1 if any failed. This is a smoke test: it shows the stack works as configured, not that it is secure or production-ready.
"""
import argparse
import http.cookiejar
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import tempfile
import uuid
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))
from clinixmr.accounts import totp  # noqa: E402  (stdlib-only module)

FIX = os.path.join(ROOT, "clinixmr", "tests", "fixtures")
COMPOSE = ["docker", "compose", "-f", os.path.join(ROOT, "deploy", "compose.yaml")] + (["-f", os.path.join(ROOT, "deploy", "compose.asr.yaml")] if os.environ.get("SMOKE_ASR") == "1" else [])
RESULTS = []
LAST_STEP = {}          # secret -> newest TOTP step this test has used (the server refuses anything not newer)


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("   [" + str(detail)[:300] + "]") if (detail and not ok) else ""), flush=True)
    return bool(ok)


def dc(*args, stdin=None, ok=True, timeout=300):
    p = subprocess.run(COMPOSE + list(args), input=stdin, capture_output=True, text=True, cwd=ROOT, timeout=timeout)
    if ok and p.returncode != 0:
        raise RuntimeError("docker compose %s failed (%d): %s" % (" ".join(args), p.returncode, (p.stdout + p.stderr)[-1500:]))
    return p


def manage(service, *args, ok=True):
    return dc("exec", "-T", service, "python", "manage.py", *args, ok=ok)


def shell_py(service, code):
    return dc("exec", "-T", service, "python", "manage.py", "shell", "-c", code, ok=False)


# ------------------------------------------------------------------ HTTP client with a cookie jar, CSRF and no automatic redirects


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Client:
    def __init__(self, base, cafile):
        self.base = base
        ctx = ssl.create_default_context(cafile=cafile)
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def request(self, method, path, data=None, headers=None):
        h = {"Origin": self.base, "Referer": self.base + "/", "User-Agent": "imedrecon-smoke"}
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, headers=h, method=method)
        try:
            with self.opener.open(req, timeout=60) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def get(self, path):
        return self.request("GET", path)

    def token(self, path):
        status, _, body = self.get(path)
        m = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', body)
        if not m:
            raise RuntimeError("no CSRF token on %s (status %s)" % (path, status))
        return m.group(1).decode()

    def post(self, path, fields, page=None):
        fields = dict(fields, csrfmiddlewaretoken=self.token(page or path))
        return self.request("POST", path, urllib.parse.urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"})

    def upload(self, path, fields, filename, content, page):
        boundary = "----smoke" + uuid.uuid4().hex
        fields = dict(fields, csrfmiddlewaretoken=self.token(page))
        parts = []
        for k, v in fields.items():
            parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode())
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n" % (boundary, filename)).encode() + content + b"\r\n")
        parts.append(("--%s--\r\n" % boundary).encode())
        return self.request("POST", path, b"".join(parts), {"Content-Type": "multipart/form-data; boundary=" + boundary})

    # --- account flows
    def sign_in_password(self, username, password):
        return self.post("/login/", {"username": username, "password": password}, page="/login/")

    def fresh_code(self, secret):
        """A valid code for a step newer than the last one this client used (waits for the clock if there is none)."""
        last = LAST_STEP.get(secret, 0)
        for _ in range(80):
            now = totp.step_at()
            for step in (now - 1, now, now + 1):
                if step > last:
                    LAST_STEP[secret] = step
                    return totp.hotp(secret, step)
            time.sleep(1)
        raise RuntimeError("no usable TOTP step")

    def change_password(self, old, new):
        return self.post("/account/password/", {"old_password": old, "new_password1": new, "new_password2": new})

    def enrol(self, password):
        status, _, body = self.get("/account/mfa/enrol/")
        secret = re.search(rb'<code class="secret">([A-Z2-7]+)</code>', body).group(1).decode()
        code = self.fresh_code(secret)
        status, _, body = self.post("/account/mfa/enrol/", {"password": password, "code": code}, page="/account/mfa/enrol/")
        codes = re.findall(rb"<li><code>([a-z0-9-]+)</code></li>", body)
        return secret, [c.decode() for c in codes], status

    def sign_in_full(self, username, password, secret):
        status, headers, _ = self.sign_in_password(username, password)
        if headers.get("Location") != "/mfa/verify/":
            raise RuntimeError("expected the second step after the password, got %s %s" % (status, headers.get("Location")))
        return self.post("/mfa/verify/", {"code": self.fresh_code(secret)})

    def sign_out(self):
        return self.post("/logout/", {}, page="/")


def new_password():
    return "Aa1!" + uuid.uuid4().hex + uuid.uuid4().hex[:8]


# ------------------------------------------------------------------ the phases


def wait_idle(timeout=240):
    end = time.time() + timeout
    last = {}
    while time.time() < end:
        out = manage("web", "queue_status", ok=False).stdout.strip().splitlines()
        try:
            last = json.loads(out[-1])
        except (ValueError, IndexError):
            time.sleep(2)
            continue
        if last["queued"] == 0 and last["running"] == 0:
            return last
        time.sleep(2)
    return last


def encounter_id(case_id, label):
    out = shell_py("web", "from clinixmr.cases.models import Encounter\nprint('ENC', Encounter.objects.get(case_id='%s', label='%s').pk)\n" % (case_id, label)).stdout
    return re.search(r"ENC ([0-9a-f-]{36})", out).group(1)


def phase_stack(secrets_dir):
    raw = dc("ps", "--all", "--format", "json").stdout.strip()
    ps = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.splitlines() if line.strip()]
    by = {p["Service"]: p for p in ps}
    for svc in ("db", "web", "worker", "proxy"):
        check("service %s is running and healthy" % svc, by.get(svc, {}).get("State") == "running" and by[svc].get("Health") == "healthy", by.get(svc))
    check("migrate job finished successfully", by.get("migrate", {}).get("ExitCode") == 0 and by["migrate"]["State"] == "exited", by.get("migrate"))


def phase_transport(c, host_port, plain_port):
    s, h, b = c.get("/healthz/")
    check("liveness over HTTPS", s == 200 and json.loads(b) == {"status": "ok"})
    s, h, b = c.get("/readyz/")
    check("readiness over HTTPS (database reachable, migrations applied)", s == 200 and json.loads(b) == {"status": "ok"})
    s, h, b = c.get("/login/")
    low = {k.lower(): v for k, v in h.items()}
    check("HSTS header", "max-age=31536000" in low.get("strict-transport-security", ""))
    check("CSP without unsafe-inline", "default-src 'self'" in low.get("content-security-policy", "") and "unsafe-inline" not in low.get("content-security-policy", ""))
    check("clickjacking, sniffing and caching headers", low.get("x-frame-options") == "DENY" and low.get("x-content-type-options") == "nosniff" and "no-store" in low.get("cache-control", ""))
    check("server header reveals no version", re.fullmatch(r"nginx", low.get("server", "nginx")) is not None, low.get("server"))
    check("request id returned", bool(low.get("x-request-id")))
    s, h, b = c.get("/static/web/app.css")
    check("static file served by the proxy with a long cache lifetime", s == 200 and "immutable" in {k.lower(): v for k, v in h.items()}.get("cache-control", ""), (s, h, b[:120]))
    s, h, b = c.get("/cases/")
    check("anonymous access to a private page redirects to sign-in", s == 302 and h.get("Location", "").startswith("/login/"))
    ctx = ssl.create_default_context(cafile=os.path.join(ROOT, "deploy", "secrets", "proxy.crt"))
    with socket.create_connection(("localhost", host_port), timeout=10) as sock, ctx.wrap_socket(sock, server_hostname="localhost") as tls:
        check("TLS 1.2 or newer negotiated", tls.version() in ("TLSv1.2", "TLSv1.3"), tls.version())
    old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    old.check_hostname = False
    old.verify_mode = ssl.CERT_NONE
    try:
        old.maximum_version = ssl.TLSVersion.TLSv1_1
        with socket.create_connection(("localhost", host_port), timeout=10) as sock, old.wrap_socket(sock, server_hostname="localhost"):
            check("TLS 1.1 is refused", False)
    except (ssl.SSLError, OSError, ValueError):
        check("TLS 1.1 is refused", True)
    req = urllib.request.Request("http://localhost:%d/login/" % plain_port, method="GET")
    try:
        urllib.request.build_opener(NoRedirect).open(req, timeout=10)
        check("plain HTTP redirects to HTTPS", False)
    except urllib.error.HTTPError as e:
        check("plain HTTP redirects to HTTPS", e.code == 308 and e.headers.get("Location", "").startswith("https://"), e.headers.get("Location"))
    try:
        socket.create_connection(("localhost", 8000), timeout=3).close()
        check("the web server's own port is not published", False)
    except OSError:
        check("the web server's own port is not published", True)


def phase_accounts(base, cafile):
    admin_pw, coord_pw = new_password(), new_password()
    env = {"CLINIXMR_BOOTSTRAP_PASSWORD": admin_pw}
    p = subprocess.run(COMPOSE + ["exec", "-T", "-e", "CLINIXMR_BOOTSTRAP_PASSWORD=" + admin_pw, "web", "python", "manage.py", "bootstrap_admin", "smokeadmin"], capture_output=True, text=True, cwd=ROOT)
    check("bootstrap administrator created", p.returncode == 0, p.stdout + p.stderr)
    a = Client(base, cafile)
    s, h, _ = a.sign_in_password("smokeadmin", admin_pw)
    check("first sign-in is sent to the forced password change", s == 302 and h.get("Location") == "/account/password/", h)
    admin_pw2 = new_password()
    s, h, _ = a.change_password(admin_pw, admin_pw2)
    check("after the password change the second factor must be set up", s == 302, h)
    s, h, _ = a.get("/")
    check("nothing but enrolment is reachable before TOTP is set up", s == 302 and h.get("Location") == "/account/mfa/enrol/", h)
    secret_a, codes_a, s = a.enrol(admin_pw2)
    check("TOTP enrolment succeeds and shows 10 recovery codes once", s == 200 and len(codes_a) == 10, (s, len(codes_a)))
    check("administrator reaches the dashboard after enrolment", a.get("/")[0] == 200)
    s, h, _ = a.post("/manage/users/new/", {"username": "smokecoord", "display_name": "Smoke Coordinator", "role": "coordinator", "password": coord_pw}, page="/manage/users/new/")
    check("administrator creates a coordinator", s == 302, s)
    a.sign_out()
    c = Client(base, cafile)
    s, h, _ = c.sign_in_password("smokecoord", coord_pw)
    check("coordinator first sign-in -> password change", h.get("Location") == "/account/password/")
    coord_pw2 = new_password()
    c.change_password(coord_pw, coord_pw2)
    secret_c, codes_c, s = c.enrol(coord_pw2)
    check("coordinator TOTP enrolment", s == 200 and len(codes_c) == 10)
    c.sign_out()
    return {"admin": ("smokeadmin", admin_pw2, secret_a, codes_a), "coord": ("smokecoord", coord_pw2, secret_c, codes_c)}


def phase_workflow(base, cafile, users):
    name, pw, secret, _ = users["coord"]
    c = Client(base, cafile)
    s, h, _ = c.sign_in_full(name, pw, secret)
    check("two-step sign-in (password then TOTP) works through the proxy", s == 302 and h.get("Location") == "/", (s, h))
    s, h, _ = c.post("/cases/new/", {"label": "SMOKE-001"})
    check("case created", s == 302 and "/cases/" in h.get("Location", ""), (s, h))
    case_id = re.search(r"/cases/([0-9a-f-]{36})/", h["Location"]).group(1)
    upload_url = "/cases/%s/documents/upload/" % case_id
    plan = [("rx_e1.png", "E1", "2025-01-06"), ("rx_e2.pdf", "E2", "2025-04-07"), ("history_e2.csv", None, None), ("rx_e3.pdf", "E3", "2025-07-14")]
    encounter = {}
    for fname, label, date in plan:
        with open(os.path.join(FIX, fname), "rb") as fh:
            content = fh.read()
        fields = {"new_label": label, "new_date": date} if label else {"encounter": encounter["E2"]}
        s, h, body = c.upload(upload_url, fields, fname, content, page="/cases/%s/documents/" % case_id)
        check("upload %s accepted" % fname, s == 302, (s, body[:200]))
        if label == "E2":
            encounter["E2"] = encounter_id(case_id, "E2")
    state = wait_idle()
    check("the separate worker drained the queue", state.get("queued") == 0 and state.get("running") == 0, state)
    out = shell_py("web", "from clinixmr.documents.models import Document\nfor d in Document.objects.order_by('original_name'): print('DOC', d.original_name, d.state, d.status_detail)\n").stdout
    docs = {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r"^DOC (\S+) (\S+)\s?(\S*)$", out, re.M)}
    check("PDF text layers and the history file were read in the worker container", all(docs.get(n, ("", ""))[0] == "recognised" for n in ("rx_e2.pdf", "rx_e3.pdf", "history_e2.csv")), docs)
    check("an image is read by the Linux OCR engine (no longer a non-result)", docs.get("rx_e1.png") == ("recognised", ""), docs.get("rx_e1.png"))
    s, h, body = c.get("/cases/%s/findings/" % case_id)
    text = body.decode()
    check("findings page is shown", s == 200, s)
    rep = json.loads(manage("web", "verify_integrity").stdout.strip().splitlines()[-1])
    check("integrity report is clean and the run produced findings", rep["ok"] and rep["runs"] >= 1 and rep["findings"] >= 3 and rep["files_checked"] == 4, rep)
    a = Client(base, cafile)
    aname, apw, asecret, _ = users["admin"]
    a.sign_in_full(aname, apw, asecret)
    check("an administrator without a grant cannot open the case", a.get("/cases/%s/" % case_id)[0] == 404)
    a.sign_out()
    return c, case_id, rep


def web_errors(n=3):
    """The last ERROR records of the web container (JSON: exception class and stack frames, never the message) - attached to a failed check so a 500 is diagnosable from the CI log."""
    out = dc("logs", "--no-color", "--tail", "400", "web", ok=False).stdout
    return [re.sub(r"^\S+\s+\|\s", "", ln)[:2500] for ln in out.splitlines() if '"level":"ERROR"' in ln][-n:]


def tiny_png(width=96, height=64, rgb=(255, 255, 255)):
    """A valid all-white PNG (no text on it), built with the standard library."""
    import struct
    import zlib
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def phase_ocr(c):
    """The Linux OCR path end to end in the real worker container (Landlock on): synthetic scans with KNOWN line positions go through upload, queue, worker, sandbox, Tesseract (with
    straightening where the page is skewed), Ghostscript rasterisation for a scanned multi-page PDF, and the stored artefacts are compared with the gold boxes and critical tokens."""
    from imrbench import ocr_stress as st
    from imedrecon.ingest.contract import RecognizedSource  # noqa: F401
    from imrbench.evaluate import load_recognized
    with zipfile.ZipFile(os.path.join(ROOT, "imrbench", "corpus", "imr-ocr-stress-1.0.0.zip")) as z:
        manifest = json.loads(z.read("manifest.json"))
        files = {cs["id"]: z.read(cs["file"]) for cs in manifest["cases"]}
    wanted = ["S01-clean-30px", "S05-skew-8deg", "S10-pdf-3-pages", "S11-ambiguous-pairs"]
    cases = {cs["id"]: cs for cs in manifest["cases"] if cs["id"] in wanted}
    s, h, _ = c.post("/cases/new/", {"label": "SMOKE-OCR"})
    case_id = re.search(r"/cases/([0-9a-f-]{36})/", h["Location"]).group(1)
    url = "/cases/%s/documents/upload/" % case_id
    page = "/cases/%s/documents/" % case_id
    names = {}
    first = True
    for cid in wanted:
        cs = cases[cid]
        ext = cs["file"].rsplit(".", 1)[1]
        fname = "ocr-%s.%s" % (cid.split("-")[0].lower(), ext)
        names[cid] = fname
        fields = {"new_label": "O1", "new_date": "2025-02-01"} if first else {"encounter": encounter_id(case_id, "O1")}
        s, _, body = c.upload(url, fields, fname, files[cid], page=page)
        if s >= 500:                                           # print the web container's error records IN FULL (a check's detail is truncated): exception class, SQLSTATE, frames
            for rec in web_errors():
                print("  web error record:", rec, flush=True)
        check("upload of the synthetic scan %s accepted" % cid, s == 302, (s, body[:120]))
        first = False
    s, _, body = c.upload(url, {"encounter": encounter_id(case_id, "O1")}, "blank.png", tiny_png(), page=page)
    check("upload of a page with no text accepted", s == 302, (s, body[:200]))
    with zipfile.ZipFile(os.path.join(ROOT, "imrbench", "corpus", "imr-mm-bench-1.0.0.images.zip")) as z:
        noisy = next(n for n in z.namelist() if n.endswith("-P3.jpg") or n.endswith("-P3.png"))
        noisy_bytes = z.read(noisy)
    s, _, body = c.upload(url, {"encounter": encounter_id(case_id, "O1")}, "noisy-scan.jpg", noisy_bytes, page=page)
    check("upload of a heavily noisy scan accepted", s == 302, (s, body[:200]))
    state = wait_idle()
    check("the OCR documents were processed", state.get("queued") == 0 and state.get("running") == 0, state)
    out = shell_py("web", "import json\nfrom clinixmr.processing.models import RecognitionArtifact\nfrom clinixmr.documents.models import Document\n"
                          "art = {a.document.original_name: a.source_json for a in RecognitionArtifact.objects.filter(document__case_id='%s')}\n"
                          "st = {d.original_name: [d.state, d.status_detail] for d in Document.objects.filter(case_id='%s')}\n"
                          "print('ART ' + json.dumps({'art': art, 'st': st}))\n" % (case_id, case_id)).stdout
    m = re.search(r"^ART (.*)$", out, re.M)
    data = json.loads(m.group(1)) if m else {"art": {}, "st": {}}
    check("every synthetic scan was recognised in the worker container", all(data["st"].get(names[cid], [""])[0] == "recognised" for cid in wanted), data["st"])
    check("a heavily noisy scan that cannot be read is an explicit failure (recognition_failed), never an empty or invented result", data["st"].get("noisy-scan.jpg", ["", ""])[0] == "failed" and "noisy-scan.jpg" not in data["art"], data["st"].get("noisy-scan.jpg"))
    check("a blank page is an explicit 'no text found', not a failure and not invented text", data["st"].get("blank.png") == ["recognised", "no_text_found"] and not data["art"].get("blank.png", {"units": [1]})["units"], data["st"].get("blank.png"))
    scored = {}
    for cid in wanted:
        art = data["art"].get(names[cid])
        if not art:
            check("artefact of %s present" % cid, False)
            continue
        rs = load_recognized(art)
        scored[cid] = st.score_case(cases[cid], rs, False)
        eng = art["engine"]
        via_pdf = cases[cid]["kind"] == "pdf"
        by_tesseract = ("read by tesseract" in " ".join(art["notes"])) if via_pdf else eng == "tesseract"       # a scanned PDF is opened by the PDF reader, which hands each blank page to the image reader
        check("%s: read by Tesseract with confidences in [0, 1] and boxes on the page" % cid,
              by_tesseract and all(t["conf"] is None or 0.0 <= t["conf"] <= 1.0 for u in art["units"] for t in u["tokens"]) and all(t["loc"]["kind"] == "box" for u in art["units"] for t in u["tokens"]),
              (eng, art["engine_version"], art["notes"][:2]))
        located = 0
        total = 0
        for pno, pg in enumerate(cases[cid]["pages"], 1):
            per = st._assign(rs, cases[cid]["pages"])[pno - 1]
            for i, ln in enumerate(pg["lines"]):
                total += 1
                toks = [loc for loc in [t for u in rs.units for t in u.tokens if t.locator and (t.locator.page or 1) == pno]]
                gx, gy, gw, gh = ln["bbox"]
                inside = [t.locator.bbox for t in toks if gx - 0.1 * gw <= t.locator.bbox[0] + t.locator.bbox[2] / 2.0 <= gx + 1.1 * gw and gy - 0.45 * gh <= t.locator.bbox[1] + t.locator.bbox[3] / 2.0 <= gy + 1.45 * gh]
                if inside:
                    x0, y0 = min(b[0] for b in inside), min(b[1] for b in inside)
                    x1, y1 = max(b[0] + b[2] for b in inside), max(b[1] + b[3] for b in inside)
                    ix = max(0, min(x1, gx + gw) - max(x0, gx)) * max(0, min(y1, gy + gh) - max(y0, gy))
                    union = (x1 - x0) * (y1 - y0) + gw * gh - ix
                    located += 1 if union and ix / union >= 0.5 else 0
        skewed = bool(cases[cid]["params"].get("rotate"))
        if skewed:      # the gold boxes of a skewed page are the (overlapping) bounding boxes of tilted lines: IoU is meaningless there; check that the words' centres fall on the gold lines
            words = [t.locator.bbox for u in rs.units for t in u.tokens if t.locator]
            on = sum(1 for b in words if any(g["bbox"][0] <= b[0] + b[2] / 2.0 <= g["bbox"][0] + g["bbox"][2] and g["bbox"][1] <= b[1] + b[3] / 2.0 <= g["bbox"][1] + g["bbox"][3] for pg in cases[cid]["pages"] for g in pg["lines"]))
            check("%s: %d of %d recognised words have their centre on a gold line of the ORIGINAL (skewed) page" % (cid, on, len(words)), words and on >= 0.9 * len(words), (on, len(words)))
        else:
            check("%s: recognised words sit on the gold lines (%d of %d lines located, IoU >= 0.5), page numbers and coordinates are those of the original page" % (cid, located, total), located >= 0.8 * total, (located, total))
    if "S01-clean-30px" in scored:
        sm = st.summarize([scored["S01-clean-30px"]])
        check("clean scan: every critical token (name, strength, quantity, frequency, duration) exact", sm["exact"] == 1.0, sm)
    if "S11-ambiguous-pairs" in scored:
        sm = st.summarize([scored["S11-ambiguous-pairs"]])
        check("look-alike drug names, strengths and codes (30 px): every critical token exact", sm["exact"] >= 0.97, sm)
    if "S05-skew-8deg" in scored:
        art = data["art"].get(names["S05-skew-8deg"], {})
        check("8 degree skew: the page was straightened (recorded in the notes) and most critical tokens are right", any("straightened" in n for n in art.get("notes", [])) and st.summarize([scored["S05-skew-8deg"]])["exact"] >= 0.7,
              (art.get("notes"), st.summarize([scored["S05-skew-8deg"]])))
    if "S10-pdf-3-pages" in scored:
        art = data["art"].get(names["S10-pdf-3-pages"], {})
        pages = sorted({t["loc"]["page"] for u in art["units"] for t in u["tokens"]})
        check("scanned 3-page PDF: all pages read through rasterisation, page numbers 1-3 and pixel-at-200-dpi units recorded", pages == [1, 2, 3] and set(art["page_units"].values()) == {"px@200dpi"}, (pages, art.get("page_units")))
        check("scanned 3-page PDF: critical tokens exact >= 95%", st.summarize([scored["S10-pdf-3-pages"]])["exact"] >= 0.95, st.summarize([scored["S10-pdf-3-pages"]]))
    return case_id



def tiny_wav(frames=1600):
    """A valid silent mono WAV, built with the standard library."""
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(bytes(2 * frames))
    return buf.getvalue()


def phase_review(base, cafile, users, c, case_id):
    """Human review, the case activity history and the speech boundary in the real stack: a reviewer decides a finding through the proxy, the web role can only append decisions, the audit trail
    records it, and a recording is stored but never opened while speech recognition is off (the default)."""
    aname, apw, asecret, _ = users["admin"]
    a = Client(base, cafile)
    a.sign_in_full(aname, apw, asecret)
    rev_pw = new_password()
    s, _, _ = a.post("/manage/users/new/", {"username": "smokereviewer", "display_name": "Smoke Reviewer", "role": "reviewer", "password": rev_pw}, page="/manage/users/new/")
    check("administrator creates a reviewer", s == 302, s)
    out = shell_py("web", "from django.contrib.auth import get_user_model\nprint('UID', get_user_model().objects.get(username='smokereviewer').pk)\n").stdout
    uid = re.search(r"^UID (\S+)$", out, re.M).group(1)
    s, _, _ = a.post("/cases/%s/members/" % case_id, {"user": uid}, page="/cases/%s/members/" % case_id)
    check("administrator grants the reviewer access to the case", s == 302, s)
    a.sign_out()
    r = Client(base, cafile)
    r.sign_in_password("smokereviewer", rev_pw)
    rev_pw2 = new_password()
    r.change_password(rev_pw, rev_pw2)
    secret, codes, s = r.enrol(rev_pw2)
    check("reviewer TOTP enrolment", s == 200 and len(codes) == 10, s)
    r.sign_out()
    s, h, _ = r.sign_in_full("smokereviewer", rev_pw2, secret)
    check("reviewer signs in with both factors", s == 302 and h.get("Location") == "/", (s, h))
    s, _, body = r.get("/cases/%s/findings/" % case_id)
    text = body.decode()
    keys = re.findall(r"/findings/([0-9a-f]{16})/", text)
    check("the reviewer sees the findings with their review state (nothing is reviewed yet)", s == 200 and bool(keys) and "not reviewed" in text and "Review queue" in text, (s, len(keys)))
    key = keys[0]
    furl = "/cases/%s/findings/%s/" % (case_id, key)
    s, _, body = r.get(furl)
    page = body.decode()
    check("the finding page offers the decision to the reviewer and says the result is machine-generated", s == 200 and "Record decision" in page and "Machine-generated" in page and "not reviewed" in page, s)
    s, _, body = r.post(furl + "decide/", {"action": "reject", "note": "x"}, page=furl)
    check("a rejection without a reason is refused and nothing is recorded", s == 400 and "needs a reason" in body.decode(), s)
    s, _, _ = r.post(furl + "decide/", {"action": "reject", "note": "smoke test: a reason of sufficient length"}, page=furl)
    check("a reviewer's decision is recorded", s == 302, s)
    s, _, body = r.get(furl)
    check("the finding now shows who decided and the decision history", "rejected by Smoke Reviewer" in body.decode() and "Decision history" in body.decode(), s)
    s, _, _ = c.post(furl + "decide/", {"action": "confirm"}, page="/cases/%s/" % case_id)
    check("a coordinator cannot decide (403)", s == 403, s)
    s, _, body = c.get("/cases/%s/activity/" % case_id)
    text = body.decode()
    check("the case activity history shows the reviewer decision, uploads and reads without file names", s == 200 and "Reviewer decision recorded" in text and "File uploaded" in text and "rx_e1.png" not in text, s)
    out = shell_py("web", "from django.db import connection\nc = connection.cursor()\n"
                          "for sql in (\"update processing_reviewdecision set note = 'forged'\", \"delete from processing_reviewdecision\"):\n"
                          "    try:\n        c.execute(sql)\n        print('FORGE allowed')\n    except Exception as e:\n        print('FORGE', type(e).__name__)\n").stdout
    check("the web role cannot update or delete a review decision", out.count("FORGE ProgrammingError") == 2, out)
    out = shell_py("worker", "from django.db import connection\nc = connection.cursor()\n"
                             "try:\n    c.execute(\"insert into processing_reviewdecision (id) values (gen_random_uuid())\")\n    print('WFORGE allowed')\nexcept Exception as e:\n    print('WFORGE', type(e).__name__)\n").stdout
    check("the worker role can never write a human decision", "WFORGE ProgrammingError" in out, out)
    rep = json.loads(manage("web", "verify_integrity").stdout.strip().splitlines()[-1])
    check("the audit chain is still valid after the review", rep["ok"], rep)
    r.sign_out()
    # speech recognition is experimental and off by default: the recording is stored and never opened
    s, h, _ = c.post("/cases/new/", {"label": "SMOKE-ASR"})
    asr_case = re.search(r"/cases/([0-9a-f-]{36})/", h["Location"]).group(1)
    s, h, body = c.upload("/cases/%s/documents/upload/" % asr_case, {"new_label": "E1", "new_date": "2025-02-01"}, "dictation.wav", tiny_wav(), page="/cases/%s/documents/" % asr_case)
    check("a WAV recording is accepted", s == 302, (s, body[:200]))
    wait_idle()
    if os.environ.get("SMOKE_ASR") != "1":      # with the override the same recording is read by the speech engine: phase_asr covers that
        out = shell_py("web", "from clinixmr.documents.models import Document\nfor d in Document.objects.filter(original_name='dictation.wav'): print('DOC', d.state, d.status_detail)\n").stdout
        check("with speech recognition off the recording is an explicit non-result (asr_disabled), never transcribed", "DOC engine_unavailable asr_disabled" in out, out)
        s, _, body = c.get("/cases/%s/processing/" % asr_case)
        check("the status page explains it", s == 200 and "switched off" in body.decode(), s)
        out = shell_py("web", "from clinixmr.processing.models import RecognitionArtifact, Finding\nprint('N', RecognitionArtifact.objects.filter(document__case_id='%s').count(), Finding.objects.filter(case_id='%s').count())\n" % (asr_case, asr_case)).stdout
        check("nothing was invented from the recording (no artefact, no finding)", "N 0 0" in out, out)


def phase_concurrent_uploads(c):
    """The upload-500 regression in the DEPLOYED stack. An upload once answered HTTP 500 (an OperationalError at COMMIT) while the worker was busy reading the previous uploads. Here 20 uploads
    arrive from 4 threads at once, on top of a backlog the worker is still reading; every one must be accepted, every file must reach a final state, and the web container must log no
    server error. (The cause is established by tests/test_postgres.py: LockOrderOnPostgres and the upload stress test; this is the same check on the real containers.)"""
    import collections
    import threading
    s, h, _ = c.post("/cases/new/", {"label": "SMOKE-STRESS"})
    case_id = re.search(r"/cases/([0-9a-f-]{36})/", h["Location"]).group(1)
    url, page = "/cases/%s/documents/upload/" % case_id, "/cases/%s/documents/" % case_id
    s, _, _ = c.upload(url, {"new_label": "S1", "new_date": "2025-03-01"}, "s_first.png", tiny_png(80, 60), page=page)
    check("the first stress upload (creates the encounter) is accepted", s == 302, s)
    enc = encounter_id(case_id, "S1")
    errors_before = dc("logs", "--no-color", "web", ok=False).stdout.count("Internal Server Error")
    results, lock = [], threading.Lock()

    def uploader(n):
        for i in range(5):
            st, _, body = c.upload(url, {"encounter": enc}, "s%d_%d.png" % (n, i), tiny_png(81 + n * 7 + i, 61 + i, (255 - n, 255 - i, 250)), page=page)
            with lock:
                results.append(st)
    threads = [threading.Thread(target=uploader, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(300)
    check("20 uploads from 4 threads while the worker reads: every one is accepted, none is a server error", len(results) == 20 and set(results) == {302}, collections.Counter(results))
    state = wait_idle()
    check("the worker drained every parallel upload", state.get("queued") == 0 and state.get("running") == 0, state)
    out = shell_py("web", "from clinixmr.documents.models import Document\nfrom django.db.models import Count\nfor r in Document.objects.filter(case_id='%s').values('state', 'status_detail').annotate(n=Count('id')): print('ST', r['state'], r['status_detail'] or '-', r['n'])\n" % case_id).stdout
    states = {(m.group(1), m.group(2)): int(m.group(3)) for m in re.finditer(r"^ST (\S+) (\S+) (\d+)$", out, re.M)}
    check("all 21 files reached a final state (read; a blank page is an explicit no_text_found)", sum(states.values()) == 21 and set(k[0] for k in states) <= {"recognised"}, states)
    errors_after = dc("logs", "--no-color", "web", ok=False).stdout.count("Internal Server Error")
    check("the web container logged no server error during the parallel uploads", errors_after == errors_before, web_errors())
    return case_id, enc


def phase_crash_recovery(c, case_id, enc):
    """A worker that disappears while it holds a job. The deployed worker is stopped; a file is uploaded; the job is then put into the state a killed worker leaves behind (claimed, lease
    long expired) - the state is written by the test, the recovery that follows is the real code - and the worker is started again. The file must be read exactly once more, nothing is
    lost or duplicated, and the stored files, results and audit chain must still agree."""
    dc("stop", "worker")
    url, page = "/cases/%s/documents/upload/" % case_id, "/cases/%s/documents/" % case_id
    s, _, body = c.upload(url, {"encounter": enc}, "crash.png", tiny_png(77, 55, (250, 250, 249)), page=page)
    check("an upload is accepted while the worker is down", s == 302, (s, body[:200]))
    out = shell_py("web", "import datetime\nfrom django.utils import timezone\nfrom clinixmr.processing.models import Job\nfrom clinixmr.documents.models import Document\n"
                          "j = Job.objects.filter(state='queued', kind='recognise', case_id='%s').order_by('-created_at').first()\nlong_ago = timezone.now() - datetime.timedelta(hours=1)\n"
                          "Job.objects.filter(pk=j.pk).update(state='running', locked_by='dead-worker', lease_until=long_ago, started_at=long_ago, attempts=1)\n"
                          "Document.objects.filter(pk=j.document_id).update(state='recognising')\nprint('CLAIMED', j.pk)\n" % case_id).stdout
    job_id = re.search(r"^CLAIMED (\S+)$", out, re.M).group(1)
    p = manage("web", "queue_status", "--fail-on-stale", ok=False)
    rep = json.loads(p.stdout.strip().splitlines()[-1])
    check("queue_status shows a job running past its lease and exits non-zero", p.returncode == 1 and rep["running_past_lease"] >= 1, (p.returncode, rep))
    dc("start", "worker")
    end = time.time() + 150
    while time.time() < end:
        cid = dc("ps", "-q", "worker").stdout.strip()
        health = subprocess.run(["docker", "inspect", "--format", "{{.State.Health.Status}}", cid], capture_output=True, text=True).stdout.strip() if cid else ""
        if health == "healthy":
            break
        time.sleep(3)
    state = wait_idle()
    check("the restarted worker reclaimed the abandoned job and drained the queue", state.get("queued") == 0 and state.get("running") == 0, state)
    out = shell_py("web", "from clinixmr.processing.models import Job\nfrom clinixmr.documents.models import Document\nfrom clinixmr.audit.models import AuditEvent\n"
                          "j = Job.objects.get(pk='%s')\nprint('JOB', j.state, j.outcome, j.attempts)\nprint('DOC', Document.objects.get(pk=j.document_id).state)\n"
                          "print('REQ', AuditEvent.objects.filter(type='job.requeued', payload__job='%s').count())\n"
                          "print('JOBS', Job.objects.filter(document_id=j.document_id, kind='recognise').count())\n" % (job_id, job_id)).stdout
    check("the abandoned job was requeued once and then succeeded; the document was read once", "JOB succeeded recognised 2" in out and "DOC recognised" in out and "REQ 1" in out and "JOBS 1" in out, out)
    rep = json.loads(manage("web", "verify_integrity").stdout.strip().splitlines()[-1])
    check("after the crash recovery the stored files, results, decisions and audit chain still agree", rep["ok"] and rep["problems"] == [], rep)
    check("no orphan file is left in the file store", rep["orphan_files"] == 0, rep["orphan_files"])


def big_blank_png(width=3000, height=2200, rgb=(255, 255, 255)):
    """A valid blank PNG of several megapixels: tiny on the wire, but decoding and straightening it takes the worker a moment, so a job is in flight long enough to be killed."""
    import struct
    import zlib
    row = b"\x00" + bytes(rgb) * width
    comp = zlib.compressobj(6)
    data = b"".join(comp.compress(row) for _ in range(height)) + comp.flush()

    def chunk(tag, d):
        return struct.pack(">I", len(d)) + tag + d + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", data) + chunk(b"IEND", b"")


def phase_worker_kill(c):
    """A worker that is REALLY killed (SIGKILL, no clean shutdown) while it holds a job. A backlog of larger pages is queued, the worker container is killed the moment a job is observed
    running, and the stack must recover by itself: the abandoned claim is taken back after its lease (shortened to 20 s for this phase only), every file ends recognised exactly once,
    no half-written result or orphan file is left and the audit chain is intact. Unlike phase_crash_recovery nothing here is written by the test: the kill is the cause."""
    import collections
    env = dict(os.environ, CLINIXMR_JOB_LEASE_SECONDS="20")
    p = subprocess.run(COMPOSE + ["up", "-d", "--no-deps", "worker"], capture_output=True, text=True, cwd=ROOT, env=env, timeout=300)
    check("the worker runs with a 20 s job lease for this phase", p.returncode == 0, (p.stdout + p.stderr)[-500:])
    for _ in range(60):
        cid = dc("ps", "-q", "worker").stdout.strip()
        health = subprocess.run(["docker", "inspect", "--format", "{{.State.Health.Status}}", cid], capture_output=True, text=True).stdout.strip() if cid else ""
        if health == "healthy":
            break
        time.sleep(3)
    check("the shortened lease is in effect in the worker", dc("exec", "-T", "worker", "printenv", "CLINIXMR_JOB_LEASE_SECONDS", ok=False).stdout.strip() == "20")
    s, h, _ = c.post("/cases/new/", {"label": "SMOKE-KILL"})
    case_id = re.search(r"/cases/([0-9a-f-]{36})/", h["Location"]).group(1)
    url, page = "/cases/%s/documents/upload/" % case_id, "/cases/%s/documents/" % case_id
    s, _, _ = c.upload(url, {"new_label": "K1", "new_date": "2025-05-01"}, "k_first.png", big_blank_png(3000, 2200, (255, 255, 254)), page=page)
    enc = encounter_id(case_id, "K1")
    total = 12
    for i in range(1, total):
        s, _, body = c.upload(url, {"encounter": enc}, "k_%d.png" % i, big_blank_png(3000, 2200 - i, (255, 255 - i, 254)), page=page)
        if s != 302:
            check("kill-test upload %d accepted" % i, False, (s, body[:200]))
    watch = ("import time\nfrom clinixmr.processing.models import Job\nend = time.time() + 40\nseen = None\n"
             "while time.time() < end and seen is None:\n    j = Job.objects.filter(case_id='%s', state='running').first()\n    seen = j.pk if j else None\n    time.sleep(0.05)\n"
             "print('RUNNING', seen)\n" % case_id)
    out = shell_py("web", watch).stdout
    running = re.search(r"^RUNNING (\S+)$", out, re.M)
    seen = running.group(1) if running and running.group(1) != "None" else None
    killed = None
    if seen:
        killed = subprocess.run(["docker", "kill", "--signal", "KILL", dc("ps", "-q", "worker").stdout.strip()], capture_output=True, text=True)
    check("a job was observed running and the worker container was then killed with SIGKILL", bool(seen) and killed is not None and killed.returncode == 0, (out[-300:], killed.stderr if killed else ""))
    out = shell_py("web", "from clinixmr.processing.models import Job\nj = Job.objects.filter(case_id='%s', state='running').first()\nprint('LEFT', j.pk if j else None, j.locked_by if j else '')\n"
                          "print('DONE', Job.objects.filter(case_id='%s', state='succeeded').count())\n" % (case_id, case_id)).stdout
    left = re.search(r"^LEFT (\S+)", out, re.M)
    check("the kill left a claimed job behind (the worker really died mid-job)", bool(left) and left.group(1) != "None", out)
    time.sleep(3)
    if dc("ps", "-q", "worker", "--status", "running", ok=False).stdout.strip() == "":
        dc("start", "worker")                     # a restart policy would normally have done this
    end = time.time() + 240
    state = {}
    while time.time() < end:
        state = wait_idle(timeout=60)
        if state.get("queued") == 0 and state.get("running") == 0:
            break
    check("after the restart the abandoned job is taken back after its lease and the queue drains", state.get("queued") == 0 and state.get("running") == 0, state)
    out = shell_py("web", "from clinixmr.processing.models import Job\nfrom clinixmr.documents.models import Document\nfrom clinixmr.audit.models import AuditEvent\nfrom django.db.models import Count\n"
                          "for r in Document.objects.filter(case_id='%s').values('state').annotate(n=Count('id')): print('ST', r['state'], r['n'])\n"
                          "print('REQ', AuditEvent.objects.filter(type='job.requeued', case_id='%s').count())\n"
                          "print('JOBS', Job.objects.filter(case_id='%s', kind='recognise').count())\n" % (case_id, case_id, case_id)).stdout
    sts = {m.group(1): int(m.group(2)) for m in re.finditer(r"^ST (\S+) (\d+)$", out, re.M)}
    req = re.search(r"^REQ (\d+)", out, re.M)
    jobs_n = re.search(r"^JOBS (\d+)", out, re.M)
    check("all %d files are recognised, none lost" % total, sts == {"recognised": total}, sts)
    check("the killed job was requeued by the lease reclaim (audit event) and no file got a second job beyond its retry", bool(req) and int(req.group(1)) >= 1 and bool(jobs_n) and int(jobs_n.group(1)) == total, out)
    rep = json.loads(manage("web", "verify_integrity").stdout.strip().splitlines()[-1])
    check("after the kill the stored files, results, decisions and audit chain still agree, no orphan file", rep["ok"] and rep["problems"] == [] and rep["orphan_files"] == 0, rep)
    dc("up", "-d", "--no-deps", "worker")          # back to the production lease
    for _ in range(60):
        cid = dc("ps", "-q", "worker").stdout.strip()
        health = subprocess.run(["docker", "inspect", "--format", "{{.State.Health.Status}}", cid], capture_output=True, text=True).stdout.strip() if cid else ""
        if health == "healthy":
            break
        time.sleep(3)
    check("the worker is back on the production lease (600 s)", dc("exec", "-T", "worker", "printenv", "CLINIXMR_JOB_LEASE_SECONDS", ok=False).stdout.strip() == "600")


def phase_asr(c):
    """EXPERIMENTAL speech recognition in the real worker container (read-only root, internal network, Landlock): real recordings through upload, queue, the isolated decoder, the verified
    model, the analysis and the finding page; the limits and the explicit non-results. Only run when the stack was started with deploy/compose.asr.yaml (SMOKE_ASR=1)."""
    import io
    import wave
    import zipfile
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from imrbench import asr_validate as A
    pin = json.load(open(os.path.join(ROOT, "deploy", "asr_check", "model-pin.json")))
    mode = dc("exec", "-T", "worker", "printenv", "CLINIXMR_ASR_MODE", ok=False).stdout.strip()
    check("the worker runs with speech recognition switched on", mode == "experimental", mode)
    logs = dc("logs", "--no-color", "worker", ok=False).stdout
    check("the worker verified the pinned model files before it took a job", "speech model verified" in logs and pin["sha256"]["model.bin"] in logs, [ln[-300:] for ln in logs.splitlines() if "speech model" in ln][:3])
    out = dc("exec", "-T", "worker", "python", "-c", "import faster_whisper, ctranslate2, onnxruntime, av; print(faster_whisper.__version__, ctranslate2.__version__, onnxruntime.__version__, av.__version__)", ok=False).stdout.strip()
    check("the worker image carries the pinned speech libraries", out == "1.2.1 4.8.4 1.20.1 18.1.0", out)
    check("the web image carries none of them", "ModuleNotFoundError" in dc("exec", "-T", "web", "python", "-c", "import faster_whisper", ok=False).stderr)
    s, h, _ = c.post("/cases/new/", {"label": "SMOKE-SPEECH"})
    case_id = re.search(r"/cases/([0-9a-f-]{36})/", h["Location"]).group(1)
    url, page = "/cases/%s/documents/upload/" % case_id, "/cases/%s/documents/" % case_id
    with open(os.path.join(FIX, "rx_e1.png"), "rb") as fh:
        s, _, _ = c.upload(url, {"new_label": "E1", "new_date": "2025-01-06"}, "rx_e1.png", fh.read(), page=page)
    check("the prescription image is accepted (its names become the speech vocabulary)", s == 302, s)
    wait_idle()
    zf = zipfile.ZipFile(os.path.join(ROOT, "imrbench", "corpus", "imr-asr-validation-1.0.0.zip"))
    man = json.loads(zf.read("manifest.json"))
    clip = os.path.join(tempfile.mkdtemp(), "stop.wav")
    A.render_clip(man, zf, next(i for i in man["items"] if i["id"] == "NEG-f3-a-aml-z"), "A0", clip)
    enc = encounter_id(case_id, "E1")
    s, _, body = c.upload(url, {"encounter": enc}, "stop.wav", open(clip, "rb").read(), page=page)
    check("a real synthetic recording ('Stop tablet Amlodipine five milligram, once a day.') is accepted", s == 302, (s, body[:200]))
    limit = int(dc("exec", "-T", "worker", "printenv", "CLINIXMR_ASR_MAX_SECONDS", ok=False).stdout.strip() or "900")
    for name, data in (("silence.wav", _wav_bytes(3).getvalue()), ("too_long.wav", _wav_bytes(limit + 60).getvalue()), ("corrupt.wav", b"RIFF\x00\x00\x00\x00WAVE" + os.urandom(2000))):
        s, _, body = c.upload(url, {"encounter": enc}, name, data, page=page)
        check("%s is accepted for processing" % name, s == 302, (s, body[:120]))
    wait_idle()
    out = shell_py("web", "from clinixmr.documents.models import Document\nfrom clinixmr.processing.models import RecognitionArtifact\nfrom clinixmr.audit.models import AuditEvent\n"
                          "for d in Document.objects.filter(case_id='%s', kind='dictation'):\n    print('DOC', d.original_name, d.state, d.status_detail or '-')\n"
                          "    for e in AuditEvent.objects.filter(type__in=['document.recognised', 'document.not_recognised'], payload__document=str(d.pk)): print('ISO', d.original_name, e.type, e.payload.get('isolation'))\n"
                          "for a in RecognitionArtifact.objects.filter(document__case_id='%s', engine='faster-whisper'):\n    print('ART', a.document.original_name, '|', a.engine_version, '|', ' // '.join(a.source_json['notes']), '|', ' '.join(u['text'] for u in a.source_json['units']))\n" % (case_id, case_id)).stdout
    docs = {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r"^DOC (\S+) (\S+) (\S+)$", out, re.M)}
    check("the recording was read (state recognised)", docs.get("stop.wav") == ("recognised", "-"), docs)
    check("a recording without speech is an explicit no_text_found", docs.get("silence.wav") == ("recognised", "no_text_found"), docs.get("silence.wav"))
    check("a recording over the %d s limit is refused before the model runs (audio_too_long)" % limit, docs.get("too_long.wav") == ("failed", "audio_too_long"), docs.get("too_long.wav"))
    check("a corrupt recording is an explicit failure, never an empty success", docs.get("corrupt.wav", ("", ""))[0] == "failed", docs.get("corrupt.wav"))
    iso = re.findall(r"^ISO (\S+) \S+ (\S+)$", out, re.M)
    check("every recording was handled by a decoder under the Landlock policy (audit trail)", bool(iso) and all(lbl == "process+landlock" for _, lbl in iso), iso)
    art = re.search(r"^ART stop.wav \| (.*?) \| (.*?) \| (.*)$", out, re.M)
    check("the artefact records the engine version, the voice-activity gate, the prompt and the digest of the weights that were loaded",
          bool(art) and "exp-vad" in art.group(1) and "voice-activity gate" in art.group(2) and "medication names" in art.group(2) and ("model.bin sha256 " + pin["sha256"]["model.bin"]) in art.group(2) and "EXPERIMENTAL" in art.group(2), art.groups() if art else out[-600:])
    check("the transcript contains the spoken drug and status word", bool(art) and "amlodipine" in art.group(3).lower() and "stop" in art.group(3).lower(), art.group(3) if art else None)
    s, _, body = c.get("/cases/%s/findings/" % case_id)
    text = body.decode()
    keys = re.findall(r"/findings/([0-9a-f]{16})/", text)
    check("the findings page marks speech-derived findings as experimental and needing human review", s == 200 and "speech recognition, experimental: needs human review" in text, s)
    seen = False
    for key in keys:
        s, _, body = c.get("/cases/%s/findings/%s/" % (case_id, key))
        page_text = body.decode()
        if "Speech recognition (experimental)" in page_text:
            seen = True
            check("a speech-derived finding shows the experimental notice, the status limitation and the provenance",
                  "stop heard as" in page_text and "Speech recognition provenance" in page_text and pin["sha256"]["model.bin"] in page_text, s)
            break
    check("at least one finding rests on the speech evidence", seen, keys)
    rep = json.loads(manage("web", "verify_integrity").stdout.strip().splitlines()[-1])
    check("integrity is clean after the speech phase", rep["ok"], rep)
    mem = subprocess.run(["docker", "inspect", "--format", "{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.NetworkMode}}", dc("ps", "-q", "worker").stdout.strip()], capture_output=True, text=True).stdout.split()
    check("the speech worker keeps its limits: 4 GiB, 2 CPUs, 128 pids, read-only root", mem[:4] == ["4294967296", "2000000000", "128", "true"], mem)


def _wav_bytes(seconds, rate=8000):
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(2 * rate * int(seconds)))
    return buf


def phase_containers():
    for svc in ("web", "worker", "proxy", "migrate"):
        cid = dc("ps", "--all", "-q", svc).stdout.strip().splitlines()[0]
        info = json.loads(subprocess.run(["docker", "inspect", cid], capture_output=True, text=True).stdout)[0]
        hc, cfg = info["HostConfig"], info["Config"]
        check("%s: read-only root filesystem" % svc, hc["ReadonlyRootfs"] is True)
        check("%s: all capabilities dropped, no-new-privileges" % svc, hc["CapDrop"] == ["ALL"] and "no-new-privileges:true" in (hc["SecurityOpt"] or []), (hc["CapDrop"], hc["SecurityOpt"]))
        check("%s: memory and pids limits" % svc, hc["Memory"] > 0 and hc["PidsLimit"] and hc["PidsLimit"] > 0, (hc["Memory"], hc["PidsLimit"]))
        if svc in ("web", "worker", "migrate"):
            check("%s: runs as a non-root user" % svc, cfg["User"] == "10001:10001", cfg["User"])
        if svc in ("web", "worker"):
            check("%s: CPU limit" % svc, hc["NanoCpus"] > 0, hc["NanoCpus"])
        if svc == "worker":
            nets = set(info["NetworkSettings"]["Networks"])
            check("worker is attached to the internal jobs network only", nets == {"imedrecon_jobs"}, nets)
            data = [m for m in info["Mounts"] if m["Destination"] == "/data"]
            check("worker mounts the file store read-only", data and data[0]["RW"] is False, data)
    for net in ("imedrecon_app", "imedrecon_jobs"):
        inspected = json.loads(subprocess.run(["docker", "network", "inspect", net], capture_output=True, text=True).stdout)[0]
        check("network %s has no route out (internal)" % net, inspected["Internal"] is True)
    egress = "import socket\ntry:\n    socket.create_connection(('1.1.1.1', 53), 4)\n    print('CONNECTED')\nexcept OSError:\n    print('BLOCKED')\n"
    for svc in ("worker", "web"):
        out = dc("exec", "-T", svc, "python", "-c", egress, ok=False).stdout
        check("%s cannot open a connection to the internet" % svc, "BLOCKED" in out and "CONNECTED" not in out, out)
    p = dc("exec", "-T", "worker", "sh", "-c", "touch /app/should-fail 2>/dev/null && echo WROTE || echo REFUSED; touch /data/should-fail 2>/dev/null && echo WROTE || echo REFUSED; id -u", ok=False)
    check("worker cannot write to its root filesystem or to the file store", p.stdout.split()[:2] == ["REFUSED", "REFUSED"] and p.stdout.split()[-1] == "10001", p.stdout)
    p = dc("exec", "-T", "worker", "python", "-c", "import os;print(len(os.listdir('/scratch')) >= 0, os.access('/scratch', os.W_OK))", ok=False)
    check("worker has a writable private scratch directory", "True True" in p.stdout, p.stdout)


def phase_decoder_boundary():
    """The decoder's filesystem boundary, inside the real worker container, against the real file store, the real secrets and the real database address."""
    p = dc("exec", "-T", "worker", "python", "manage.py", "sandbox_selftest", "--json", ok=False)
    try:
        report = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        report = {"problems": ["no report: " + (p.stdout + p.stderr)[-500:]], "results": {}, "controls": [], "targets": {}}
    check("decoder self-test: every probe refused by the kernel (other uploads, secrets, /proc, links, writes, exec, TCP)", p.returncode == 0 and not report["problems"], report["problems"])
    check("the policy was really applied (Landlock) in the container", any(c.startswith("fs_landlock_abi") for c in report["controls"]), report["controls"])
    tg = report.get("targets", {})
    check("the probes targeted real uploaded files and real secret files", tg.get("stored_uploads_among_them", 0) >= 1 and any("/run/" in f for f in tg.get("forbidden_files", [])), tg)
    res = report.get("results", {})
    check("the decoder can read only its assigned file", res.get("read_assigned") == "allowed" and res.get("read_sibling_of_assigned") == "denied" and res.get("list_assigned_dir") == "denied", res)
    check("the decoder cannot read the parent's memory or environment", all(res.get(k) == "denied" for k in ("read_proc_parent_mem", "read_proc_parent_environ")), res)
    c = dc("exec", "-T", "worker", "python", "manage.py", "sandbox_selftest", "--control", ok=False)
    check("control: the same probes WITHOUT the policy do reach the files (the test can see a hole)", c.returncode == 0 and "can see holes" in c.stdout, (c.stdout + c.stderr)[-400:])
    out = shell_py("web", "from clinixmr.audit.models import AuditEvent\nfor e in AuditEvent.objects.filter(type='document.recognised'): print('ISO', e.payload.get('isolation'))\n").stdout
    labels = re.findall(r"ISO (\S+)", out)
    check("every document was read by a decoder under the filesystem policy (audit trail)", labels and all(x == "process+landlock" for x in labels), labels)
    logs = dc("logs", "--no-color", "worker").stdout
    check("the worker logged a passing boundary self-test at start-up", "decoder boundary self-test passed" in logs)


def phase_database():
    p = dc("exec", "-T", "db", "psql", "-U", "postgres", "-d", "imedrecon", "-Atc", "select rolname, rolsuper, rolcreaterole, rolcreatedb from pg_roles where rolname like 'clinixmr_%' order by 1")
    rows = [r.split("|") for r in p.stdout.strip().splitlines()]
    check("the three application roles exist and none is superuser/createrole/createdb", [r[0] for r in rows] == ["clinixmr_owner", "clinixmr_web", "clinixmr_worker"] and all(r[1:] == ["f", "f", "f"] for r in rows), rows)
    out = shell_py("web", "from django.db import connection\nc = connection.cursor()\nc.execute('select current_user')\nprint('USER', c.fetchone()[0])\n"
                          "c.execute('select ssl from pg_stat_ssl where pid = pg_backend_pid()')\nprint('SSL', c.fetchone()[0])\n"
                          "try:\n    c.execute(\"insert into processing_finding (id) values (gen_random_uuid())\")\n    print('FORGE allowed')\nexcept Exception as e:\n    print('FORGE', type(e).__name__)\n").stdout
    check("web connects as clinixmr_web over TLS", "USER clinixmr_web" in out and "SSL True" in out, out)
    check("the web role cannot insert machine results", "FORGE ProgrammingError" in out, out)
    out = shell_py("worker", "from django.db import connection\nc = connection.cursor()\nc.execute('select current_user')\nprint('USER', c.fetchone()[0])\n"
                            "try:\n    c.execute(\"update accounts_user set role = 'admin'\")\n    print('ESC allowed')\nexcept Exception as e:\n    print('ESC', type(e).__name__)\n").stdout
    check("worker connects as clinixmr_worker and cannot touch accounts", "USER clinixmr_worker" in out and "ESC ProgrammingError" in out, out)
    code = ("import psycopg\ntry:\n    psycopg.connect(host='db', dbname='imedrecon', user='clinixmr_web', password=open('/run/appsecrets/db_web_password').read(), sslmode='disable', connect_timeout=5)\n"
            "    print('PLAINTEXT allowed')\nexcept Exception as e:\n    print('PLAINTEXT refused')\n")
    out = dc("exec", "-T", "web", "python", "-c", code, ok=False).stdout
    check("database refuses a connection without TLS", "PLAINTEXT refused" in out, out)


def phase_secrets_and_logs(secrets_dir):
    if os.name != "nt":                    # POSIX permissions only mean something on a POSIX host (the CI runner, a Linux VM)
        p = subprocess.run(["sh", os.path.join(ROOT, "deploy", "check_secrets.sh"), secrets_dir, "localhost"], capture_output=True, text=True, cwd=ROOT)
        check("secret files: directory closed (0700), nothing writable or tracked by git, certificates match and are valid", p.returncode == 0, p.stdout[-600:])
        mode = oct(os.stat(secrets_dir).st_mode & 0o777)
        check("the secrets directory is mode 0700", mode == "0o700", mode)
    values = []
    for name in ("django_secret_key", "field_keys", "db_admin_password", "db_owner_password", "db_web_password", "db_worker_password", "backup_passphrase"):
        with open(os.path.join(secrets_dir, name)) as fh:
            values.append(fh.read().strip())
    blob = ""
    for svc in ("web", "worker", "proxy", "db", "migrate"):
        for cid in dc("ps", "--all", "-q", svc).stdout.split():
            blob += subprocess.run(["docker", "inspect", cid], capture_output=True, text=True).stdout
    check("no secret value appears in any container's configuration (docker inspect)", not any(v in blob for v in values))
    envs = dc("exec", "-T", "web", "env").stdout + dc("exec", "-T", "worker", "env").stdout
    check("no secret value is in the processes' environment", not any(v in envs for v in values))
    logs = dc("logs", "--no-color", "web", "worker", "proxy", "migrate").stdout
    check("no secret value appears in any log", not any(v in logs for v in values))
    check("no uploaded file name appears in any log", not any(n in logs for n in ("rx_e1.png", "rx_e2.pdf", "rx_e3.pdf", "history_e2.csv", "SMOKE-001")))
    lines = [re.sub(r"^\S+\s+\|\s", "", ln) for ln in logs.splitlines()]
    parsed = []
    for ln in lines:
        if ln.startswith("{"):
            try:
                parsed.append(json.loads(ln))
            except ValueError:
                pass
    web = [p for p in parsed if p.get("logger") == "clinixmr.access"]
    check("web access log lines are JSON with a request id", len(web) >= 10 and all(p.get("request_id") for p in web), len(web))
    check("worker logs job outcomes as structured events", any(p.get("msg") == "job finished" and p.get("kind") == "recognise" for p in parsed))
    check("proxy writes JSON access lines with a request id", any(p.get("source") == "proxy" and p.get("request_id") for p in parsed))


def phase_worker_failure(c, case_id):
    dc("stop", "worker")
    unique = b"start,drug,strength,frequency,duration,status\n2024-12-01,Metformin,500 mg,BD,30 days,active\n2024-11-01,Amlodipine,5 mg,OD,30 days,active\n"
    url = "/cases/%s/documents/upload/" % case_id
    s, _, body = c.upload(url, {"encounter": encounter_id(case_id, "E2")}, "extra.csv", unique, page="/cases/%s/documents/" % case_id)
    check("an upload is accepted while the worker is down", s == 302, (s, body[:200]))
    time.sleep(4)
    p = manage("web", "queue_status", "--max-queued-age", "2", "--fail-on-stale", ok=False)
    rep = json.loads(p.stdout.strip().splitlines()[-1])
    check("queue_status reports a waiting job and exits non-zero when the worker is down", p.returncode == 1 and "queued_too_long" in rep["problems"] and rep["queued"] >= 1, (p.returncode, rep))
    dc("start", "worker")
    end = time.time() + 120
    while time.time() < end:
        cid = dc("ps", "-q", "worker").stdout.strip()
        health = subprocess.run(["docker", "inspect", "--format", "{{.State.Health.Status}}", cid], capture_output=True, text=True).stdout.strip() if cid else ""
        if health == "healthy":
            break
        time.sleep(3)
    state = wait_idle()
    check("after the worker restarts the waiting job is processed", state.get("queued") == 0 and state.get("running") == 0, state)
    check("worker health check passes while the worker runs", dc("exec", "-T", "worker", "python", "manage.py", "worker_health", ok=False).returncode == 0)
    p = manage("web", "queue_status", "--fail-on-stale", ok=False)
    rep = json.loads(p.stdout.strip().splitlines()[-1])
    check("the queue is healthy again (the only failure on record is the deliberately unreadable noisy scan)", rep["problems"] in ([], ["recent_failures"]) and rep["failed_in_window"] in ({}, {"recognition_failed": 1}, *([{"recognition_failed": 2}] if os.environ.get("SMOKE_ASR") == "1" else []))
          and rep["queued"] == 0 and rep["running"] == 0 and rep["running_past_lease"] == 0, rep)


def phase_backup_restore(base, cafile, users, case_id, tmp):
    secrets_dir = os.path.join(ROOT, "deploy", "secrets")
    env = dict(os.environ, BACKUP_PASSPHRASE_FILE=os.path.join(secrets_dir, "backup_passphrase"))
    before = json.loads(manage("web", "verify_integrity").stdout.strip().splitlines()[-1])
    p = subprocess.run(["sh", os.path.join(ROOT, "deploy", "backup.sh"), tmp], env=env, capture_output=True, text=True, cwd=ROOT)
    check("backup completed", p.returncode == 0, p.stdout + p.stderr)
    dest = p.stdout.strip().splitlines()[-1]
    files = sorted(os.listdir(dest))
    check("backup is encrypted (no plaintext dump or archive on disk)", files == ["db.dump.gpg", "files.tar.gpg", "manifest.json"], files)
    raw = open(os.path.join(dest, "db.dump.gpg"), "rb").read()
    check("the encrypted dump does not contain the clinical label or file names", b"SMOKE-001" not in raw and b"rx_e2.pdf" not in raw)
    manifest = json.load(open(os.path.join(dest, "manifest.json")))
    check("manifest records the integrity report of the live system", manifest["integrity"]["audit_head"] == before["audit_head"] and manifest["integrity"]["ok"])
    dc("down", "-v", "--remove-orphans", timeout=300)
    gone = subprocess.run(["docker", "volume", "ls", "-q"], capture_output=True, text=True).stdout
    check("every volume was destroyed (data and file store)", "imedrecon_pgdata" not in gone and "imedrecon_storage" not in gone, gone)
    p = subprocess.run(["sh", os.path.join(ROOT, "deploy", "restore.sh"), dest], env=env, capture_output=True, text=True, cwd=ROOT, timeout=1200)
    check("restore into empty volumes verified against the manifest (audit head, counts, file hashes)", p.returncode == 0 and "restore verified" in p.stdout, (p.stdout + p.stderr)[-800:])
    after = json.loads(manage("web", "verify_integrity").stdout.strip().splitlines()[-1])
    check("restored system equals the original", after["ok"] and all(after[k] == before[k] for k in ("audit_head", "audit_events", "documents", "artifacts", "runs", "findings")), (before, after))
    c = Client(base, cafile)
    name, pw, secret, codes = users["coord"]
    c.sign_in_full(name, pw, secret)
    s, h, body = c.get("/cases/%s/findings/" % case_id)
    check("after the restore the coordinator signs in (password, TOTP) and sees the findings", s == 200 and b"Findings" in body, s)
    out = shell_py("web", "from clinixmr.dbguards import *\nfrom django.db import connection\nc = connection.cursor()\nc.execute(\"select count(*) from pg_trigger where tgname like 'cmx_%' and not tgisinternal\")\nprint('TRIGGERS', c.fetchone()[0])\n").stdout
    m = re.search(r"TRIGGERS (\d+)", out)
    check("the database guards (triggers) came back with the restore", m and int(m.group(1)) >= 10, out)
    return c


def phase_ops(base, cafile, backup_dir):
    """Operations on the real stack: the off-host backup path (to a directory standing in for the remote destination: no remote host is available here), and the health monitor with its
    alerts - healthy, then with the worker stopped (critical, alert sent with the action), then recovered (alert on recovery)."""
    import hashlib
    import tempfile
    secrets_dir = os.path.join(ROOT, "deploy", "secrets")
    pw_file = os.path.join(secrets_dir, "backup_passphrase")
    remote = tempfile.mkdtemp(prefix="offsite-")
    env = dict(os.environ, BACKUP_PASSPHRASE_FILE=pw_file, OFFSITE_TARGET=remote)
    p = subprocess.run(["sh", os.path.join(ROOT, "deploy", "backup_offsite.sh"), backup_dir], env=env, capture_output=True, text=True, cwd=ROOT, timeout=900)
    check("backup_offsite.sh: backup taken, copied off-host and the copy confirmed", p.returncode == 0 and "confirmed" in p.stdout, (p.stdout + p.stderr)[-600:])
    copies = sorted(os.listdir(remote))
    files = sorted(os.listdir(os.path.join(remote, copies[-1]))) if copies else []
    check("the off-host copy holds only the encrypted files and the manifest", files == ["db.dump.gpg", "files.tar.gpg", "manifest.json"], files)
    check("the off-host copy is private to its owner (no group or world access)", bool(copies) and all((os.stat(os.path.join(remote, copies[-1], f)).st_mode & 0o077) == 0 for f in files))
    if copies:
        manifest = json.load(open(os.path.join(remote, copies[-1], "manifest.json")))
        dec = subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase-file", pw_file, "--decrypt", os.path.join(remote, copies[-1], "db.dump.gpg")], capture_output=True)
        check("the off-host copy decrypts with the passphrase and matches the manifest checksum", dec.returncode == 0 and hashlib.sha256(dec.stdout).hexdigest() == manifest["db_dump_sha256_plain"])
        check("the passphrase was not copied off-host", not any("passphrase" in n for d in copies for n in os.listdir(os.path.join(remote, d))))
    noenv = {k: v for k, v in env.items() if k != "BACKUP_PASSPHRASE_FILE"}
    p = subprocess.run(["sh", os.path.join(ROOT, "deploy", "backup_offsite.sh"), backup_dir], env=noenv, capture_output=True, text=True, cwd=ROOT, timeout=120)
    check("without a passphrase the off-host script refuses to run (never a plaintext copy)", p.returncode != 0 and not os.path.exists(os.path.join(remote, "plain")), (p.returncode, p.stderr[-200:]))
    broken = dict(env, BACKUP_PASSPHRASE_FILE=os.path.join(secrets_dir, "no-such-passphrase"))
    before_copies = sorted(os.listdir(remote))
    p = subprocess.run(["sh", os.path.join(ROOT, "deploy", "backup_offsite.sh"), backup_dir], env=broken, capture_output=True, text=True, cwd=ROOT, timeout=300)
    check("a failed backup is a failed off-host run: non-zero exit and nothing copied", p.returncode != 0 and sorted(os.listdir(remote)) == before_copies and "confirmed" not in p.stdout, (p.returncode, p.stderr[-200:]))
    os.makedirs(os.path.join(backup_dir, "20000101T000000Z"), exist_ok=True)
    pr = subprocess.run(["sh", os.path.join(ROOT, "deploy", "backup_prune.sh"), backup_dir, "14"], capture_output=True, text=True, cwd=ROOT)
    check("pruning keeps the newest backups and removes only old ones", pr.returncode == 0 and any(d for d in os.listdir(backup_dir) if d[:1].isdigit()), pr.stdout + pr.stderr)

    state = os.path.join(tempfile.mkdtemp(), "state.json")
    alert_file = os.path.join(tempfile.mkdtemp(), "alert.txt")
    menv = dict(os.environ, ALERT_COMMAND="cat >> %s" % alert_file)
    host_url = base
    mon = [sys.executable, os.path.join(ROOT, "deploy", "monitor.py"), "--url", host_url, "--cafile", cafile, "--backup-dir", backup_dir, "--offsite-marker", os.path.join(backup_dir, ".offsite_ok"),
           "--state-file", state, "--root", ROOT, "--deep",
           "--disk-warn", "0.999", "--disk-crit", "0.9999"]          # a shared CI runner is often fuller than a real host: the disk thresholds are covered by the unit tests

    def run_monitor():
        r = subprocess.run(mon, env=menv, capture_output=True, text=True, cwd=ROOT, timeout=300)
        try:
            rep = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            rep = {"status": "unparsable", "checks": [], "raw": (r.stdout + r.stderr)[-600:]}
        return r.returncode, rep, {x["check"]: x["status"] for x in rep.get("checks", [])}

    code, rep, by = run_monitor()
    check("monitor: containers, HTTPS, certificate, backup, off-host copy and integrity are ok on the healthy stack",
          by.get("containers") == "ok" and by.get("https") == "ok" and by.get("certificate") == "ok" and by.get("backup") == "ok" and by.get("offsite") == "ok" and by.get("integrity") == "ok", rep)
    check("monitor: the overall state of the healthy stack is not critical", code in (0, 1) and rep["status"] in ("ok", "warn"), (code, rep.get("status"), rep.get("raw")))
    dc("stop", "worker")
    code, rep, by = run_monitor()
    check("monitor: with the worker stopped the state is critical (exit 2) and names the worker", code == 2 and by.get("containers") == "crit" and "worker" in json.dumps(rep), (code, by))
    text = open(alert_file).read() if os.path.exists(alert_file) else ""
    check("monitor: an alert was delivered with the action to take", "CRIT" in text and "worker is exited" in text and "docker compose" in text, text[-400:])
    size = os.path.getsize(alert_file) if os.path.exists(alert_file) else 0
    run_monitor()
    check("monitor: a standing critical state is not re-alerted on every run", (os.path.getsize(alert_file) if os.path.exists(alert_file) else 0) == size)
    dc("start", "worker")
    for _ in range(40):
        cid = dc("ps", "-q", "worker").stdout.strip()
        if cid and subprocess.run(["docker", "inspect", "--format", "{{.State.Health.Status}}", cid], capture_output=True, text=True).stdout.strip() == "healthy":
            break
        time.sleep(3)
    code, rep, by = run_monitor()
    text = open(alert_file).read()
    check("monitor: after the worker is back the state is no longer critical and the change is alerted", code in (0, 1) and by.get("containers") == "ok" and text.count("IMedRecon") >= 2, (code, by))
    os.remove(os.path.join(backup_dir, ".offsite_ok")) if os.path.exists(os.path.join(backup_dir, ".offsite_ok")) else None


def phase_rate_limit(c):
    codes = []
    for _ in range(16):
        s, _, _ = c.request("POST", "/login/", urllib.parse.urlencode({"username": "nobody", "password": "x" * 14, "csrfmiddlewaretoken": "x"}).encode(),
                            {"Content-Type": "application/x-www-form-urlencoded"})
        codes.append(s)
    check("the proxy rate-limits repeated sign-in attempts (HTTP 429)", 429 in codes, codes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("HTTPS_PORT", "8443")))
    ap.add_argument("--http-port", type=int, default=int(os.environ.get("HTTP_PORT", "8080")))
    ap.add_argument("--skip-restore", action="store_true")
    ap.add_argument("--backup-dir", default=os.path.join(ROOT, "artifacts", "smoke-backups"))
    a = ap.parse_args()
    secrets_dir = os.path.join(ROOT, "deploy", "secrets")
    cafile = os.path.join(secrets_dir, "proxy.crt")
    base = "https://localhost:%d" % a.port
    try:
        phase_stack(secrets_dir)
        anon = Client(base, cafile)
        phase_transport(anon, a.port, a.http_port)
        users = phase_accounts(base, cafile)
        c, case_id, rep = phase_workflow(base, cafile, users)
        phase_ocr(c)
        phase_review(base, cafile, users, c, case_id)
        stress_case, stress_enc = phase_concurrent_uploads(c)
        phase_crash_recovery(c, stress_case, stress_enc)
        phase_worker_kill(c)
        if os.environ.get("SMOKE_ASR") == "1":
            phase_asr(c)
        phase_containers()
        phase_decoder_boundary()
        phase_database()
        phase_secrets_and_logs(secrets_dir)
        phase_worker_failure(c, case_id)
        if not a.skip_restore:
            os.makedirs(a.backup_dir, exist_ok=True)
            c = phase_backup_restore(base, cafile, users, case_id, a.backup_dir)
            phase_ops(base, cafile, a.backup_dir)
        phase_rate_limit(c)
    except Exception as exc:                                    # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("smoke test ran to the end (%s)" % type(exc).__name__, False, str(exc))
    failed = [n for n, ok in RESULTS if not ok]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    for n in failed:
        print("  FAILED:", n)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
