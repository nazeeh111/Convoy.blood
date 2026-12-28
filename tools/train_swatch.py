"""Train a tiny Qwen3MoE from scratch on disjoint two-color recall examples.

No test examples participate in training, early stopping or export. The
training checkpoint stays in the caller's bounded temporary directory.
"""
from __future__ import annotations

from collections import Counter
import hashlib
from itertools import islice
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
sys.path.insert(0,str(ROOT/".local/llama.cpp/gguf-py"))
from measure import guard
from swatch import examples,split

SEED=71181
MAX_STEPS=2400
BATCH=16
INTERVAL=50
DEV=64


def pack(rows,torch):
    x=[]
    y=[]
    for case in rows:
        prompt=case.input_ids()
        label=list(case.answer.encode())+[257]
        x.append(prompt+label[:-1])
        y.append([-100]*(len(prompt)-1)+label)
    return torch.tensor(x),torch.tensor(y)


def train(path,reserve_gib,min_free):
    if path.exists() or path.is_symlink():raise FileExistsError(path)
    guard(path.parent,reserve_gib,min_free)
    import numpy
    import torch
    import torch.nn.functional as F
    from train_cues import Cues,export

    torch.set_num_threads(1)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True)
    sampler=examples("train")
    dev=list(islice(examples("dev"),DEV))
    model=Cues()
    optimizer=torch.optim.AdamW(model.parameters(),lr=.002)
    counts=Counter()
    trace=[]
    digest=hashlib.sha256()
    perfect=0
    dev_rows=[pack(dev[i:i+BATCH],torch) for i in range(0,DEV,BATCH)]
    for step in range(1,MAX_STEPS+1):
        batch=list(islice(sampler,BATCH))
        for example in batch:
            assert split(example.a)==split(example.b)=="train"
            counts[example.key]+=1
            digest.update((example.a+example.b+example.key).encode())
        x,y=pack(batch,torch)
        scores=model(x)
        loss=F.cross_entropy(scores.flatten(0,1),y.flatten())
        if not torch.isfinite(loss):raise ValueError("nonfinite training loss")
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True)
        optimizer.step()
        if step%INTERVAL:continue
        guard(path.parent,reserve_gib,min_free)
        with torch.no_grad():
            correct=digits=0
            for xx,yy in dev_rows:
                misses=(model(xx).argmax(-1)!=yy) & (yy!=-100)
                correct+=int((~misses.any(1)).sum())
                digits+=int(misses.sum())
        trace.append(dict(step=step,train_loss=float(loss.detach()),dev_exact=correct,dev_token_errors=digits))
        print(step,round(trace[-1]["train_loss"],5),correct,"of",DEV,"dev sequences",flush=True)
        perfect=perfect+1 if correct==DEV else 0
        if perfect>=3:break

    # Use a local metadata name. The tokenizer and shape match Cues, but
    # no Cues parameters or training pairs are read or copied.
    guard(path.parent,reserve_gib,min_free)
    export(model,path,name="Convoy Swatch")
    if not 1_500_000<=path.stat().st_size<1_600_000:raise ValueError("unexpected checkpoint size")
    with path.open("rb") as f:checksum=hashlib.file_digest(f,"sha256").hexdigest()
    return dict(seed=SEED,steps=step,train_examples=step*BATCH,train_queries=counts,
                train_inputs=digest.hexdigest(),dev_examples=DEV,history=trace,
                torch=str(torch.__version__),numpy=str(numpy.__version__),
                params=sum(p.numel() for p in model.parameters()),model_bytes=path.stat().st_size,
                sha256=checksum)
