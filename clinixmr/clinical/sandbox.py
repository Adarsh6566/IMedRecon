"""Run an untrusted-input reader in a separate, restricted child process. Standard library only; it imports neither Django nor the intelligence package.

What is enforced (and reported back in `Outcome.controls`, so the audit trail says what was actually in force and not what was intended):

  every platform   scrubbed environment (an allow-list: no DJANGO_*, CLINIXMR_*, database or key variables), a fresh private scratch directory as working directory and as
                   TEMP, stdin closed, a wall-clock timeout that kills the whole process tree, a cap on the size of everything the child writes to its scratch directory,
                   a cap on the size of the result it may hand back, no inherited file handles.
  Windows          a Job Object around the child (created suspended, resumed only after it is inside the job): job-wide memory limit, limit on the number of processes,
                   CPU-time limit per process, kill-on-close, and the job UI restrictions.
  Linux / macOS    a new session, resource limits (address space, CPU time, file size, open files, no core dumps) and `no_new_privs`; a network namespace through
                   `unshare --net` when the host allows it (reported as `network_namespace`, absent when it does not).

  Linux, with a policy   Landlock (clinixmr.clinical.landlock): the child can read only what the policy lists (its one assigned input file, the interpreter and libraries, the
                   code, a few device nodes) and write only inside its own scratch directory; it cannot read the file store, other uploads, the secrets, /proc or the parent's memory,
                   and (kernel 6.7+) cannot use TCP at all. Applied by the child to itself just before it executes the decoder; irreversible.

`fs_mode` decides what a missing Landlock means: "off" (no policy), "auto" (apply when available, otherwise run and REPORT the gap), "required" (never run the decoder without the
policy: the call returns reason `fs_isolation_unavailable` or `fs_isolation_failed`). Windows and macOS have no equivalent here, so "required" refuses to run there.

What is NOT enforced here, and is reported in `Outcome.not_enforced`: network isolation on Windows and on hosts where unprivileged network namespaces are unavailable, and, without a
Landlock policy, any restriction on which files the child can read (it runs as the same operating-system user as the worker). Those need an operating-system sandbox around the worker
(a container with no network, bubblewrap / AppContainer); this module is the layer inside that, not a replacement for it.
"""
import dataclasses
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

from . import landlock

IS_WINDOWS = os.name == "nt"
ENV_ALLOW = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
             "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "COMMONPROGRAMFILES", "HOME", "HF_HOME", "XDG_CACHE_HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH")
ENV_NEVER_FRAGMENTS = ("SECRET", "PASSWORD", "TOKEN", "CREDENTIAL", "DJANGO_", "CLINIXMR_", "DATABASE", "API_KEY", "PRIVATE")


@dataclasses.dataclass(frozen=True)
class Limits:
    wall_seconds: float = 180.0
    cpu_seconds: int = 170
    memory_bytes: int = 3 << 30
    max_processes: int = 24            # Windows job limit; Linux relies on the container's pids limit (RLIMIT_NPROC counts the whole user, so it is not used)
    max_scratch_bytes: int = 512 << 20
    max_result_bytes: int = 64 << 20
    max_open_files: int = 256


@dataclasses.dataclass
class Outcome:
    ok: bool
    reason: str                        # "", "timeout", "scratch_quota", "exit_nonzero", "no_result", "result_too_large", "start_failed"
    returncode: object
    result: bytes
    stderr_tail: str
    controls: tuple
    not_enforced: tuple
    seconds: float


def child_environment(scratch, extra=None, source=None):
    """An allow-list copy of the environment. Anything that looks like a secret is dropped even if it is on the allow-list."""
    source = os.environ if source is None else source
    env = {k: v for k, v in source.items() if k.upper() in ENV_ALLOW and not any(f in k.upper() for f in ENV_NEVER_FRAGMENTS)}
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = scratch
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    if extra:
        env.update(extra)
    return env


def python_child(module, args, import_paths):
    """Command line for `python -m module args` that ignores PYTHON* variables and user site-packages, and imports from exactly `import_paths` (plus the interpreter's own and a
    `code` directory inside the child's scratch directory, where a filesystem-restricted run places links to just the packages it needs)."""
    boot = ("import os,sys,runpy;sys.path[:0]=[p for p in os.environ['CLINIXMR_CHILD_PATH'].split(os.pathsep) if p]+[os.path.join(os.getcwd(),'code')];m=sys.argv[1];sys.argv=sys.argv[1:];"
            "runpy.run_module(m,run_name='__main__',alter_sys=True)")
    return [sys.executable, "-E", "-s", "-c", boot, module, *args], {"CLINIXMR_CHILD_PATH": os.pathsep.join(import_paths)}


def _tree_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size                  # lstat: a link the child planted is not followed
            except OSError:
                pass
    return total


