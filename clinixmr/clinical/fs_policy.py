"""The filesystem policy of the decoder child: what it may read, and where it may write. Standard library only (builds a `landlock.Policy`; nothing here touches the kernel).

READ (and execute): the operating-system directories that hold the interpreter, shared libraries, Ghostscript and its fonts (/usr, /lib, /bin, ...), the Python installation
(prefix and site-packages), the application's own code, a few named configuration files, and a handful of device nodes.
READ ONE FILE: the single input file assigned to this job.
WRITE: the child's private scratch directory, nothing else.

Everything else is denied by the kernel: the file store and every other uploaded file, the directory the input sits in (no listing, no siblings), /run/secrets and /run/appsecrets
(secrets, database credentials), /proc (other processes' memory and environment), /sys, /home, /root, /data, /scratch except the one input file, /etc except the files named here.
"""
import os
import site
import sys

from . import landlock

SYSTEM_DIRS = ("/usr", "/lib", "/lib64", "/lib32", "/libx32", "/bin", "/sbin")
ETC_PATHS = ("/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/localtime", "/etc/ghostscript", "/etc/fonts", "/etc/alternatives")
DEVICES_READ = ("/dev/urandom", "/dev/random", "/dev/zero")
DEVICES_READ_WRITE = ("/dev/null",)


def interpreter_paths():
    """The directories the running Python needs: its prefixes, its own directory, site-packages."""
    paths = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix, os.path.dirname(os.path.realpath(sys.executable))}
    try:
        paths.update(site.getsitepackages())
    except AttributeError:
        pass
    return sorted(p for p in paths if p and os.path.exists(p))


def decoder_policy(scratch, input_path, code_roots=(), extra_read_exec=()):
    policy = landlock.Policy(deny_tcp=True)
    policy.read_exec(*[d for d in SYSTEM_DIRS if os.path.isdir(d)])
    policy.read_exec(*interpreter_paths())
    policy.read_exec(*code_roots)
    policy.read_exec(*extra_read_exec)
    policy.read_exec(*ETC_PATHS)
    policy.read_file(*DEVICES_READ)
    policy.read_write_file(*DEVICES_READ_WRITE)
    policy.read_file(input_path)
    policy.read_write_tree(scratch)
    return policy
