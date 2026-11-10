# Day 5: the decoder's filesystem boundary

Status: **enforced by the Linux kernel (Landlock) where the kernel allows it, and fail-closed in production. Not enforced on Windows or macOS. Not production-ready.**
The section "Verification status" says which statements were checked on which machine.

## The gap this closes

Day 3/4 ran each uploaded file through a restricted child process, but the child still ran as the same operating-system user as the worker. In the worker container that user could read
the whole file store (`/data`, every patient's upload), the secrets (`/run/appsecrets`, database password, application keys) and the worker's own memory and environment through `/proc`.
A read-only mount does not prevent reading, and ordinary permission bits cannot separate two processes of the same user. A compromised decoder (the classic risk: a crafted PDF or image)
could therefore have read other patients' documents.

## The mechanism (smallest reliable one for this architecture)

**Linux Landlock** (`clinixmr/clinical/landlock.py`). The child applies a filesystem policy to *itself*, once, just before it runs the decoder; the kernel then enforces it for that process and
everything it starts, and nothing can lift it. It needs no root, no capability and no mount or user namespace, which is exactly what the worker container has (`cap_drop: ALL`, default
seccomp profile, no user namespaces). Alternatives considered and rejected:

| Alternative | Why not |
|---|---|
| bubblewrap / `unshare` mount namespaces / chroot | need `CAP_SYS_ADMIN` or user namespaces; both are deliberately unavailable in the container |
| One container per job via the Docker socket | the socket is root-equivalent on the host: a larger hole than the one it closes |
| Run the decoder as a different Unix user | needs `CAP_SETUID`; also leaves the file store readable by whoever owns it |
| Make the store unreadable and pass bytes over a pipe | would also work, but Ghostscript and the OCR/ASR libraries want paths; Landlock gives the same guarantee without changing the readers |
| seccomp filter on `open` | cannot express path-based rules |
| Read-only mounts / application-level path checks | not isolation: reading is still allowed, and the checks run inside the process being constrained |

## What the policy allows (`clinixmr/clinical/fs_policy.py`)

| Access | What |
|---|---|
| **read one file** | the single input file assigned to this job (staged by the trusted worker parent into the worker's scratch area) |
| **read and execute** | the operating-system directories with the interpreter, shared libraries, Ghostscript and fonts (`/usr`, `/lib*`, `/bin`, `/sbin`), the Python installation and `site-packages`, a few named config files (`/etc/ld.so.cache`, `/etc/ghostscript`, `/etc/fonts`, ...), `/dev/urandom`, `/dev/zero`, `/dev/null` |
| **code** | exactly two directories, the `clinixmr` and `imedrecon` packages, linked into the child's scratch directory; the rest of the application tree is not readable (in a development checkout this keeps `private_storage/` out of reach) |
| **write** | the child's own private scratch directory, nothing else |
| **TCP** | none at all (Landlock ABI 4, kernel 6.7+) |

Everything else is refused by the kernel, including: every other uploaded file, the directory the input sits in (no listing, no neighbours), the file store, `/run/secrets`,
`/run/appsecrets`, `/proc` (the worker's memory and environment), `/sys`, `/home`, `/root`, the rest of `/etc`, and any program outside the read-execute set. Access is decided on the
resolved path, so symbolic links, `..`, hard links, renames, `/proc/self/root` and `O_PATH` descriptors do not widen it.

**Trusted file access stays in the worker parent:** it verifies the stored file against its SHA-256, stages the copy and passes only that path. The child never receives a storage key.

## Fail closed

`CLINIXMR_FS_ISOLATION` = `off` | `auto` | `required`:
* `required` (the only value production settings accept): if the kernel or the container's seccomp profile does not allow Landlock, the decoder is **never started**; the read fails with `sandbox_fs_isolation_unavailable` (audited), and the worker refuses to start at all.
* `auto` (development default): apply when possible, otherwise read anyway and report `file_read_restriction (Landlock unavailable ...)` in the controls and the audit label.
* The audit event of every document records `isolation = process+landlock` or `process`, so the trail says what actually isolated the read.
* **Self-test at every worker start** (`manage.py sandbox_selftest`, also runnable on demand): a child restricted like a decoder is launched with a program that attacks this deployment's *real* targets (the real file store contents, the real secret files, the real database address, /proc, the parent) and the worker refuses to start if any attempt gets through. `--control` runs the same attacks without the policy and requires them to succeed, which proves the attacks can see a hole.

## Verification status

| Claim | Local (Windows) | Local Linux kernel (WSL2, ABI 7) | CI hosted Linux runner | CI worker container | Real host |
|---|---|---|---|---|---|
| Policy refuses other uploads, neighbours, secrets, `/proc` (parent memory/environment), `/etc`, links, `..`, `O_PATH`, writes outside scratch, exec outside the set, TCP, widening itself | no (no Landlock) | **yes**, 24 tests + 3 mutations (open the input's directory / `/` / skip `restrict_self` each make tests fail) | **yes** (`sandbox-linux` job) | **yes**, self-test against the real store and secrets (`deploy` job, see commit log) | no |
| Control run: the same probes succeed without the policy | no | yes | yes | yes | no |
| Real readers still work under the policy (history file, Ghostscript PDF text layer); same result with and without the policy | no | no (no Ghostscript) | yes | yes (end to end through the smoke test) | no |
| Timeouts, memory limits, scratch quota, tree kill still work | yes (Windows paths) | yes | yes | yes | no |
| `required` never starts a decoder without the policy (tested by making Landlock "unavailable") | yes | yes | yes | n/a | no |
| Production settings reject anything but `required` | yes | - | yes | - | no |

## What remains unenforced or unverified (be specific)

* **Windows and macOS: no filesystem isolation of the decoder.** Landlock is Linux-only. A Job Object cannot restrict reads; the equivalent would be an AppContainer or restricted token with ACLs, which is not implemented. The Windows development worker is therefore *not* protected by this mechanism and `required` refuses to run there. Production is a Linux container.
* **Metadata is visible:** Landlock does not restrict `stat`. A compromised decoder that already knows or guesses a path can learn that it exists and its size; it cannot list directories, so it cannot discover names, and it cannot read content.
* **Not restricted by Landlock at these ABIs:** connecting to an existing UNIX-domain socket by path, UDP, signals to other processes of the same user, kernel vulnerabilities. The worker container has no UNIX sockets of interest and no network except the database, and the child has no TCP (kernel >= 6.7); on older kernels TCP from the child is *not* blocked by Landlock (the container's internal network is then the only barrier) and this is reported as `network (Landlock TCP rules need kernel 6.7+)`.
* **The kernel must provide Landlock** (Linux 5.13+ with the LSM enabled) **and the container's seccomp profile must allow the three Landlock system calls.** That was true for the GitHub-hosted Ubuntu runner and Docker's default profile used in CI; it must be checked on the real host, which the start-up self-test does automatically.
* **The decoder can read system files** under `/usr`, `/lib*`, `/bin` and the Python installation (needed to run). They contain no patient data or secrets, but they are "container files" it can read. `/etc` is limited to the named files.
* **The worker parent itself still holds the database credentials** and the read-only mount of the whole file store; only the decoder child is confined. A compromise of the worker parent (not the decoder) is outside this mechanism.
* **Speech recognition models** are not in the image, so the larger-memory audio path was not exercised under the policy.
* **Resource-exhaustion** limits remain as before (memory, CPU, scratch, timeouts; process-count on Linux relies on the container's pids limit).
* Tested only with synthetic documents.
