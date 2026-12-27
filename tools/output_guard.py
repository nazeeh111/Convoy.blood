"""Storage limits for optional, operator-generated capacity fixtures."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil

MIB = 1 << 20
RESERVE = 12 << 30


def capacity_budget(experts, max_output_mib):
    if experts not in (4, 8, 32, 224):
        raise ValueError("unsupported expert count")
    # The exact input is pinned. Include quantized data, metadata, the
    # dense backbone and a conservative margin for GGUF alignment.
    estimate = (416 + 153*experts)*MIB
    if estimate > max_output_mib*MIB:
        raise ValueError(f"allow at least {estimate//MIB} MiB on a dedicated machine")
    return estimate


def check_space(directory, remaining):
    if remaining < 0:
        raise OSError("fixture exceeded its storage budget")
    if shutil.disk_usage(directory).free < RESERVE + remaining:
        raise OSError("insufficient space for output and 12 GiB reserve")


@contextmanager
def staged_weights(path: Path, limit):
    """Remove only this invocation's staging inode, including on failed writes."""
    if path.suffix != ".gguf":
        raise ValueError("output must have a .gguf extension")
    receipt = path.with_suffix(".json")
    partial = path.with_name(path.name+".partial")
    for target in (partial, path, receipt):
        if target.is_symlink() or target.exists():
            raise FileExistsError(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    check_space(path.parent, limit)
    fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    initial = os.fstat(fd)
    os.close(fd)
    try:
        yield partial
        st = partial.lstat()
        if not os.path.samestat(st, initial) or st.st_nlink != 1:
            raise RuntimeError("staging file changed")
        if not 0 < st.st_size <= limit:
            raise OSError("unexpected generated size")
        # Publish without replacing an existing file or copying the weights.
        os.link(partial, path)
    finally:
        try:
            if os.path.samestat(initial, partial.lstat()):
                partial.unlink()
        except FileNotFoundError:
            pass
