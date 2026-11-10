"""Linux Landlock: an unprivileged, irreversible, kernel-enforced filesystem (and TCP) policy for the current process and everything it later executes. Standard library only.

Why Landlock: the decoder child runs as the same operating-system user as the worker, so the ordinary permission bits cannot keep it away from the file store, the secrets and the
parent's memory. A read-only mount does not do it either (read-only still means readable). Landlock needs no root, no capability and no mount namespace, which is what this deployment
has (capabilities dropped, no user namespaces under the default container profile): the process restricts itself, once, just before it executes the decoder, and the restriction cannot be
lifted by it or by anything it starts.

How it works: a ruleset *handles* a set of access rights (everything not allowed by a rule is then denied for those rights), rules grant rights beneath a path (a directory tree or a
single file), `restrict_self` makes it binding. Access is decided on the resolved path, so symbolic links, `..`, `/proc/self/root` and bind-mount tricks do not widen it. Already-open
file descriptors keep working (the policy is applied after the descriptors the child legitimately needs are open and before anything untrusted runs).

Handled here: all filesystem rights of ABI 1 (execute, read/write file, read dir, make/remove everything), plus `REFER` (ABI 2) and `TRUNCATE` (ABI 3) when the kernel has them, plus
TCP bind/connect (ABI 4, kernel 6.7+) with no rules, i.e. no TCP at all. NOT handled (Landlock cannot, at the ABIs used here): connecting to an existing UNIX-domain socket by path,
UDP, signals to other processes of the same user, reading another process's memory through ptrace if /proc were allowed (it is not: /proc is not in the policy), and any kernel
vulnerability. The policy is a second wall inside the container, not a replacement for it.

Fail-closed use: `available()` says whether this kernel/container permits it (a container's seccomp profile can block the three system calls; a kernel without the LSM returns ENOSYS or
EOPNOTSUPP). Callers that require the restriction must refuse to run the decoder when it is not available.
"""
import ctypes
import errno
import os
import stat
import struct
import sys

SYS_CREATE, SYS_ADD, SYS_RESTRICT = 444, 445, 446            # the same numbers on x86-64, arm64 and riscv
CREATE_VERSION = 1 << 0
RULE_PATH_BENEATH = 1

EXECUTE, WRITE_FILE, READ_FILE, READ_DIR, REMOVE_DIR, REMOVE_FILE = 1 << 0, 1 << 1, 1 << 2, 1 << 3, 1 << 4, 1 << 5
MAKE_CHAR, MAKE_DIR, MAKE_REG, MAKE_SOCK, MAKE_FIFO, MAKE_BLOCK, MAKE_SYM = 1 << 6, 1 << 7, 1 << 8, 1 << 9, 1 << 10, 1 << 11, 1 << 12
REFER, TRUNCATE = 1 << 13, 1 << 14
NET_BIND_TCP, NET_CONNECT_TCP = 1 << 0, 1 << 1

FS_V1 = (1 << 13) - 1
READ = READ_FILE | READ_DIR
READ_EXEC = READ | EXECUTE
FILE_RIGHTS = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE        # the only rights that make sense on a single file
READ_WRITE_TREE = READ | WRITE_FILE | REMOVE_DIR | REMOVE_FILE | MAKE_DIR | MAKE_REG | MAKE_SYM | REFER | TRUNCATE      # a private scratch directory (no devices, sockets, pipes, execute)


class LandlockError(Exception):
    def __init__(self, what, err=0):
        super().__init__("%s: %s" % (what, os.strerror(err) if err else "unavailable"))
        self.what, self.err = what, err


def _libc():
    return ctypes.CDLL(None, use_errno=True)


def _syscall(libc, number, *args):
    """libc.syscall is variadic: every argument must be passed as a full-width C long or pointer, never as a bare Python int (the upper half of a 32-bit int is undefined)."""
    converted = [ctypes.c_long(number)]
    for a in args:
        converted.append(ctypes.c_void_p(a) if a is None else (ctypes.c_long(a) if isinstance(a, int) else a))
    return libc.syscall(*converted)


