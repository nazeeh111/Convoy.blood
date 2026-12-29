"""Small next-character MoE with no prompt or answer supervision."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import struct
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
sys.path.insert(0,str(ROOT/".local/llama.cpp/gguf-py"))
from measure import guard
from shakespeare import (LIMIT,PROMPT,SPLIT,TRAIN,WINDOW,baseline,corpus,dataset,encode,
                         inputs,need,sha)

SEED=246011
UPDATES=4096
BATCH=8
WARMUP=128
LIMIT_BYTES=1600000


def rate(step):
    if step<=WARMUP:return .003*step/WARMUP
    t=(step-WARMUP)/(UPDATES-WARMUP)
    return .0003+.00135*(1+math.cos(math.pi*t))


def starts():
    state=random.Random(SEED)
    for _ in range(UPDATES):
        yield [state.randrange(TRAIN-WINDOW) for _ in range(BATCH)]


def teacher_forcing(model,windows,torch):
    """Use the held-out target only as input to the following position."""
    import torch.nn.functional as F
    detail=[]
    with torch.no_grad():
        for index in range(0,len(windows),BATCH):
            rows=windows[index:index+BATCH]
            t=torch.tensor([list((q.prefix+q.suffix).encode("ascii")) for q in rows])
            output=model(t[:,:-1])[:,PROMPT-1:,:]
            labels=t[:,PROMPT:]
            losses=F.cross_entropy(output.transpose(1,2),labels,reduction="none")/math.log(2)
            correct=output.argmax(-1)==labels
            need(losses.shape==correct.shape==(len(rows),LIMIT) and bool(losses.isfinite().all()),"bad predictions")
            for q,x,y in zip(rows,losses,correct,strict=True):
                detail.append(dict(offset=q.offset,bits=x.double().sum().item(),correct=int(y.sum())))
    total=len(detail)*LIMIT
    return dict(positions=total,correct=sum(x["correct"] for x in detail),
                bits_per_byte=sum(x["bits"] for x in detail)/total,windows=detail)


def train(path,raw,reserve,percent):
    need(not path.exists() and not path.is_symlink(),"choose a fresh local checkpoint name")
    guard(path.parent,reserve,percent)
    import numpy
    import torch
    import torch.nn.functional as F
    from train_cues import Cues,export
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True)
    data=encode(raw[:SPLIT])
    need(len(data)==TRAIN and max(data)<260,"training tokenizer drift")
    tokens=torch.tensor(data,dtype=torch.long)
    rolling=tokens.unfold(0,WINDOW+1,1)
    model=Cues()
    optimizer=torch.optim.AdamW(model.parameters(),lr=rate(1))
    logs=[]
    positions=hashlib.sha256()
    running=0.
    for step,sample in enumerate(starts(),1):
        if step%64==1:guard(path.parent,reserve,percent)
        positions.update(struct.pack("<8I",*sample))
        selected=rolling[torch.tensor(sample)]
        x,y=selected[:,:-1],selected[:,1:]
        for cfg in optimizer.param_groups:cfg["lr"]=rate(step)
        scores=model(x)
        loss=F.cross_entropy(scores.flatten(0,1),y.flatten())
        need(bool(torch.isfinite(loss)),"nonfinite training loss")
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True)
        optimizer.step()
        running+=loss.detach().item()/math.log(2)
        if step%128==0:
            logs.append(dict(step=step,rate=rate(step),mean_bits=running/128))
            print(step,UPDATES,"mean training bits",round(running/128,5),flush=True)
            running=0.
    need(step==UPDATES,"incomplete training")
    guard(path.parent,reserve,percent)
    model.eval()
    parts=dataset(raw)
    quality=dict(**baseline(data,parts["quality"]),model=teacher_forcing(model,parts["quality"],torch))
    print("held-out bits per byte",[(k,round(v["bits_per_byte"],5)) for k,v in quality.items()],flush=True)
    params=sum(p.numel() for p in model.parameters())
    need(params==379520,"unexpected architecture")
    # Export to private scratch and install with exclusive creation.
    # This fixed model has no variable-size tensors, sharding or external vocabulary.
    guard(Path(tempfile.gettempdir()),reserve,percent)
    with tempfile.TemporaryDirectory(prefix="text-export-") as d:
        tmp=Path(d)/"model.gguf"
        export(model,tmp,name="Convoy Shakespeare")
        size=tmp.stat().st_size
        need(1500000<=size<LIMIT_BYTES and tmp.stat().st_nlink==1,"unexpected checkpoint size")
        data=tmp.read_bytes()
        model_id=sha(data)
        with path.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
    need(path.stat().st_nlink==1 and sha(path.read_bytes())==model_id,"different GGUF")
    return dict(inputs=inputs(raw,parts),seed=SEED,training_starts=positions.hexdigest(),
                updates=UPDATES,batch=BATCH,window=WINDOW,observations=UPDATES*BATCH*WINDOW,
                torch=str(torch.__version__),numpy=str(numpy.__version__),params=params,
                model=model_id,model_bytes=size,history=logs,quality=quality)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("target",type=Path,help="new private directory on a filesystem with scratch space")
    p.add_argument("--corpus",type=Path,help="the exact pinned public file, otherwise read into memory over HTTPS")
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=p.parse_args()
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100 or (sys.platform!="darwin" and a.min_free_percent):
        p.error("invalid resource limits")
    target=a.target
    if target.is_symlink() or target.exists():p.error("choose a new directory")
    guard(target.parent,a.reserve_gib,a.min_free_percent)
    guard(Path(tempfile.gettempdir()),a.reserve_gib,a.min_free_percent)
    raw=corpus(a.corpus)
    target.mkdir(mode=0o700)
    checkpoint=target/"shakespeare.gguf"
    print("training from pinned public text",len(raw),flush=True)
    doc=train(checkpoint,raw,a.reserve_gib,a.min_free_percent)
    with (target/"model.json").open("x") as record:
        json.dump(doc,record,indent=2,allow_nan=False)
        record.write("\n")
    print(doc["model_bytes"],doc["model"],flush=True)


if __name__=="__main__":main()
