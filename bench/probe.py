"""Local three-pass sharing check with no model copy or retained request log."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys

from capacity import PROMPTS
from measure import INPUTS,guard
from read_audit import AuditError,check_routes,group,require,verify

ROOT=Path(__file__).resolve().parents[1]
IDENTITY=("prompt_eval_count","eval_count","token_ids","routes","layers","response","done_reason")
COUNTERS=("completed","accepted_tokens","rank_outputs","peak_rss_bytes","cache_bytes","dispatches",
          "fetches","hits","expert_bytes","read_batches","pread_calls","decode_misses","decode_shared_reads",
          "max_decoders_on_miss","additional_lanes","max_turn_gap","turn_gap_limit","neon_vectors")


def prompts(options,stream):
    n=options.agents
    if options.workload=="sample":return PROMPTS[:n]
    if options.workload=="cues":return [q+":" for q,_ in INPUTS[:n]]
    data=[]
    for _ in range(n):
        raw=stream.readline(8193)
        require(raw and len(raw)<=8192,"expected one short prompt object per agent")
        record=json.loads(raw)
        require(type(record) is dict and set(record)=={"prompt"} and type(record["prompt"]) is str,
                "expected JSON objects with just the prompt field")
        value=record["prompt"]
        require(value.strip() and "\x00" not in value,"empty or invalid prompt")
        data.append(value)
    require(not stream.read(1),"too many input lines")
    require(len(set(data))==n,"use distinct prompts")
    return data


def identity(path):
    s=path.stat()
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns


def invoke(argv,payload,timeout):
    # Child output contains raw generations and ordered IDs. Never forward
    # stdout, stderr or failing command lines in a parent diagnostic.
    run=subprocess.run(argv,input=payload,capture_output=True,timeout=timeout)
    require(run.returncode==0,"child failed, inspect model limits, context and deadlines separately")
    return run.stdout,run.stderr


def run(options,texts):
    model=options.model.resolve(strict=True)
    require(model.is_file(),"expected a regular GGUF")
    original=identity(model)
    n=options.agents
    settings=["--model",str(model),"--ctx",str(options.ctx),"--slots",str(options.slots),
              "--cache-mib",str(options.cache_mib),"--batch",str(options.batch),"--sync","--window-us","0",
              "--timeout-ms",str(options.timeout_ms)]
    if options.kv_mib:settings+=["--kv-mib",str(options.kv_mib)]
    sharing=["--read-span",str(options.read_span),"--sweep-turns",str(options.sweep_turns)]
    if options.f32_neon:sharing.append("--f32-neon")
    binary=str(ROOT/"convoy")
    guard(ROOT,0,options.min_free_percent)
    plan=json.loads(invoke([binary,"inspect",*settings,"--lanes",str(n),*sharing],b"",180)[0])
    require(plan["within_limits"] and plan["file_bytes"]==original[2],"preflight failed")
    layers,top,experts=(plan[k] for k in ("layers","top_k","experts"))
    # Account for JSON integers in memory before accepting a large audit.
    require(n*options.ctx*layers*top<=options.max_ranks,
            "audit rank budget exceeded, lower agents or context or adjust --max-ranks")
    payload=b"".join((json.dumps(dict(model="convoy",raw=True,stream=False,prompt=t,
                    options=dict(temperature=0,repeat_penalty=1,num_predict=options.predict)))+"\n").encode()
                    for t in texts)
    reference=None
    result={}
    for label,mode,lanes,flags in (("solo","interleaved",1,[]),("interleaved","interleaved",n,[]),
                                    ("convoy","convoy",n,sharing)):
        guard(ROOT,0,options.min_free_percent)
        require(identity(model)==original,"model changed before evaluation")
        args=[binary,"engine",*settings,"--mode",mode,"--lanes",str(lanes),"--audit",*flags]
        output,diagnostics=invoke(args,payload,180+n*options.timeout_ms/1000)
        require(identity(model)==original,"model changed during evaluation")
        records=sorted((json.loads(line) for line in output.splitlines()),key=lambda r:r["id"])
        del output
        require([r["id"] for r in records]==list(range(1,n+1)),"missing or duplicated reply")
        stats=json.loads(diagnostics.splitlines()[-1])
        del diagnostics
        slack=options.sweep_turns if label=="convoy" else 0
        require(stats["turn_gap_limit"]==lanes+slack and stats["mode"]==mode and
                not any(stats[k] for k in ("failures","rejected","cancelled","active_requests","pending_ranks")),
                "service failed or work remains")
        bodies=[]
        for i,r in enumerate(records):
            q=r["body"]
            require(r["status"]==200 and q["done"] and q["done_reason"] in ("length","stop"),
                    "incomplete reply")
            require(q["eval_count"]==len(q["token_ids"])<=options.predict,"token count mismatch")
            check_routes(q,options.batch,layers,experts,top)
            if reference is not None:
                require(all(q[k]==reference[i][k] for k in IDENTITY),"different greedy result or ordered route")
            if options.workload=="cues":
                require(q["response"]==INPUTS[i][1][:options.predict],"incorrect Cues answer")
            bodies.append(q)
        if reference is None:reference=bodies
        counters={k:stats[k] for k in COUNTERS}
        events=group(bodies)
        audit=verify(reference,stats,events,lanes=lanes,layers=layers,experts=experts,top=top,
                     batch=options.batch,span=plan["effective_span"] if label=="convoy" else 1,slack=slack)
        if label!="convoy":require(not events and stats["additional_lanes"]==0,"control shared work")
        else:require(stats["f32_neon"]==options.f32_neon,"wrong kernel selection")
        result[label]=dict(**counters,**audit)
        del records,bodies,events
    i,c=result["interleaved"],result["convoy"]
    fewer=i["hits"]-c["hits"]
    saved=i["fetches"]-c["fetches"]
    require(saved==c["additional_lanes"]-fewer,"unexplained fetch difference")
    return dict(agents=n,reference="serial offloaded greedy",same_tokens_and_routes=True,
                sharing_after_divergence=c["diverged"]>0,eliminated_dispatches=c["additional_lanes"],
                fewer_hits=fewer,saved_loads=saved,**result)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",type=Path,required=True)
    p.add_argument("--workload",choices=("sample","cues","stdin"),default="sample")
    p.add_argument("--agents",type=int,choices=range(2,17),default=4)
    p.add_argument("--slots",type=int,default=4)
    p.add_argument("--cache-mib",type=int,default=256)
    p.add_argument("--kv-mib",type=int,default=256)
    p.add_argument("--ctx",type=int,default=256)
    p.add_argument("--batch",type=int,default=16)
    p.add_argument("--predict",type=int,default=8)
    p.add_argument("--timeout-ms",type=int,default=300000)
    p.add_argument("--read-span",type=int,default=1)
    p.add_argument("--sweep-turns",type=int,default=0)
    p.add_argument("--max-ranks",type=int,default=2**21)
    p.add_argument("--f32-neon",action="store_true")
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    options=p.parse_args()
    if not 1<=options.predict<=64 or not 32<=options.ctx<=4096 or not 1<=options.batch<=64:
        p.error("choose 1 to 64 generated tokens, a 32 to 4096 context and a batch of 1 to 64")
    if not 0<=options.min_free_percent<=100 or (options.min_free_percent and sys.platform!="darwin"):
        p.error("the free memory percentage guard requires Darwin")
    try:
        summary=run(options,prompts(options,sys.stdin.buffer))
    except AuditError as exc:
        raise SystemExit("Probe failed. "+str(exc)) from None
    except (OSError,ValueError,KeyError,TypeError,IndexError,OverflowError,RecursionError,subprocess.SubprocessError):
        # Never echo JSON, model paths or the child's command line.
        raise SystemExit("Probe failed. Check model, input records and resource limits.") from None
    print(json.dumps(summary,indent=2))


if __name__=="__main__":main()
