"""Private, append-only trial checkpoints with an exact configuration and verified prefix."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import stat
import sys


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def line(value):
    return (json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True)+"\n").encode()


def encode(row):
    return line(dict(row=row, checksum=hashlib.sha256(line(row)).hexdigest()))


def location(output):
    return output.with_name("."+output.name+".parts")


@contextmanager
def resume(output, header, validate):
    """Check every complete row. Hold the advisory lock throughout collection."""
    if output is None:
        yield [], lambda r: None
        return
    path = location(output)
    need(not path.is_symlink() and (not path.exists() or path.is_file()), "unsafe partial-results path")
    flags = os.O_APPEND | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
        fresh = True
    except FileExistsError:
        fd = os.open(path, flags)
        fresh = False
    with os.fdopen(fd, "a+b") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        st = os.fstat(fd)
        need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid()
             and st.st_size <= 64 << 20 and not st.st_mode & 0o077 and os.path.samestat(st, path.lstat()),
             "partial results must be private, unlinked and regular")
        need(not output.exists() and not output.is_symlink(), "the output already exists")
        head = line(header)
        if fresh:
            f.write(head)
            f.flush()
            os.fsync(fd)
        f.seek(0)
        need(f.readline() == head, "different model, cap, program or settings in the partial run")
        rows = []
        for data in f:
            need(data.endswith(b"\n"), "truncated partial trial")
            item = json.loads(data)
            need(isinstance(item, dict) and "row" in item and encode(item["row"]) == data,
                 "changed partial trial")
            validate(len(rows), item["row"])
            rows.append(item["row"])
        if rows:
            print(f"Verified {len(rows)} completed trials before resuming", file=sys.stderr, flush=True)
        position = f.tell()
        def append(row):
            nonlocal position
            cur = path.lstat()
            need(os.path.samestat(st, cur) and cur.st_nlink == 1 and cur.st_size == position,
                 "partial run was replaced or modified")
            f.write(encode(row))
            f.flush()
            os.fsync(fd)
            position = f.tell()
        yield rows, append


def finish(output, header, rows):
    """Called after final output readback. Remove only the exact duplicate."""
    path = location(output)
    if not path.exists() or path.is_symlink():
        return
    info = path.lstat()
    if info.st_uid != os.getuid() or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
        return
    expected = line(header)+b"".join(encode(row) for row in rows)
    if info.st_size == len(expected) and path.read_bytes() == expected and os.path.samestat(info, path.lstat()):
        path.unlink()
