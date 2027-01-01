"""Temporary C++ evaluator for the offline pair bound. No native inference dependency."""
from __future__ import annotations

from contextlib import contextmanager
from itertools import combinations
import os
from pathlib import Path
import subprocess
import tempfile

from cache_bound import require
from measure import guard


@contextmanager
def compiled(options):
    """Build in a unique directory. Never use the model or replace any installed file."""
    with tempfile.TemporaryDirectory(prefix="convoy-pair-") as tmp:
        loc = Path(tmp)
        guard(loc,options.reserve_gib,options.min_free_percent)
        source = Path(__file__).resolve().with_name("pair_cache.cpp")
        executable = loc/"pair-cache"
        subprocess.run([options.cxx,"-std=c++17","-O3","-Wall","-Wextra","-Werror",source,"-o",executable],
                       cwd=loc,env=dict(os.environ,TMPDIR=tmp),timeout=300,check=True)
        require(executable.is_file() and 0 < executable.stat().st_size < 1<<20, "invalid bound executable")
        yield executable
    require(not loc.exists(), "pair checker cleanup failed")


def packet(seq,slots,maximum):
    require(2<=len(seq)<=16 and 1<=slots<=65536 and 1<=maximum<=64, "invalid cache geometry")
    names = {}
    payload = []
    total = 0
    for lane in seq:
        require(1<=len(lane)<=8192, "invalid request length")
        payload.append(str(len(lane)))
        for row in lane:
            require(1<=len(row)<=1024 and all(type(k) is int and k>=0 for k in row) and
                    len(row)==len(set(row)), "expected distinct row keys")
            total += len(row)
            payload.append(str(len(row))+" "+" ".join(str(names.setdefault(k,len(names))) for k in row))
    require(total<=1<<22 and len(names)<=65536, "unbounded pair input")
    return f"{len(seq)} {slots} {maximum} {len(names)}\n"+"\n".join(payload)+"\n"


def evaluate(executable,cases):
    data = [packet(*case) for case in cases]
    require(data and len(data)<=16384 and sum(map(len,data))<=32<<20, "too many pair inputs")
    raw = f"{len(data)}\n"+"".join(data)
    p = subprocess.run([executable],input=raw,text=True,capture_output=True,cwd=executable.parent,
                       env={"LANG":"C","HOME":str(executable.parent)},timeout=3600)
    require(p.returncode==0 and not p.stderr, "native cache bound failed")
    lines = iter(p.stdout.splitlines())
    result = []
    for index,(group,slots,maximum) in enumerate(cases):
        bounds = []
        for i,j in combinations(range(len(group)),2):
            values = list(map(int,next(lines,"").split()))
            require(len(values)==4 and values[:3]==[index,i,j] and values[-1]>0, "wrong pair ordering or cost")
            bounds.append(values[-1])
        result.append(bounds)
    require(next(lines,None) is None, "extra pair output")
    return result
