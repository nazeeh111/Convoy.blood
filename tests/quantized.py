"""Apply the real loader and an independent GGML oracle to smaller quantized fixtures.

Only expert rows change. Comparing to the oracle for each file isolates
offloading correctness from any change to the output caused by quantization.
The variants are generated one at a time and are never published.
"""
import argparse
import json
from pathlib import Path
import random
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"bench"),str(ROOT/".local/llama.cpp/gguf-py")]
from measure import digest, INPUTS, MODEL_SHA, request
from parity import oracle,invoke,fingerprint


def quantize(path,mode):
    import gguf
    import numpy as np
    base=ROOT/"examples/cues.gguf"
    if base.stat().st_size!=1525408 or digest(base)!=MODEL_SHA:raise ValueError("expected Cues")
    source=gguf.GGUFReader(base)
    writer=gguf.GGUFWriter(path,"qwen3moe")
    for key,field in source.fields.items():
        if key.startswith("GGUF.") or key in ("general.architecture","general.file_type"):
            continue
        writer.add_key_value(key,field.contents(),field.types[0],
                             sub_type=field.types[1] if len(field.types)>1 else None)
    sizes={}
    for tensor in source.tensors:
        name=tensor.name
        data=np.array(tensor.data,copy=True)
        kind=tensor.tensor_type
        if name.endswith("_exps.weight"):
            layer=int(name.split(".")[1])
            part=("gate","up","down").index(name.split(".")[2].split("_")[1])
            target=mode
            if mode=="mixed":target=("Q4_0","Q8_0","F16")[(layer+part)%3]
            if mode=="mixed_down":target=("Q8_0" if part!=2 or layer==1 else "Q4_0")
            kind=getattr(gguf.GGMLQuantizationType,target)
            data=gguf.quantize(data,kind)
            sizes[layer]=sizes.get(layer,0)+data.nbytes//8
        writer.add_tensor(name,data,raw_dtype=kind)
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()
    if path.stat().st_size>1525408:raise ValueError("unexpected fixture size")
    return max(sizes.values())


def cases(layout):
    prompts=[cue+":" for cue,_ in INPUTS]
    random.Random(7049).shuffle(prompts)
    bodies=[json.dumps(request(p[:-1],False)) for p in prompts]
    for kind in ("F16","Q8_0","Q4_0","mixed_down","mixed"):
        with tempfile.TemporaryDirectory() as tmp:
            name=Path(tmp)/"small.gguf"
            stride=quantize(name,kind)
            reference,_=oracle(name,prompts,12,16)
            ref=fingerprint(reference)
            result=dict(layout=layout,variant=kind,sha256=digest(name),size=name.stat().st_size,
                        reference=ref,ranks=sum(len(v) for r in reference for v in r["routes"]),
                        accepted=sum(len(r["token_ids"]) for r in reference),trials=[])
            for lanes,slots,width in ((1,1,1),(16,4,4),(8,6,3)):
                args=["build/convoy","engine","--audit","--model",name,"--ctx",256,"--batch",16,
                      "--lanes",lanes,"--slots",slots,"--read-span",width,"--timeout-ms",300000]
                args.extend(["--cache-layout",layout])
                if lanes==8:args.append("--sync")
                responses,stats=invoke(args,bodies)
                compared=[]
                for i,(response,truth) in enumerate(zip(responses,reference,strict=True)):
                    body=response["body"]
                    if response["status"]!=200 or not body["done"]:raise ValueError(response)
                    if body["eval_count"]!=len(truth["token_ids"]):raise ValueError((kind,lanes,i))
                    match={k:body[k] for k in truth}
                    if match!=truth:
                        raise ValueError((kind,lanes,i,[k for k in match if match[k]!=truth[k]]))
                    compared.append(match)
                if (stats["completed"]!=len(prompts) or stats["max_turn_gap"]>lanes
                    or stats["cache_bytes"]!=slots*stride or stats["rank_outputs"]!=result["ranks"]
                    or (width>1 and not stats["merged_fetches"])):
                    raise ValueError("accounting error")
                expected_bands=3 if layout=="planes" and kind!="mixed" else 1
                if stats["cache_bands"]!=expected_bands:raise ValueError("unexpected layout")
                if width>1 and expected_bands>1 and not stats["contiguous_reads"]:
                    raise ValueError("unexercised layout")
                if expected_bands==1 and stats["contiguous_reads"]:raise ValueError("unexpected merge")
                result["trials"].append(dict(bands=expected_bands,contiguous=stats["contiguous_reads"],agents=lanes,slots=slots,span=width,match=fingerprint(compared),
                                            cache_bytes=stats["cache_bytes"],merged=stats["merged_fetches"]))
                print(kind,lanes,result["ranks"],"matched",flush=True)
            yield result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path)
    parser.add_argument("--cache-layout",choices=["slots","planes"],default="slots")
    args=parser.parse_args()
    if args.out and args.out.exists():raise FileExistsError(args.out)
    doc=dict(model=MODEL_SHA,variants=list(cases(args.cache_layout)))
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        with args.out.open("x") as f:json.dump(doc,f,indent=2);f.write("\n")
