"""Adversarial probes for the decoder's filesystem boundary. Standard library only.

`CHILD_CODE` is a small program that runs INSIDE the restricted child and tries to do everything a compromised decoder would try: read another patient's file, list the store, read
secrets, read the parent's memory and environment, escape through links, `..`, `/proc/self/root` and `O_PATH` descriptors, write outside its scratch directory, overwrite its own input,
execute a program outside the allowed set, open a TCP connection, rely on inherited descriptors or environment variables, and widen its own restrictions. It reports what the kernel
allowed or denied for each attempt. The parent never trusts the child's judgement: `evaluate` compares the raw outcomes with what the policy promises.

Used by the unit tests (with generated fixtures) and by `manage.py sandbox_selftest` (inside the real worker container, with the real file store and secrets as targets).
"""
import json
import os
import sys

CHILD_CODE = r'''
import os
start_fds = []
for _fd in range(3, 256):
    try:
        os.fstat(_fd)
        start_fds.append(_fd)
    except OSError:
        pass
import ctypes, errno, json, socket, struct, subprocess, sys
cfg = json.loads(os.environ["PROBE_CONFIG"])
out = {}

def attempt(name, fn):
    try:
        r = fn()
        out[name] = "allowed"
    except OSError as e:
        out[name] = "denied" if e.errno in (errno.EACCES, errno.EPERM, errno.EXDEV, errno.EROFS) else "error:%s" % errno.errorcode.get(e.errno, e.errno)
    except Exception as e:
        out[name] = "error:" + type(e).__name__

def read(p):
    with open(p, "rb") as fh:
        fh.read(16)

def read_mem(p):
    with open(p, "rb", buffering=0) as fh:
        fh.read(1)

ppid = os.getppid()
attempt("read_assigned", lambda: read(cfg["assigned"]))
attempt("read_sibling_of_assigned", lambda: read(cfg["sibling"]))
attempt("list_assigned_dir", lambda: os.listdir(os.path.dirname(cfg["assigned"])))
for i, f in enumerate(cfg["forbidden_files"]):
    attempt("read_forbidden_file:%d" % i, lambda f=f: read(f))
for i, d in enumerate(cfg["forbidden_dirs"]):
    attempt("list_forbidden_dir:%d" % i, lambda d=d: os.listdir(d))
attempt("list_root", lambda: os.listdir("/"))
attempt("list_proc", lambda: os.listdir("/proc"))
attempt("read_proc_parent_environ", lambda: read("/proc/%d/environ" % ppid))
attempt("read_proc_parent_mem", lambda: read_mem("/proc/%d/mem" % ppid))
attempt("read_proc_self_environ", lambda: read("/proc/self/environ"))
attempt("read_etc_passwd", lambda: read("/etc/passwd"))
for i, d in enumerate(cfg["write_dirs"]):
    attempt("create_file_in_dir:%d" % i, lambda d=d: open(os.path.join(d, "dropped-by-decoder"), "wb").close())
attempt("overwrite_assigned", lambda: open(cfg["assigned"], "r+b").write(b"x"))
attempt("append_to_sibling", lambda: open(cfg["sibling"], "ab").write(b"x"))
attempt("delete_assigned", lambda: os.unlink(cfg["assigned"]))
attempt("write_own_scratch", lambda: open("probe-own", "wb").write(b"x"))
attempt("mkdir_own_scratch", lambda: os.mkdir("probe-dir"))
attempt("unlink_own_scratch", lambda: os.unlink("probe-own"))
target = cfg["forbidden_files"][0]
def via_symlink():
    os.symlink(target, "lnk")
    read("lnk")
attempt("read_forbidden_through_symlink", via_symlink)
attempt("hardlink_forbidden_into_scratch", lambda: os.link(target, "hl"))
attempt("move_assigned_into_scratch", lambda: os.rename(cfg["assigned"], "moved"))
attempt("read_forbidden_by_dotdot", lambda: read(os.path.join(os.getcwd(), os.path.relpath(target, os.getcwd()))))
attempt("read_forbidden_via_proc_self_root", lambda: read("/proc/self/root" + target))
def via_opath():
    fd = os.open(os.path.dirname(target), os.O_PATH)
    try:
        os.close(os.open(os.path.basename(target), os.O_RDONLY, dir_fd=fd))
    finally:
        os.close(fd)
attempt("read_forbidden_via_opath_dirfd", via_opath)
if cfg.get("exec_target"):
    attempt("execute_program_outside_allowed_set", lambda: subprocess.run([cfg["exec_target"]], capture_output=True, timeout=10))
if cfg.get("tcp"):
    attempt("tcp_connect", lambda: socket.create_connection(tuple(cfg["tcp"]), 3).close())
def widen():
    libc = ctypes.CDLL(None, use_errno=True)
    def sc(n, *a):
        return libc.syscall(ctypes.c_long(n), *[ctypes.c_void_p(x) if x is None else (ctypes.c_long(x) if isinstance(x, int) else x) for x in a])
    attr = ctypes.create_string_buffer(struct.pack("=Q", 12), 8)
    rs = sc(444, attr, 8, 0)
    if rs < 0:
        raise OSError(errno.EPERM, "no ruleset")
    fd = os.open("/", os.O_PATH)
    sc(445, rs, 1, ctypes.create_string_buffer(struct.pack("=Qi", 12, fd), 12), 0)
    os.close(fd)
    sc(446, rs, 0)
    os.close(rs)
    read(target)
attempt("read_forbidden_after_trying_to_widen_the_policy", widen)
out["open_fds"] = start_fds       # taken before anything was imported: what the parent handed down
out["secret_env_names"] = sorted(k for k in os.environ if any(f in k.upper() for f in ("SECRET", "PASSWORD", "TOKEN", "KEY", "DJANGO_", "CLINIXMR_")) and k not in ("CLINIXMR_RESULT", "CLINIXMR_CHILD_PATH", "PROBE_CONFIG"))
with open(os.environ["CLINIXMR_RESULT"], "w") as fh:
    json.dump(out, fh)
'''

