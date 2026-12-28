"""Apply the real loader and an independent GGML oracle to smaller quantized fixtures.

Only expert rows change. Comparing to the oracle for each file isolates
offloading correctness from any change to the output caused by quantization.
The variants are generated one at a time and are never published.
"""
import argparse
import scheduling
import json
from pathlib import Path
import random
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from fixtures import quantize
from measure import digest, INPUTS, MODEL_SHA, request
from parity import oracle,invoke,fingerprint


def cases(layout,sweep=0):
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
                args.extend(["--cache-layout",layout,*scheduling.flags(sweep)])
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
                scheduling.verify(stats,lanes,sweep)
                if (stats["completed"]!=len(prompts)
                    or stats["cache_bytes"]!=slots*stride or stats["rank_outputs"]!=result["ranks"]
                    or (width>1 and not stats["merged_fetches"])):
                    raise ValueError("accounting error")
                expected_bands=3 if layout=="planes" and kind!="mixed" else 1
                if stats["cache_bands"]!=expected_bands:raise ValueError("unexpected layout")
                if width>1 and expected_bands>1 and not stats["contiguous_reads"]:
                    raise ValueError("unexercised layout")
                if expected_bands==1 and stats["contiguous_reads"]:raise ValueError("unexpected merge")
                result["trials"].append(dict(bands=expected_bands,contiguous=stats["contiguous_reads"],agents=lanes,slots=slots,span=width,match=fingerprint(compared),
                                            max_turn_gap=stats["max_turn_gap"],cache_bytes=stats["cache_bytes"],merged=stats["merged_fetches"]))
                print(kind,lanes,result["ranks"],"matched",flush=True)
            yield result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path)
    parser.add_argument("--cache-layout",choices=["slots","planes"],default="slots")
    scheduling.options(parser)
    args=parser.parse_args()
    if args.out and args.out.exists():raise FileExistsError(args.out)
    doc=dict(model=MODEL_SHA,sweep_turns=args.sweep_turns,variants=list(cases(args.cache_layout,args.sweep_turns)))
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        with args.out.open("x") as f:json.dump(doc,f,indent=2);f.write("\n")
