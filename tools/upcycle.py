"""Generate a *capacity test*, not a claim about a pretrained sparse checkpoint.

The exact Qwen3 0.6B Q4_K_M input is required. Keep attention, norms, vocab
and output. Build distinct, independently materialized FFNs by permuting
paired 256-channel blocks and perturbing their native quantizer scales.
Router rows are sampled from the learned gate matrix, not expert-trained.
No zero padding, file holes, duplicate extents, hidden alternate weight source
or runtime knowledge of the transformation. Serve with ordinary Qwen3MoE GGUF.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
from output_guard import capacity_budget, staged_weights
import sys
import signal
import time

ROOT=Path(__file__).resolve().parents[1]
if (ROOT/".local/llama.cpp/gguf-py").exists():
    sys.path.insert(0,str(ROOT/".local/llama.cpp/gguf-py"))

BASE="7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa"
SEED=35681
D=1024
H=3072


def sha256(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def new_weights(t, layer, expert, part):
    import numpy as np
    rng=np.random.Generator(np.random.PCG64([SEED,layer,expert]))
    order=rng.permutation(H//256)
    # In gate and up the permutation applies to rows. In down it applies
    # to quantization blocks within a row. Never split a K quantization block.
    unit={"Q4_K":144,"Q6_K":210}[t.tensor_type.name]
    if part=="down":
        x=t.data.reshape(D,H//256,unit)
        data=np.ascontiguousarray(x[:,order,:])
    else:
        x=t.data.reshape(H//256,256,-1)
        data=np.ascontiguousarray(x[order])
    data=data.reshape(-1,unit)
    cols=slice(0,4) if unit==144 else slice(208,210)
    scales=data[:,cols].view("<f2")
    # A bounded positive multiplier, identical for d and dmin in a Q4_K
    # block, changes the function without requantizing the block payload.
    rng=np.random.Generator(np.random.PCG64([SEED,layer,expert,{"gate":1,"up":2,"down":3}[part]]))
    factor=1+(rng.integers(-16,17,(len(scales),1),dtype=np.int16).astype("f4")/512)
    scales[:]=scales.astype("f4")*factor
    return data


def convert(src, path, count, max_output_mib=256):
    limit=capacity_budget(count,max_output_mib)
    if sha256(src)!=BASE:
        raise ValueError("Use the pinned Qwen3 0.6B Q4_K_M GGUF (see documentation)")
    with staged_weights(path,limit) as partial:
        receipt=write_model(src,partial,count,limit)
    with path.with_suffix(".json").open("x") as out:
        out.write(json.dumps(receipt,indent=2)+"\n")
    print(json.dumps(receipt),flush=True)


def write_payload(w,stage,plan,count):
    # The GGUF library normally opens a pathname with "wb". Supply the
    # existing exclusive stream to its single-file header writer instead.
    from gguf.gguf_writer import WriterState
    if w.state is not WriterState.NO_FILE or w.fout is not None or len(w.tensors)!=1:
        raise ValueError("expected an unopened single-file writer")
    stage.verify()
    w.fout=[stage]
    w.state=WriterState.EMPTY
    start=time.monotonic()
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.write_ti_data_to_file()
    for (data,spec),info in zip(plan,w.tensors[0].values(),strict=True):
        w.write_padding(stage,stage.tell())
        begin=stage.tell()
        if spec is None:
            stage.write(memoryview(data).cast("B"))
        else:
            layer,part=spec
            for expert in range(count):
                matrix=new_weights(data,layer,expert,part)
                stage.write(memoryview(matrix).cast("B"))
            if part=="up":
                print(f"layer {layer+1}/28 • {stage.tell():,} bytes • {time.monotonic()-start:.1f}s",flush=True)
        if stage.tell()-begin!=info.nbytes:
            raise ValueError("wrong expert byte count")
        w.write_padding(stage,info.nbytes)
    return stage.sync()


def write_model(src,partial,count,limit):
    import gguf
    import numpy as np
    r=gguf.GGUFReader(src)
    w=gguf.GGUFWriter(None,"qwen3moe")
    for k,v in r.fields.items():
        if k.startswith("GGUF.") or k in ("general.architecture","general.name","general.size_label",
                                          "general.basename","general.file_type"): continue
        w.add_key_value(k.replace("qwen3.","qwen3moe."),v.contents(),v.types[0],
                        sub_type=v.types[1] if len(v.types)>1 else None)
    w.add_name(f"Convoy Qwen3 0.6B storage experiment x{count}")
    w.add_expert_count(count)
    w.add_expert_used_count(2)
    w.add_expert_feed_forward_length(H)
    plan=[]
    expert_bytes=0
    for t in r.tensors:
        part=t.name.split(".")[-2].removeprefix("ffn_")
        if part not in ("gate","up","down"):
            w.add_tensor_info(t.name,t.data.shape,t.data.dtype,t.n_bytes,raw_dtype=t.tensor_type)
            plan.append((t.data,None))
            continue
        layer=int(t.name.split(".")[1])
        if part=="gate":
            rng=np.random.Generator(np.random.PCG64([SEED,layer]))
            rows=rng.choice(H,count,replace=False)
            weight=gguf.dequantize(t.data[rows],t.tensor_type).astype("f4")
            weight/=np.linalg.norm(weight,axis=1,keepdims=True)
            w.add_tensor_info(f"blk.{layer}.ffn_gate_inp.weight",weight.shape,weight.dtype,weight.nbytes)
            plan.append((weight,None))
        name=f"blk.{layer}.ffn_{part}_exps.weight"
        w.add_tensor_info(name,(count,*t.data.shape),t.data.dtype,t.n_bytes*count,raw_dtype=t.tensor_type)
        expert_bytes+=t.n_bytes*count
        plan.append((t,(layer,part)))
    size=sum(item.nbytes for item in w.tensors[0].values())
    if size>limit:raise ValueError("unexpected fixture size")
    print(f"writing {len(plan)} tensors, {expert_bytes:,} expert bytes",flush=True)
    stat=write_payload(w,partial,plan,count)
    if stat.st_blocks*512 < size:
        raise ValueError("expected fully materialized weight file")
    digest=partial.digest()
    receipt=dict(source=BASE,model=digest,bytes=stat.st_size,allocated_bytes=stat.st_blocks*512,
                 expert_bytes=expert_bytes,experts=count,used=2,seed=SEED,
                 layers=28,numpy=np.__version__,llama_cpp="aa16847d7c49c1094d076dc8e1cdd2413b485a98",
                 physical_ram=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                 provenance="generated capacity test, no sparse fine tuning")
    return receipt


if __name__=="__main__":
    # A normal termination unwinds the staging context. SIGKILL cannot.
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(128+signal.SIGTERM))
    ap=argparse.ArgumentParser()
    ap.add_argument("base",type=Path)
    ap.add_argument("out",type=Path)
    ap.add_argument("--experts",type=int,choices=(4,8,32,224),required=True)
    ap.add_argument("--max-output-mib",type=int,default=256,help="explicit storage budget, default refuses every capacity size")
    a=ap.parse_args()
    try:
        convert(a.base,a.out,a.experts,a.max_output_mib)
    except (ValueError,OSError) as exc:
        ap.error(str(exc))
