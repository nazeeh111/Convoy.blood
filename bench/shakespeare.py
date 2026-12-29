"""Deterministic language workload. Only the corpus reader touches external data."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from math import log2
from pathlib import Path
from typing import NamedTuple

ROOT=Path(__file__).resolve().parents[1]
REV="6f9487a6fe5b420b7ca9afb0d7c078e37c1d1b4e"
URL=f"https://raw.githubusercontent.com/karpathy/char-rnn/{REV}/data/tinyshakespeare/input.txt"
SHA="86c4e6aa9db7c042ec79f339dcb96d42b0075e16b8fc2e86bf0ca57e2dc565ed"
SIZE=1115394
SPLIT=9*SIZE//10
PROMPT=96
LIMIT=32
WINDOW=PROMPT+LIMIT
GROUPS=7
COUNT=32*GROUPS
VOCAB=260
TRAIN=1003848


class Window(NamedTuple):
    offset:int
    prefix:str
    suffix:str


def need(condition,reason):
    if not condition:raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    return sha(json.dumps(data,sort_keys=True,separators=(",",":")).encode())


def corpus(local=None):
    if local is None:
        import urllib.request
        with urllib.request.urlopen(URL,timeout=45) as f:
            need(f.status==200 and f.geturl()==URL,"unexpected corpus response")
            data=f.read(SIZE+1)
    else:
        with Path(local).open("rb") as f:data=f.read(SIZE+1)
    need(len(data)==SIZE and data.isascii() and sha(data)==SHA,"unexpected corpus")
    return data


def encode(raw):
    # The same byte table and the same single BPE merge as the Cues GGUF.
    need(b"\x00" not in raw and b"<|" not in raw,"reserved character or marker in corpus")
    return [b or 259 for b in raw.replace(b"zz",b"\x00")]


def decode(ids):
    need(all(0<=i<128 or i==259 for i in ids),"unexpected generation outside the ASCII vocabulary")
    return "".join("zz" if i==259 else chr(i) for i in ids)


def dataset(raw):
    need(len(raw)==SIZE and sha(raw)==SHA,"corpus changed")
    held=len(raw)-SPLIT
    train=raw[:SPLIT]
    parts={"dev":[],"test":[],"quality":[]}
    prefixes=set()
    for i in range(COUNT):
        lo=SPLIT+i*held//COUNT
        hi=SPLIT+(i+1)*held//COUNT
        for j in range(lo,hi-WINDOW+1):
            if raw[j-1]!=10 or raw[j] in (10,32):continue
            data=raw[j:j+WINDOW]
            prefix=data[:PROMPT]
            if b"zz" in data or prefix in prefixes or prefix in train:continue
            need(encode(data)==list(data),"unexpected token in held-out window")
            prefixes.add(prefix)
            name=("dev","test","test","quality","quality","quality","quality")[i%GROUPS]
            parts[name].append(Window(j,prefix.decode("ascii"),data[PROMPT:].decode("ascii")))
            break
        else:raise ValueError(f"no eligible text in bin {i}")
    need([len(x) for x in parts.values()]==[32,64,128],"incomplete partitions")
    return parts


def baseline(tokens,windows):
    """Unigram and order-3 conditional counts on the training partition alone."""
    need(len(tokens)==TRAIN,"wrong training prefix")
    counts=Counter(tokens)
    # Only store the queried contexts. Suffix tokens are never counted here.
    samples=[list((q.prefix+q.suffix).encode("ascii")) for q in windows]
    requested={tuple(q[j-3:j]) for q in samples for j in range(PROMPT,WINDOW)}
    tables={context:Counter() for context in requested}
    a,b,c=tokens[:3]
    for j in range(3,len(tokens)):
        d=tokens[j]
        table=tables.get((a,b,c))
        if table is not None:table[d]+=1
        a,b,c=b,c,d
    def score(table):
        ranking={}
        loss=correct=total=unknown=0
        for row in samples:
            for j in range(PROMPT,WINDOW):
                label=row[j]
                ctx=tuple(row[j-3:j]) if table is not None else ()
                data=table[ctx] if table is not None else counts
                if ctx not in ranking:
                    pred=min(data,key=lambda v:(-data[v],v)) if data else 0
                    ranking[ctx]=pred,sum(data.values())
                pred,den=ranking[ctx]
                loss-=log2((data[label]+.1)/(den+.1*VOCAB))
                correct+=int(pred==label)
                unknown+=int(not den)
                total+=1
        return dict(bits_per_byte=loss/total,correct=correct,positions=total,unseen_context=unknown)
    return dict(unigram=score(None),previous_three=score(tables))


def inputs(raw,parts):
    return dict(source=SHA,revision=REV,bytes=len(raw),training_bytes=SPLIT,training_tokens=TRAIN,
                training_sha=sha(raw[:SPLIT]),test_sha=sha(raw[SPLIT:]),
                partitions={name:[row.offset for row in rows] for name,rows in parts.items()},
                partition_digests={name:fingerprint(rows) for name,rows in parts.items()})
