"""Check the pinned public inputs and compare their rank order independently."""

import argparse
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import trace_inputs as data
import replay


def reject(f,*args):
    try:
        f(*args)
    except ValueError:
        return
    raise AssertionError("expected rejection")


def parser_cases():
    def attempt(dtype, order, shape, count, mod=0):
        buf = BytesIO()
        s = ("{'descr': '%s', 'fortran_order': %s, 'shape': %s, }" % (dtype,order,shape)).encode()
        header = b"\x93NUMPY\x01\x00v\x00" + s.ljust(117) + b"\n"
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("test.npy", header + bytes(range(count+mod)))
        with zipfile.ZipFile(buf) as z:
            return data.integers(z,"test","<i4",(2,3))
    assert list(attempt("<i4","False",(2,3),24)) == list(range(24))
    for args in ((">i4","False",(2,3),24), ("<i4","True",(2,3),24), ("<i4","False",(3,2),24),
                 ("<i4","False",(2,3),23), ("<i4","False",(2,3),25), ("|O","False",(2,3),24)):
        reject(attempt,*args)
    with tempfile.TemporaryDirectory() as tmp:
        loc = Path(tmp)
        for key in replay.INPUTS:
            reject(data.pinned,loc,key)
            path = loc/key
            path.write_bytes(b"existing")
            reject(data.pinned,loc,key)
            assert path.read_bytes() == b"existing"
        reject(data.traces,loc,"wrong")
        reject(data.traces,loc,"olmoe",0)
    print("Missing, replaced, transposed, nonnumeric and truncated arrays rejected.")


def compare(root):
    # Never request the network, even if a file disappears between checks.
    import numpy as np
    replay.fetch = data.pinned
    count = tasks = 0
    lengths = {}
    for model, experts, layers, streams in replay.selections(root):
        seqs, depth, n = data.traces(root,model)
        short, _, _ = data.traces(root,model,4,last_only=True)
        assert experts == n and layers == depth
        prompts = []
        if model == "olmoe":
            with np.load(data.pinned(root,"olmoe.npz"),allow_pickle=False) as z:
                request, phase, trace = z["request"], z["phase"], z["trace"]
                for i in streams:
                    prompts.append(trace[(request==i) & (phase==0)].tolist())
        else:
            prefix = {}
            with tarfile.open(fileobj=data.pinned(root,"cache.tar.gz"),mode="r:gz") as archive:
                for member in archive.getmembers():
                    if "/repetition-1/traces/" in member.name and member.name.endswith(".jsonl"):
                        points = defaultdict(dict)
                        with archive.extractfile(member) as f:
                            next(f)
                            for r in map(json.loads,f):
                                if r["phase"]=="prompt":
                                    points[r["token_position"]][r["layer"]] = r["selected_experts"]
                        prefix[Path(member.name).stem] = [[p[i] for i in range(layers)] for _,p in sorted(points.items())]
            prompts = [prefix[k] for k in streams]
        lengths[model] = [len(q) for q in prompts]
        for trace, front, tail, small in zip(seqs,prompts,streams.values(),short,strict=True):
            assert trace.prefill == small.prefill == layers and trace.top == small.top == 8
            assert trace.levels == list(range(layers))*(1+len(tail))
            assert all(len(row)==8*len(front) for row in trace.routes[:layers])
            for j, token in enumerate(front):
                assert [list(r[8*j:8*(j+1)]) for r in trace.routes[:layers]] == token
            assert [list(r) for r in trace.routes[layers:]] == [r for t in tail for r in t]
            assert small.levels == trace.levels[:layers*5]
            assert small.routes[:layers-1] == trace.routes[:layers-1]
            assert list(small.routes[layers-1]) == front[-1][-1]
            assert small.routes[layers:] == trace.routes[layers:layers*5]
            count += (len(front)+len(tail))*layers*8
            tasks += 1
    assert (tasks,count)==(48,716544)
    print(f"Compared {count:,} ordered ranks from {tasks} requests against independent readers.")
    for name, sizes in lengths.items():
        print(name, len(sizes), "prompts,", sum(sizes), "positions, range",min(sizes),max(sizes))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--routes",type=Path,help="also compare the two local archives using NumPy and the original reader")
    args=p.parse_args()
    if not __debug__:
        p.error("enable assertions")
    parser_cases()
    if args.routes is not None:
        compare(args.routes)