def abi_version():
    """The kernel's Landlock ABI version (1..), or 0 when Landlock is not usable here (not Linux, not built in, not enabled, or blocked by the container's seccomp profile)."""
    if not sys.platform.startswith("linux"):
        return 0
    try:
        v = _syscall(_libc(), SYS_CREATE, None, 0, CREATE_VERSION)
    except (OSError, AttributeError):
        return 0
    return int(v) if v > 0 else 0


def available():
    return abi_version() >= 1


class Policy:
    """A list of (path, rights) rules. Paths that do not exist are skipped (the same policy can be used on images with different layouts). Build it in the parent, apply it in the child."""

    def __init__(self, deny_tcp=True):
        self.rules = []
        self.deny_tcp = deny_tcp

    def add(self, path, rights):
        if path:
            self.rules.append((os.path.abspath(str(path)), int(rights)))
        return self

    def read_exec(self, *paths):
        for p in paths:
            self.add(p, READ_EXEC)
        return self

    def read_file(self, *paths):
        for p in paths:
            self.add(p, READ_FILE)
        return self

    def read_write_file(self, *paths):
        for p in paths:
            self.add(p, READ_FILE | WRITE_FILE)
        return self

    def read_write_tree(self, *paths):
        for p in paths:
            self.add(p, READ_WRITE_TREE)
        return self

    def describe(self):
        return ["%s:%s" % (p, hex(r)) for p, r in self.rules]


def apply(policy):
    """Restrict THIS process (and its future children) to `policy`. Irreversible. Raises LandlockError; the caller must treat failure as "do not run the untrusted code"."""
    abi = abi_version()
    if abi < 1:
        raise LandlockError("landlock")
    libc = _libc()
    handled = FS_V1
    if abi >= 2:
        handled |= REFER
    if abi >= 3:
        handled |= TRUNCATE
    net = (NET_BIND_TCP | NET_CONNECT_TCP) if (abi >= 4 and policy.deny_tcp) else 0
    attr = struct.pack("=QQ", handled, net) if abi >= 4 else struct.pack("=Q", handled)
    buf = ctypes.create_string_buffer(attr, len(attr))
    ruleset = _syscall(libc, SYS_CREATE, buf, len(attr), 0)
    if ruleset < 0:
        raise LandlockError("landlock_create_ruleset", ctypes.get_errno())
    try:
        for path, rights in policy.rules:
            try:
                fd = os.open(path, getattr(os, "O_PATH", 0o10000000) | os.O_CLOEXEC)
            except OSError as exc:
                if exc.errno in (errno.ENOENT, errno.ENOTDIR):
                    continue
                raise LandlockError("open %s" % path, exc.errno)
            try:
                is_dir = stat.S_ISDIR(os.fstat(fd).st_mode)
                allowed = rights & handled & (handled if is_dir else FILE_RIGHTS)
                if not allowed:
                    continue
                rule = ctypes.create_string_buffer(struct.pack("=Qi", allowed, fd), 12)
                if _syscall(libc, SYS_ADD, ruleset, RULE_PATH_BENEATH, rule, 0) < 0:
                    raise LandlockError("landlock_add_rule %s" % path, ctypes.get_errno())
            finally:
                os.close(fd)
        if libc.prctl(ctypes.c_long(38), ctypes.c_long(1), ctypes.c_long(0), ctypes.c_long(0), ctypes.c_long(0)) != 0:                                    # PR_SET_NO_NEW_PRIVS: required before restricting without CAP_SYS_ADMIN
            raise LandlockError("prctl(no_new_privs)", ctypes.get_errno())
        if _syscall(libc, SYS_RESTRICT, ruleset, 0) < 0:
            raise LandlockError("landlock_restrict_self", ctypes.get_errno())
    finally:
        os.close(ruleset)
    return {"abi": abi, "tcp_denied": bool(net), "rules": len(policy.rules)}
