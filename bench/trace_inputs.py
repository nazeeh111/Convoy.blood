"""Read the pinned external routing arrays without fetching weights or opening pickles.

The archive inputs are not distributed with Convoy. Only expert selections
are retained. Text, token identities and probabilities are never replayed.
"""
from __future__ import annotations

import hashlib
import io
import json
import struct
import tarfile
import zipfile

from policy_model import PromptTrace
from read_audit import require
from replay import INPUTS


def pinned(root, name):
    file = root/name
    require(file.is_file() and file.stat().st_size<=8<<20, "missing local trace, see docs/research.md")
    with file.open("rb") as stream:
        data = stream.read((8<<20)+1)
    require(hashlib.sha256(data).hexdigest()==INPUTS[name][1], "changed archive bytes")
    return io.BytesIO(data)


def integers(archive, name, dtype, shape):
    # Only these pinned, little-endian, row-major NPY v1 arrays are allowed.
    # Do not evaluate header fields or load metadata objects.
    expected = ("{'descr': '%s', 'fortran_order': False, 'shape': %s, }" % (dtype, shape)).encode()
    header = b"\x93NUMPY\x01\x00v\x00" + expected.ljust(117) + b"\n"
    entry = archive.getinfo(name+".npy")
    size = 1
    for d in shape:
        size *= d
    require(entry.file_size == 128+size*int(dtype[-1]), "changed routing array shape")
    data = archive.read(entry)
    require(data[:128] == header, "changed routing array header")
    return memoryview(data)[128:]


def olmoe(root):
    with zipfile.ZipFile(pinned(root,"olmoe.npz")) as z:
        phase = integers(z,"phase","|i1",(5067,))
        requests = integers(z,"request","<i4",(5067,))
        ranks = integers(z,"trace","<i4",(5067,16,8))
    groups = [([],[]) for _ in range(36)]
    for i,((task,),p) in enumerate(zip(struct.iter_unpack("<i",requests),phase,strict=True)):
        require(0<=task<36 and p in (0,1) and (p or not groups[task][1]), "unexpected collection order")
        groups[task][p].append(list(struct.iter_unpack("<8i",ranks[512*i:512*(i+1)])))
    order = [t for i in range(9) for t in (i,18+i,27+i,9+i)]
    return [groups[t] for t in order]


def granite(root):
    groups = []
    with tarfile.open(fileobj=pinned(root,"cache.tar.gz"),mode="r:gz") as tar:
        for ent in sorted(tar.getmembers(),key=lambda x:x.name):
            if "/repetition-1/traces/" not in ent.name or not ent.name.endswith(".jsonl"):
                continue
            require(ent.isfile() and ent.size<2<<20, "invalid trace member")
            with tar.extractfile(ent) as stream:
                meta = json.loads(next(stream))
                require(meta["model_id"] == "ibm-granite/granite-3.1-1b-a400m-instruct" and
                        meta["num_experts"] == 32 and meta["experts_per_token"] == 8, "different Granite graph")
                history = {}
                count = 0
                decoding = False
                for record in map(json.loads,stream):
                    phase = record["phase"]
                    require(phase in ("prompt","generated") and (not decoding or phase=="generated"),
                            "invalid prompt boundary")
                    decoding |= phase == "generated"
                    pos, level = record["token_position"], record["layer"]
                    if not decoding:
                        count = max(count,pos+1)
                    require((pos,level) not in history and (pos>=count)==decoding, "duplicate or shifted rank row")
                    history[pos,level] = tuple(record["selected_experts"])
            require(len(history)==24*(count+16), "unexpected trace length")
            stream = [[history[j,i] for i in range(24)] for j in range(count+16)]
            groups.append((stream[:count],stream[count:]))
    return groups


def traces(root, model, steps=None, *, last_only=False):
    """Build one callback per prompt layer, then one per decode input and layer."""
    require(model in ("olmoe","granite") and (steps is None or steps>0), "invalid input selection")
    if model=="olmoe":
        samples = olmoe(root)
        experts,layers,inputs,prompt,generated = 64,16,36,724,4343
    else:
        samples = granite(root)
        experts,layers,inputs,prompt,generated = 32,24,12,162,192
    require(len(samples)==inputs and sum(len(x) for x,_ in samples)==prompt and
            sum(len(y) for _,y in samples)==generated, "missing prompt or decode calls")
    result = []
    for prefix, tail in samples:
        require(1<=len(prefix)<=64 and tail and (steps is None or steps<=len(tail)), "incomplete request")
        for part in (prefix,tail):
            for token in part:
                require(len(token)==layers and all(len(key)==len(set(key))==8 and
                        all(type(k) is int and 0<=k<experts for k in key) for key in token),
                        "invalid expert selection")
        front = [tuple(k for token in prefix for k in token[i]) for i in range(layers)]
        if last_only:
            front[-1] = front[-1][-8:]
        use = tail[:steps]
        rows = front+[keys for token in use for keys in token]
        result.append(PromptTrace(rows,list(range(layers))*(1+len(use)),8,layers))
    return result, layers, experts