def read_regular_file(path, limit):
    """Bytes of `path` if it is a plain file of at most `limit` bytes; None if it is missing, a link, a pipe, a device, a directory or too large. The child can replace anything in its
    scratch directory, so the parent never follows links and never opens a pipe (which would block forever). Called only after the child has exited."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        return fh.read(limit + 1) if os.fstat(fh.fileno()).st_size <= limit else None


# ------------------------------------------------------------------ Windows: Job Object

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll", use_last_error=True)

    class _IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("a", "b", "c", "d", "e", "f")]

    class _BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong), ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class _EXTENDED(ctypes.Structure):
        _fields_ = [("Basic", _BASIC), ("Io", _IO), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _UI(ctypes.Structure):
        _fields_ = [("UIRestrictionsClass", wintypes.DWORD)]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    CREATE_SUSPENDED, CREATE_NO_WINDOW, CREATE_NEW_PROCESS_GROUP = 0x4, 0x08000000, 0x200
    LIMIT_PROCESS_TIME, LIMIT_ACTIVE_PROCESS, LIMIT_JOB_MEMORY, LIMIT_KILL_ON_CLOSE = 0x2, 0x8, 0x200, 0x2000
    UI_ALL = 0xFF

    def _make_job(limits):
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
        info = _EXTENDED()
        info.Basic.LimitFlags = LIMIT_PROCESS_TIME | LIMIT_ACTIVE_PROCESS | LIMIT_JOB_MEMORY | LIMIT_KILL_ON_CLOSE
        info.Basic.PerProcessUserTimeLimit = int(limits.cpu_seconds) * 10_000_000          # 100 ns units
        info.Basic.ActiveProcessLimit = int(limits.max_processes)
        info.JobMemoryLimit = int(limits.memory_bytes)
        if not _k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject(limits) failed")
        ui = _UI(UI_ALL)
        if not _k32.SetInformationJobObject(job, 4, ctypes.byref(ui), ctypes.sizeof(ui)):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject(ui) failed")
        return job


# ------------------------------------------------------------------ Linux / macOS

_UNSHARE = None


def _unshare_works():
    """Can this host start a child in a new, empty network namespace without privileges? Probed once."""
    global _UNSHARE
    if _UNSHARE is None:
        exe = shutil.which("unshare")
        ok = False
        if exe and sys.platform.startswith("linux"):
            try:
                ok = subprocess.run([exe, "--net", "--map-root-user", "true"], capture_output=True, timeout=10).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
        _UNSHARE = exe if ok else ""
    return _UNSHARE


def _posix_preexec(limits, fs_policy=None):
    import resource

    def apply():
        os.setsid()
        for res, value in ((resource.RLIMIT_CPU, int(limits.cpu_seconds)), (resource.RLIMIT_AS, int(limits.memory_bytes)), (resource.RLIMIT_FSIZE, int(limits.max_scratch_bytes)),
                           (resource.RLIMIT_NOFILE, int(limits.max_open_files)), (resource.RLIMIT_CORE, 0)):
            resource.setrlimit(res, (value, value))
        if sys.platform.startswith("linux"):
            try:
                import ctypes
                ctypes.CDLL(None, use_errno=True).prctl(38, 1, 0, 0, 0)          # PR_SET_NO_NEW_PRIVS
            except Exception:                                                     # noqa: BLE001  a missing hardening step must not stop the child; it is not listed as enforced then
                pass
        if fs_policy is not None:
            landlock.apply(fs_policy)             # an exception here aborts the start of the child: it never runs unrestricted when a policy was demanded
    return apply


# ------------------------------------------------------------------ the runner


def fs_isolation_possible():
    return (not IS_WINDOWS) and landlock.available()


def run(argv, limits=None, extra_env=None, result_name="result.json", fs_policy=None, fs_mode="off"):
    """Start `argv` as a restricted child and wait for it. The child must write its answer to the path in $CLINIXMR_RESULT (a file in its scratch directory); stdout is discarded.
    `fs_policy` is a callable(scratch_dir) -> landlock.Policy; `fs_mode` is "off", "auto" or "required" (see the module docstring).
    Returns an Outcome. Never raises for a misbehaving child (timeouts, crashes, over-large output); it raises only if the sandbox itself cannot be set up."""
    limits = limits or Limits()
    if fs_mode not in ("off", "auto", "required"):
        raise ValueError("fs_mode must be off, auto or required")
    scratch = tempfile.mkdtemp(prefix="sbx-")
    controls = ["scrubbed_environment", "private_scratch_cwd", "wall_timeout_tree_kill", "scratch_quota", "result_size_cap", "stdin_closed"]
    not_enforced = ["file_read_restriction (same OS user as the worker)"]
    started = time.monotonic()
    result_path = os.path.join(scratch, result_name)
    env = child_environment(scratch, dict(extra_env or {}, CLINIXMR_RESULT=result_path))
    stderr_path = os.path.join(scratch, "stderr.txt")
    job = proc = None
    try:
        kwargs, cmd = {}, list(argv)
        policy = None
        if fs_policy is not None and fs_mode != "off":
            if fs_isolation_possible():
                policy = fs_policy(scratch)
            elif fs_mode == "required":
                return Outcome(False, "fs_isolation_unavailable", None, b"", "", tuple(controls), ("file_read_restriction (Landlock unavailable here; the decoder was NOT started)",), time.monotonic() - started)
            else:
                not_enforced.append("file_read_restriction (Landlock unavailable on this host: the decoder can read what the worker can read)")
        if IS_WINDOWS:
            job = _make_job(limits)
            kwargs["creationflags"] = CREATE_SUSPENDED | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            controls += ["job_object_memory", "job_object_process_count", "job_object_cpu_time", "job_object_kill_on_close", "job_object_ui_restrictions"]
            not_enforced.append("network (no network isolation on Windows without a firewall rule or AppContainer)")
        else:
            kwargs["preexec_fn"] = _posix_preexec(limits, policy)
            controls += ["new_session", "rlimit_address_space", "rlimit_cpu", "rlimit_file_size", "rlimit_open_files", "no_core_dumps"]
            if sys.platform.startswith("linux"):
                controls.append("no_new_privs")
            if policy is not None:
                abi = landlock.abi_version()
                controls.append("fs_landlock_abi%d" % abi)
                not_enforced.remove("file_read_restriction (same OS user as the worker)")
                if abi >= 4 and policy.deny_tcp:
                    controls.append("landlock_tcp_denied")
                else:
                    not_enforced.append("network (Landlock TCP rules need kernel 6.7+)")
            else:
                unshare = _unshare_works()           # the wrapper writes /proc/self/uid_map, which a Landlock policy (rightly) forbids: it is used only without one
                if unshare:
                    cmd = [unshare, "--net", "--map-root-user", *cmd]
                    controls.append("network_namespace")
                else:
                    not_enforced.append("network (unprivileged network namespaces unavailable on this host)")
            not_enforced.append("process_count (needs a container pids limit)")
        stderr_fh = open(stderr_path, "wb")
        try:
            proc = subprocess.Popen(cmd, cwd=scratch, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr_fh, close_fds=True, **kwargs)
        except subprocess.SubprocessError:                          # the child failed while applying its own restrictions (preexec): with a policy this is fail-closed
            stderr_fh.close()
            return Outcome(False, "fs_isolation_failed" if policy is not None else "start_failed", None, b"", "", tuple(controls), tuple(not_enforced), time.monotonic() - started)
        except OSError:
            stderr_fh.close()
            return Outcome(False, "start_failed", None, b"", "", tuple(controls), tuple(not_enforced), time.monotonic() - started)
        if IS_WINDOWS:
            if not _k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):
                err = ctypes.get_last_error()
                proc.kill()
                raise OSError(err, "AssignProcessToJobObject failed")
            _nt.NtResumeProcess(wintypes.HANDLE(int(proc._handle)))
        reason = ""
        deadline = started + limits.wall_seconds
        while proc.poll() is None:
            if time.monotonic() > deadline:
                reason = "timeout"
            elif _tree_size(scratch) > limits.max_scratch_bytes:
                reason = "scratch_quota"
            if reason:
                _kill_tree(proc, job)
                break
            time.sleep(0.05)
        proc.wait()
        stderr_fh.close()
        data = b""
        if not reason:
            if proc.returncode != 0:
                reason = "exit_nonzero"
            else:
                try:
                    size = os.lstat(result_path).st_size
                except OSError:
                    size = None
                if size is None:
                    reason = "no_result"
                elif size > limits.max_result_bytes:
                    reason = "result_too_large"
                else:
                    data = read_regular_file(result_path, limits.max_result_bytes)
                    if data is None:
                        data, reason = b"", "no_result"
        return Outcome(not reason, reason, proc.returncode, data, _tail(stderr_path), tuple(controls), tuple(not_enforced), time.monotonic() - started)
    finally:
        if proc is not None and proc.poll() is None:
            _kill_tree(proc, job)
        if IS_WINDOWS and job:
            _k32.CloseHandle(job)
        shutil.rmtree(scratch, ignore_errors=True)


def _kill_tree(proc, job):
    if IS_WINDOWS:
        if job:
            _k32.TerminateJobObject(job, 1)
        try:
            proc.kill()
        except OSError:
            pass
    else:
        import signal
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except OSError:
                pass


def _tail(path, n=1500):
    data = read_regular_file(path, 8 << 20)
    return (data or b"")[-n:].decode("utf-8", "replace")
