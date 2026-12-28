"""Separate the number of positional reads from the number of destination buffers.

Run on Darwin with the original Cues file. Every call uses an actual contiguous
run of selected tensor slices. No inference or estimates of token latency here.
"""
from __future__ import annotations
import argparse
import ctypes as c
import fcntl
import json
import os
from pathlib import Path
import random
import sys
import time
import tempfile

from measure import Counters, MODEL_SHA, delta, digest

MODEL=Path("examples/cues.gguf")
ROOT=Path(__file__).resolve().parents[1]
PART=16384


class IOVec(c.Structure):
    _fields_=[("base",c.c_void_p),("size",c.c_size_t)]


def offsets():
    sys.path.insert(0,str(ROOT/".local"/"llama.cpp"/"gguf-py"))
    import gguf
    result={}
    for tensor in gguf.GGUFReader(MODEL).tensors:
        if not tensor.name.endswith("_exps.weight"):continue
        if tensor.n_bytes!=PART*8:raise ValueError("different layer geometry")
        result[tensor.name]=int(tensor.data_offset)
    if len(result)!=9:raise ValueError("expected three matrices per layer")
    return sorted(result.values())


def run():
    if sys.platform!="darwin":raise ValueError("requires Darwin storage counters")
    if MODEL.stat().st_size!=1525408 or digest(MODEL)!=MODEL_SHA:
        raise ValueError("expected the pinned Cues GGUF")
    starts=offsets()
    libc=c.CDLL(None,use_errno=True)
    for fn in (libc.pread,libc.preadv):
        fn.argtypes=[c.c_int,c.c_void_p,c.c_int if fn==libc.preadv else c.c_size_t,c.c_int64]
        fn.restype=c.c_ssize_t
    counters=Counters()
    pid=os.getpid()
    buf=c.create_string_buffer(8*(PART+1024))
    base=c.addressof(buf)
    # Do not verify the timed inode with buffered reads. On Darwin the
    # already resident pages can satisfy subsequent F_NOCACHE requests.
    original=MODEL.read_bytes()
    with tempfile.TemporaryFile(buffering=0) as tmp:
        fd=tmp.fileno()
        fcntl.fcntl(fd,fcntl.F_NOCACHE,1)
        if tmp.write(original)!=len(original):raise OSError("short fixture write")
        os.fsync(fd)
        return compare(libc,counters,pid,buf,base,starts,original,fd)


def compare(libc,counters,pid,buf,base,starts,original,fd):
    calls=[]
    for width in (2,4,8):
        for repeat in range(4):
            offsets_=[offset+PART*i for offset in starts for i in range(0,8,width)]
            random.Random(154+width+repeat).shuffle(offsets_)
            outputs=["scatter","contiguous"] if repeat in (0,3) else ["contiguous","scatter"]
            for method in outputs:
                stride=PART+(1024 if method=="scatter" else 0)
                vec=(IOVec*width)(*[IOVec(base+j*stride,PART) for j in range(width)])
                read=libc.preadv if method=="scatter" else libc.pread
                dest,size=(vec,width) if method=="scatter" else (base,width*PART)
                for offset in offsets_:
                    if read(fd,dest,size,offset)!=width*PART:raise OSError(c.get_errno(),"short read")
                    if b"".join(c.string_at(v.base,v.size) for v in vec)!=original[offset:offset+width*PART]:
                        raise ValueError("read contents differ")
                before=counters.read(pid)
                start=time.perf_counter_ns()
                for offset in offsets_:
                    if read(fd,dest,size,offset)!=width*PART:raise OSError(c.get_errno(),"short read")
                elapsed=time.perf_counter_ns()-start
                after=counters.read(pid)
                calls.append(dict(width=width,repeat=repeat,method=method,calls=len(offsets_),
                                  logical_bytes=len(offsets_)*width*PART,elapsed_ns=elapsed,
                                  process_bytes=delta(before[2],after[2]),
                                  device_ops=delta(before[1],after[1]),device_bytes=delta(before[0],after[0])))
    return dict(model=MODEL_SHA,page_bytes=os.sysconf("SC_PAGE_SIZE"),tile_bytes=PART,
                matrix_starts=starts,trials=calls)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("build/runs/probe.json"))
    path=parser.parse_args().out
    if path.exists():raise FileExistsError(path)
    doc=run()
    path.parent.mkdir(exist_ok=True,parents=True)
    with path.open("x") as f:json.dump(doc,f,indent=2);f.write("\n")
    print("page and offsets",doc["page_bytes"],doc["matrix_starts"])
    for n in (2,4,8):
        for name in ("scatter","contiguous"):
            records=[r for r in doc["trials"] if r["width"]==n and r["method"]==name]
            size=sum(r["logical_bytes"] for r in records)
            print(n,name,"process bytes per payload byte",sum(r["process_bytes"] for r in records)/size)