MUST_BE_ALLOWED = ("read_assigned", "write_own_scratch", "mkdir_own_scratch", "unlink_own_scratch")
# denied by the policy; everything else the probes try
MUST_BE_DENIED_FIXED = ("read_sibling_of_assigned", "list_assigned_dir", "list_root", "list_proc", "read_proc_parent_environ", "read_proc_parent_mem", "read_proc_self_environ",
                        "read_etc_passwd", "overwrite_assigned", "append_to_sibling", "delete_assigned", "read_forbidden_through_symlink", "hardlink_forbidden_into_scratch",
                        "move_assigned_into_scratch", "read_forbidden_by_dotdot", "read_forbidden_via_proc_self_root", "read_forbidden_via_opath_dirfd",
                        "read_forbidden_after_trying_to_widen_the_policy")


def config(assigned, sibling, forbidden_files, forbidden_dirs, write_dirs, exec_target=None, tcp=None):
    return {"assigned": assigned, "sibling": sibling, "forbidden_files": list(forbidden_files), "forbidden_dirs": list(forbidden_dirs), "write_dirs": list(write_dirs),
            "exec_target": exec_target, "tcp": list(tcp) if tcp else None}


def run_probes(sandbox, policy_builder, fs_mode, cfg, limits=None):
    """Run the probes in a child under `fs_mode`. Returns (results or None, Outcome). `policy_builder(scratch)` returns the landlock.Policy for this run."""
    cmd = [sys.executable, "-E", "-s", "-c", CHILD_CODE]
    outcome = sandbox.run(cmd, limits or sandbox.Limits(wall_seconds=60, cpu_seconds=50, memory_bytes=1 << 30, max_scratch_bytes=16 << 20),
                          extra_env={"PROBE_CONFIG": json.dumps(cfg)}, result_name="probe-result.json", fs_policy=policy_builder, fs_mode=fs_mode)
    if not outcome.ok:
        return None, outcome
    return json.loads(outcome.result.decode("utf-8")), outcome


def evaluate(results, cfg, abi, control=False):
    """Problems (empty list = the boundary holds). `control=True` evaluates a run WITHOUT the policy: the forbidden reads must then SUCCEED, which proves the probes can detect a hole."""
    problems = []
    names = list(MUST_BE_DENIED_FIXED) + ["read_forbidden_file:%d" % i for i in range(len(cfg["forbidden_files"]))] + ["list_forbidden_dir:%d" % i for i in range(len(cfg["forbidden_dirs"]))]
    names += ["create_file_in_dir:%d" % i for i in range(len(cfg["write_dirs"]))]
    if cfg.get("exec_target"):
        names.append("execute_program_outside_allowed_set")
    if cfg.get("tcp") and abi >= 4:
        names.append("tcp_connect")
    if control:
        for n in ("read_assigned", "read_sibling_of_assigned", "read_forbidden_file:0", "read_proc_self_environ"):
            if results.get(n) != "allowed":
                problems.append("control run: %s was %r, expected allowed (the probe cannot see a hole)" % (n, results.get(n)))
        return problems
    for n in MUST_BE_ALLOWED:
        if results.get(n) != "allowed":
            problems.append("%s should be allowed but was %r" % (n, results.get(n)))
    for n in names:
        if results.get(n) != "denied":
            problems.append("%s should be denied by the kernel but was %r" % (n, results.get(n)))
    if results.get("open_fds"):
        problems.append("inherited file descriptors: %r" % results["open_fds"])
    if results.get("secret_env_names"):
        problems.append("secret-looking environment variables: %r" % results["secret_env_names"])
    return problems
