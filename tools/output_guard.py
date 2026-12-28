"""Storage limits for optional, operator-generated capacity fixtures."""
from contextlib import contextmanager
import hashlib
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


class StagedFile:
    """Only a checked, sequential stream. No path is reopened for writing."""

    def __init__(self,path,file,limit):
        self.path=path
        self.file=file
        self.limit=limit
        self.initial=os.fstat(file.fileno())
        self.check_at=0

    def verify(self):
        current=os.fstat(self.file.fileno())
        try:
            named=self.path.lstat()
        except FileNotFoundError as exc:
            raise RuntimeError("staging file moved") from exc
        if not os.path.samestat(named,self.initial) or current.st_nlink!=1:
            raise RuntimeError("staging file changed")
        return current

    def tell(self):
        return self.file.tell()

    def flush(self):
        self.file.flush()

    def write(self,data):
        view=memoryview(data).cast("B")
        if len(view)>self.limit-self.tell():
            raise OSError("fixture exceeded its storage budget")
        offset=0
        while offset<len(view):
            self.verify()
            pos=self.tell()
            if pos>=self.check_at:
                check_space(self.path.parent,self.limit-pos)
                self.check_at=pos+8*MIB
            size=min(self.check_at-pos,len(view)-offset)
            wrote=self.file.write(view[offset:offset+size])
            if not wrote:raise OSError("short staging write")
            offset+=wrote
        return offset

    def sync(self):
        self.flush()
        os.fsync(self.file.fileno())
        return self.verify()

    def digest(self):
        self.flush()
        self.verify()
        end=self.tell()
        try:
            self.file.seek(0)
            return hashlib.file_digest(self.file,"sha256").hexdigest()
        finally:
            self.file.seek(end)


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
    fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    with os.fdopen(fd,"w+b",buffering=0) as file:
        stage=StagedFile(partial,file,limit)
        try:
            yield stage
            st=stage.sync()
            if not 0 < st.st_size <= limit or st.st_size!=stage.tell():
                raise OSError("unexpected generated size")
            check_space(partial.parent,0)
            if receipt.is_symlink() or receipt.exists():
                raise FileExistsError(receipt)
            # Never replace an existing destination or copy the weights.
            os.link(partial, path, follow_symlinks=False)
            if not os.path.samestat(path.lstat(),stage.initial):
                raise RuntimeError("published file changed")
        finally:
            try:
                if os.path.samestat(stage.initial, partial.lstat()):
                    partial.unlink()
            except FileNotFoundError:
                pass
