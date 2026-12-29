"""Read-only resource checks and private cache control for a local experiment.

The process doing inference never receives a phase number or pressure sample.
No root privileges, global cache drops, memory ballast or writes to cgroups.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import errno
import fcntl
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

MIB = 1 << 20


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def identity(path):
    s = path.stat()
    require(stat.S_ISREG(s.st_mode) and s.st_size >= 32, "expected a regular local GGUF")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def memory_available():
    """An initial sizing hint only. Never used as evidence of enforcement."""
    if sys.platform == "darwin":
        stats = subprocess.check_output(["/usr/bin/vm_stat"], text=True)
        size = int(re.search(r"page size of (\d+) bytes", stats)[1])
        pages = sum(int(re.search(rf"Pages {k}:\s+(\d+)", stats)[1])
                    for k in ("free", "inactive", "speculative"))
        return size * pages
    if sys.platform == "linux":
        text = Path("/proc/meminfo").read_text()
        return 1024 * int(re.search(r"MemAvailable:\s+(\d+) kB", text)[1])
    raise ValueError("resource preflight supports macOS and Linux")


def pairs(path):
    return {k: int(v) for k, v in (s.split() for s in path.read_text().splitlines())}


def device_io(path, device):
    # Count only the exact model volume. Summing partitions, dm and their
    # underlying devices could count a request several times.
    if not path.is_file():
        return None
    for line in path.read_text().splitlines():
        name, *fields = line.split()
        if name == device:
            values = dict(s.split("=", 1) for s in fields)
            if {"rbytes", "rios"} <= values.keys():
                return {k: int(values[k]) for k in ("rbytes", "rios")}
    return None


def membership(pid):
    for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
        if line.startswith("0::"):
            return line[3:]
    return None


def cgroup_root():
    if sys.platform != "linux":
        return None
    group = membership("self")
    if not group or not group.startswith("/") or ".." in Path(group).parts:
        return None
    # Resolve the actual cgroup2 mount, including namespaced mounts where
    # /proc/self/cgroup reports "/" for the workload's own leaf.
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left, right = line.split(" - ", 1)
        if right.split()[0] != "cgroup2":
            continue
        start, mount = (re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), w)
                        for w in left.split()[3:5])
        candidates = [Path(group.lstrip("/"))]
        if Path(group).is_relative_to(start):
            candidates.insert(0, Path(group).relative_to(start))
        for suffix in candidates:
            base = Path(mount) / suffix
            try:
                if (base/"memory.max").is_file() and str(os.getpid()) in (base/"cgroup.procs").read_text().split():
                    return base
            except OSError:
                continue
    return None


class Cap:
    """Observe the benchmark process and its children in their existing leaf."""
    def __init__(self, model, required=False):
        self.root = cgroup_root()
        self.device = f"{os.major(model.stat().st_dev)}:{os.minor(model.stat().st_dev)}"
        self.limit = None
        self.swapped = None
        self.required = required
        if self.root:
            limit = (self.root/"memory.max").read_text().strip()
            self.limit = None if limit == "max" else int(limit)
            swap = self.root/"memory.swap.max"
            self.swapped = swap.read_text().strip() if swap.is_file() else None
        self.enforced = self.limit is not None and self.swapped == "0"
        if required:
            require(self.enforced, "need an existing Linux cgroup v2 with finite memory.max and memory.swap.max=0")
            require(model.stat().st_size > self.limit, "the GGUF must exceed the enforced memory limit")
            require((self.root/"memory.peak").is_file(), "memory.peak is required for the capped comparison")
        self.initial = self.sample()

    def sample(self, pid=None):
        if not self.root or self.limit is None:
            return None
        root = self.root
        processes = (root/"cgroup.procs").read_text().split()
        require(str(os.getpid()) in processes and (pid is None or str(pid) in processes),
                "the client or server left its original memory cgroup")
        require((root/"memory.max").read_text().strip() == str(self.limit), "memory limit changed")
        if self.enforced:
            require((root/"memory.swap.max").read_text().strip() == "0", "swap was enabled")
            require(int((root/"memory.swap.current").read_text()) == 0, "unexpected swap usage")
        events = pairs(root/"memory.events")
        peak = root/"memory.peak"
        return dict(current=int((root/"memory.current").read_text()),
                    peak=int(peak.read_text()) if peak.is_file() else None,
                    limit_events=events["max"], oom=events["oom"], kills=events["oom_kill"],
                    device=device_io(root/"io.stat", self.device))

    def budget(self):
        headroom = memory_available()
        if self.limit is not None:
            # Exclude reclaimable inactive file cache from the working-set
            # estimate. This keeps a resumed trial possible under its own cap.
            snapshot = self.sample()
            inactive = pairs(self.root/"memory.stat").get("inactive_file", 0)
            charged = max(0, snapshot["current"]-inactive)
            headroom = min(headroom, self.limit - charged)
        require(headroom >= 64*MIB, "insufficient memory headroom for a diagnostic")
        # Never silently increase a requested budget. Leave space for the
        # graph, reader, tokenizer, page tables and independent audit.
        return min(1048576, headroom // (2*MIB))

    def summary(self):
        return dict(enforced=self.enforced, memory_max=self.limit,
                    swap_off=self.swapped == "0", required=self.required)


def delta(before, after):
    if before is None:
        require(after is None, "memory accounting changed")
        return None
    require(after and before["oom"] == after["oom"] and before["kills"] == after["kills"],
            "the cgroup encountered an out-of-memory event")
    out = dict(peak=after["peak"], limit_events=after["limit_events"]-before["limit_events"],
               rios=None, rbytes=None)
    if before["device"] and after["device"]:
        for key in ("rios", "rbytes"):
            out[key] = after["device"][key] - before["device"][key]
    require(all(x is None or x >= 0 for x in out.values()), "cgroup counter went backwards")
    return out


@contextmanager
def private_model(source, directory):
    """Require a fresh copy-on-write inode. A full-copy fallback is forbidden."""
    old = identity(source)
    if directory.stat().st_dev != old[0]:
        raise OSError(errno.EXDEV, "choose scratch on the checkpoint volume")
    with tempfile.TemporaryDirectory(dir=directory, prefix="convoy-read-") as tmp:
        target = Path(tmp)/"model.gguf"
        if sys.platform == "darwin":
            clone = ctypes.CDLL(None, use_errno=True).clonefile
            clone.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
            clone.restype = ctypes.c_int
            if clone(os.fsencode(source), os.fsencode(target), 0):
                raise OSError(ctypes.get_errno(), "APFS clone unavailable, refusing a full copy")
        elif sys.platform == "linux":
            with source.open("rb") as original, target.open("xb") as new:
                # Linux FICLONE fails if this filesystem cannot share extents.
                fcntl.ioctl(new, 0x40049409, original.fileno())
        else:
            raise ValueError("cache variation requires APFS clonefile or Linux reflinks")
        own = identity(target)
        require(own[:2] != old[:2] and own[2] == old[2] and target.stat().st_nlink == 1,
                "could not isolate the model file")
        with target.open("rb") as stream:
            yield target, stream
        require(identity(source) == old and identity(target) == own, "checkpoint changed during trial")


def cache_mode(stream, cold):
    """Request a cache policy. Determine the actual effect from measured I/O."""
    fd = stream.fileno()
    if sys.platform == "darwin":
        # /dev/fd/0 duplicates this open file description in the child. Only
        # this private handle is affected. Existing cache hits remain possible.
        fcntl.fcntl(fd, fcntl.F_NOCACHE, int(cold))
        require(bool(fcntl.fcntl(fd, fcntl.F_GETFL) & 0x40000) == cold,
                "descriptor cache setting was not applied")
    elif cold:
        # This is advisory, for this private inode only. Never purge the host.
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
