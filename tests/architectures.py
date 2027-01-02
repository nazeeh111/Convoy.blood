"""Test actual GGUF graphs and all declared CPU expert precision paths.

Each synthetic derivative is made from the local Cues file in a fresh private
directory. The next case only starts after its predecessor has been removed.
No exported weight file, answer text or model path is stored in the report.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import NamedTuple

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"bench"),str(ROOT/".local/llama.cpp/gguf-py")]
from fixtures import F32, digest
from measure import INPUTS, guard
from parity import fingerprint,invoke,oracle
from wire import convoy_cmd,server
import scheduling

LIB=ROOT/"build/lib"/("libconvoy_native."+("dylib" if sys.platform=="darwin" else "so"))
LIMIT=6
BOUND=4<<20


class Shape(NamedTuple):
    arch:str
    precision:str
    width:int=64
    hidden:int=64
    layers:int=3
    experts:int=8
    top:int=2
    kv:int=2


KINDS=("F32","F16","BF16","Q4_0","Q4_1","Q5_0","Q5_1","Q8_0","Q2_K","Q3_K","Q4_K","Q5_K","Q6_K")
CASES=[
    Shape("llama","F32",kv=1),
    Shape("olmoe","F32"),
    Shape("qwen3moe","F32"),
    Shape("llama","F16",hidden=96,top=1,kv=1),
    Shape("olmoe","BF16",hidden=96,top=4),
    Shape("llama","Q4_0",hidden=128,top=2,kv=1),
    Shape("qwen3moe","Q4_1",hidden=96,top=4),
    Shape("llama","Q5_0",hidden=96,top=4,kv=1),
    Shape("olmoe","Q5_1",hidden=128,top=8),
    Shape("qwen3moe","Q8_0",hidden=32,experts=16,top=16,kv=1),
    Shape("qwen3moe","Q2_K",256,256,2,4,2,2),
    Shape("llama","Q3_K",256,256,2,4,2,2),
    Shape("olmoe","Q4_K",256,256,2,4,2,8),
    Shape("qwen3moe","Q5_K",256,256,2,4,2,2),
    Shape("llama","Q6_K",256,256,2,4,2,2),
]


def prompts():
    long="Count all the letters before the final word in this longer test:"
    assert len(long.encode())==64
    return [q+":" for q,_ in INPUTS[:8]]+[
        long,"What is a stable sort?","On a whiteboard, draw a triangle and label its corners.",
        "Which moon is closest to Jupiter?","Écris un mot pour le matin.",
        "Capital of Japan 東京","0, 1, 1, 2, 3,","Finish the first line of a poem about winter."]


def quantizer(library=LIB):
    import numpy as np
    import gguf
    lib=ctypes.CDLL(str(library))
    op=lib.ggml_quantize_chunk
    op.argtypes=[ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_int64,
                 ctypes.c_int64,ctypes.c_int64,ctypes.c_void_p]
    op.restype=ctypes.c_size_t
    required=lib.ggml_quantize_requires_imatrix
    required.argtypes=[ctypes.c_int]
    required.restype=ctypes.c_bool

    def quantize(values,kind):
        if kind==gguf.GGMLQuantizationType.F32:return values
        block,size=gguf.GGML_QUANT_SIZES[kind]
        cols=values.shape[-1]
        if required(kind.value) or cols%block or values.dtype!=np.float32 or not values.flags.c_contiguous:
            raise ValueError("invalid quantizer input")
        buf=np.empty((*values.shape[:-1],cols//block*size),dtype=np.uint8)
        actual=op(kind.value,values.ctypes.data,buf.ctypes.data,0,values.size//cols,cols,None)
        if actual!=buf.nbytes:raise ValueError("wrong quantizer payload")
        return buf
    return quantize


def make(path,shape,quantize):
    import gguf
    import numpy as np
    if path.exists() or path.is_symlink():raise FileExistsError(path)
    base=ROOT/F32.label
    if base.stat().st_size!=F32.size or digest(base)!=F32.sha:
        raise ValueError("expected the pinned Cues input")
    reader=gguf.GGUFReader(base)
    w=gguf.GGUFWriter(path,shape.arch)
    h=shape.hidden
    d=shape.width
    k=shape.kv*32
    e=shape.experts
    w.add_name("Convoy architecture check")
    w.add_block_count(shape.layers)
    w.add_context_length(512)
    w.add_embedding_length(d)
    w.add_feed_forward_length(h*shape.top if shape.arch=="qwen3moe" else h)
    if shape.arch=="qwen3moe":w.add_expert_feed_forward_length(h)
    w.add_expert_count(e)
    w.add_expert_used_count(shape.top)
    w.add_head_count(d//32)
    w.add_head_count_kv(shape.kv)
    w.add_key_length(32)
    w.add_value_length(32)
    w.add_layer_norm_rms_eps(1e-6)
    w.add_rope_freq_base(10000.)
    for key,field in reader.fields.items():
        if key.startswith("tokenizer."):
            w.add_key_value(key,field.contents(),field.types[0],sub_type=field.types[1] if len(field.types)>1 else None)
    tensors={t.name:t.data for t in reader.tensors}
    rng=np.random.default_rng(20941)
    total=payload=0

    def add(name,*dims,expert=False):
        nonlocal total,payload
        src=tensors[name+".weight"]
        assert src.ndim==len(dims)
        values=np.array(src,copy=True)
        if tuple(dims)!=src.shape:
            # Deterministic extension of row and column dimensions. Small
            # perturbations avoid introducing tied router rows when E grows.
            for axis,length in enumerate(dims):
                values=np.take(values,np.arange(length)%src.shape[axis],axis=axis)
            if len(dims)>1:
                values*=np.float32(math.sqrt(src.shape[-1]/dims[-1]))
                values+=rng.standard_normal(dims,dtype=np.float32)*np.float32(.001)
        kind=gguf.GGMLQuantizationType[shape.precision if expert else "F32"]
        data=quantize(np.ascontiguousarray(values,dtype=np.float32),kind)
        total+=data.nbytes
        if total>BOUND-65536:raise ValueError("fixture allocation would exceed limit")
        if expert:payload+=data.nbytes
        w.add_tensor(name+".weight",data,raw_dtype=kind)

    add("output_norm",d)
    add("token_embd",260,d)
    add("output",260,d)
    for i in range(shape.layers):
        prefix=f"blk.{i}."
        add(prefix+"attn_norm",d)
        add(prefix+"ffn_norm",d)
        if shape.arch!="llama":
            norm=d if shape.arch=="olmoe" else 32
            add(prefix+"attn_q_norm",norm)
            add(prefix+"attn_k_norm",norm)
        for name,rows in (("attn_q",d),("attn_k",k),("attn_v",k),("attn_output",d)):
            add(prefix+name,rows,d)
        add(prefix+"ffn_gate_inp",e,d)
        for name in ("gate","up"):
            add(prefix+"ffn_"+name+"_exps",e,h,d,expert=True)
        add(prefix+"ffn_down_exps",e,d,h,expert=True)
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.write_ti_data_to_file()
    if w.fout[0].tell()+total+4096>BOUND:raise ValueError("GGUF header exceeds allowance")
    # write_tensors_to_file would emit tensor metadata a second time here.
    for info in list(w.tensors[0].values()):
        w.write_tensor_data(info.tensor)
    w.close()
    if path.stat().st_size>BOUND:raise ValueError("fixture exceeded byte limit")
    return payload


def exercise(path,shape,payload,neon=False,*,adaptive=False,progress=False,binary=ROOT/'build/convoy'):
    questions=prompts()
    argv=[binary,"inspect","--model",path,"--ctx",256,"--lanes",16,
          "--slots",4,"--cache-mib",2,"--kv-mib",16,"--read-span",4,"--cache-layout","planes"]
    if neon:argv.append("--f32-neon")
    if adaptive:argv.append("--adaptive-reads")
    if progress:argv.extend(["--progress-order","--ready-groups"])
    probe=subprocess.run(list(map(str,argv)),capture_output=True,text=True,timeout=120)
    if probe.returncode:
        raise ValueError((shape,probe.stderr[-500:],probe.stdout[-500:]))
    plan=json.loads(probe.stdout)
    stride=payload//shape.layers//shape.experts
    assert plan["f32_neon"]==neon and (not neon or plan["f32_neon_available"])
    assert plan.get('adaptive_reads',False)==adaptive
    assert plan.get('progress_order',False)==progress
    assert plan["architecture"]==shape.arch and plan["slot_bytes"]==stride and plan["slots"]==4
    assert plan["expert_bytes"]==payload and plan["top_k"]==shape.top
    assert plan["kv_known"] and plan["kv_bytes_per_token"]==2*shape.layers*shape.kv*64
    reference,_=oracle(path,questions,LIMIT,64)
    expected=fingerprint(reference)
    for q,row in zip(questions,reference,strict=True):
        assert len(q.encode())<=64 and row["layers"] and row["layers"]==list(range(shape.layers))*(len(row["routes"])//shape.layers)
        assert row["token_ids"] or len(row["routes"])==shape.layers
        for ids in row["routes"]:
            assert len(ids)%shape.top==0 and max(ids)<shape.experts and min(ids)>=0
    report=dict(shape=shape._asdict(),sha256=digest(path),file_bytes=path.stat().st_size,
                expert_bytes=payload,kv_per_token=plan["kv_bytes_per_token"],reference=expected,
                accepted=sum(len(r["token_ids"]) for r in reference),
                ranks=sum(len(ids) for r in reference for ids in r["routes"]),trials=[])
    inputs=[json.dumps(dict(model="convoy",prompt=q,stream=False,raw=True,
                            options=dict(temperature=0,num_predict=LIMIT))) for q in questions]
    extra=["--batch",64,"--audit","--timeout-ms",300000]
    outputs=None
    for lanes,slots,width,delay in ((1,1,1,0),(16,4,4,0 if progress else 32)):
        cmd=list(argv)
        cmd[1]="engine"
        for opt,val in (("--lanes",lanes),("--slots",slots),("--read-span",width)):
            cmd[cmd.index(opt)+1]=val
        cmd.extend([*extra,*scheduling.flags(delay)])
        if lanes==1:cmd.append("--sync")
        rows,stats=invoke(cmd,inputs)
        scheduling.verify(stats,lanes,delay)
        assert stats["completed"]==len(questions) and stats["rank_outputs"]==report["ranks"]
        assert stats["accepted_tokens"]==report["accepted"] and stats["cache_bytes"]==slots*stride
        assert stats["expert_bytes"]==stats["fetches"]*stride
        assert stats["f32_neon"]==neon
        assert 0<=stats["neon_vectors"]<=3*report["ranks"]
        assert bool(stats["neon_vectors"])==(neon and shape.precision=="F32")
        observed=[]
        texts=[]
        for item,ref in zip(rows,reference,strict=True):
            body=item["body"]
            assert item["status"]==200 and body["done"]
            got={key:body[key] for key in ref}
            if got!=ref:
                raise AssertionError((shape,lanes,item["id"],[k for k in got if got[k]!=ref[k]]))
            observed.append(got)
            texts.append(body["response"])
        if outputs is not None:assert texts==outputs
        outputs=texts
        report["trials"].append(dict(lanes=lanes,slots=slots,span=width,sweep_turns=delay,
             fingerprint=fingerprint(observed),fetches=stats["fetches"],merged=stats["merged_fetches"],
             neon_vectors=stats["neon_vectors"],
             cache_bytes=stats["cache_bytes"],shared=stats["decode_shared_reads"],gap=stats["max_turn_gap"]))
        if progress:
            assert stats["progress_order"] and stats["deadline_order"] and not stats["layer_turns"]
            assert stats["ready_groups"] and stats["tight_turns"]<=stats["owner_turns"]
            report["trials"][-1].update({k:stats[k] for k in
                ("progress_order","deadline_order","layer_turns","ready_groups","tight_turns")})
        if adaptive:
            assert stats["adaptive_reads"] and 1<=stats["adaptive_span"]<=stats["adaptive_peak_span"]<=width
            assert stats["read_ns"]==stats["adaptive_stall_ns"]+stats["overlapped_read_ns"]
            assert stats["adaptive_stall_ns"]<=stats["adaptive_active_ns"]
            assert stats["adaptive_grouped_reads"]<=stats["merged_fetches"]
            assert stats["adaptive_overlapped_groups"]<=stats["adaptive_grouped_reads"]
            assert stats["adaptive_fast_windows"]+stats["adaptive_slow_windows"]<=stats["owner_turns"]//4
            report["trials"][-1].update({k:v for k,v in stats.items()
                if k.startswith("adaptive_") or k in ("read_ns","overlapped_read_ns","owner_turns")})
    cmd=convoy_cmd(lanes=1,model=path,binary=binary)
    if adaptive:cmd.append("--adaptive-reads")
    if progress:cmd.extend(["--progress-order","--ready-groups"])
    cmd.extend(["--sync","--read-span","2","--batch","64","--timeout-ms","300000"])
    if neon:cmd.append("--f32-neon")
    with server(cmd,1) as (channels,ctrl,_):
        assert ctrl.json("/api/ps")["models"][0]["details"]["family"]==shape.arch
        assert ctrl.json("/api/show",{"model":"convoy"})["details"]["family"]==shape.arch
        for i in (0,8):
            reply=channels[0].start("/api/generate",dict(json.loads(inputs[i]),stream=True))
            assert reply.status==200
            events=[json.loads(x) for x in reply if x.strip()]
            assert events[-1]["done"] and sum(int(x["done"]) for x in events)==1
            assert events[-1]["eval_count"]==len(reference[i]["token_ids"])
            assert "".join(x["response"] for x in events)==outputs[i]
        metrics=ctrl.json("/metrics")
        assert metrics.get("adaptive_reads",False)==adaptive
        assert metrics.get("progress_order",False)==progress
        assert metrics["f32_neon"]==neon
        assert bool(metrics["neon_vectors"])==(neon and shape.precision=="F32")
        report["http_neon_vectors"]=metrics["neon_vectors"]
        report["http"]=metrics["completed"]
        assert report["http"]==2
    return report,reference


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path)
    p.add_argument("--case",type=int,choices=range(len(CASES)))
    p.add_argument("--f32-neon",action="store_true")
    p.add_argument("--adaptive-reads",action="store_true")
    p.add_argument("--progress-order",action="store_true",help="test adaptive progress priority with ready groups")
    p.add_argument("--binary",type=Path,default=ROOT/"build/convoy")
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=0)
    a=p.parse_args()
    if a.progress_order:
        a.adaptive_reads=True
    if a.out:
        for target in (a.out,a.out.with_suffix(".routes.jsonl")):
            if target.exists() or target.is_symlink():raise FileExistsError(target)
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100 or (a.min_free_percent and sys.platform!="darwin"):
        p.error("choose an appropriate disk and memory reserve")
    guard(Path(tempfile.gettempdir()),a.reserve_gib,a.min_free_percent)
    library=a.binary.resolve(strict=True).parent/'lib'/LIB.name
    convert=quantizer(library)
    rows=[]
    reference_rows=[]
    for i,case in enumerate(CASES):
        if a.case is not None and a.case!=i:continue
        guard(Path(tempfile.gettempdir()),a.reserve_gib,a.min_free_percent)
        with tempfile.TemporaryDirectory(prefix="convoy-shapes-") as folder:
            data=Path(folder)/"tiny.gguf"
            payload=make(data,case,convert)
            print(i,case.arch,case.precision,data.stat().st_size,"bytes",flush=True)
            result,reference=exercise(data,case,payload,a.f32_neon,adaptive=a.adaptive_reads,progress=a.progress_order,binary=a.binary)
            rows.append(result)
            reference_rows.append(reference)
            print("matched",rows[-1]["ranks"],"ranks,",rows[-1]["accepted"],"accepted",flush=True)
        assert not data.exists()
    if a.out:
        a.out.parent.mkdir(parents=True,exist_ok=True)
        doc=dict(source=F32.sha,engine=digest(a.binary),library=digest(library),f32_neon=a.f32_neon,
                 adaptive_reads=a.adaptive_reads,
                 oracle=digest("build/llama-batch"),prompts=len(prompts()),limit=LIMIT,cases=rows)
        if a.progress_order:doc["progress_order"]=True
        details=a.out.with_suffix(".routes.jsonl")
        if details.exists() or details.is_symlink():raise FileExistsError(details)
        with details.open("x") as out:
            for row,reference in zip(rows,reference_rows,strict=True):
                out.write(json.dumps(dict(model=row["sha256"],rows=reference),separators=(",",":"))+"\n")
        doc["routes"]=digest(details)
        doc["input_sha256"]=fingerprint(prompts())
        with a.out.open("x") as f:json.dump(doc,f,indent=2);f.write("\n")


if __name__=="__main__":main()
