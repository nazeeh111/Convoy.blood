"""Time two matched offload policies, grouped reads and tuned upstream engines.

Keep the small model and isolated Ollama store in one temporary directory.
An interrupted run can resume after deterministic regeneration and a complete
check of its append-only prefix. No input comes from outside the synthetic set.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time

from chat_workload import probe,response_ndjson,response_sse,verify_stats
from fixtures import digest
from measure import Counters,args_for,guard,result,settings
from ollama_fd import ollama
from sampling import measure_http
from swatch import HEX,examples,suite
from wire import server

ROOT=Path(__file__).resolve().parents[1]
LABEL="generated/swatch.gguf"
LIMIT=7
CONFIGS={"interleaved":"4-0-sync-b64","convoy":"4-0-sync-b64","span4":"4-0-sync-span-b64"}
ARMS={"engine":(*CONFIGS,"llama-batch"),"server":(*CONFIGS,"llama-server","ollama")}
LLAMA=("1-unified","2-unified","4-split","4-unified")
CAL={("engine","llama-batch"):LLAMA,
     ("server","llama-server"):tuple(s+"-reuse" for s in LLAMA),
     ("server","ollama"):("1","2","4")}


def need(ok,why):
    if not ok:raise ValueError(why)


def histories():
    return list(islice(examples("dev"),8)),suite()


def plan(calibration,selected=None):
    for rep in range(2 if calibration else 4):
        counts=[1,8] if calibration else list(range(1,17))
        random.Random(90217+rep).shuffle(counts)
        for n in counts:
            order=list(range(8) if calibration else range(32*rep,32*(rep+1)))
            random.Random(20807+rep*31+n).shuffle(order)
            todo=[]
            for scope,arms in ARMS.items():
                for arm in arms:
                    if calibration:
                        keys=CAL.get((scope,arm),())
                    elif arm in CONFIGS:
                        keys=[CONFIGS[arm]]
                    else:
                        keys=[selected[scope,arm]]
                    for key in keys:todo.append((scope,arm,n,key,rep,order))
            random.Random(34109+rep*137+n).shuffle(todo)
            yield from todo


def command(case,model):
    scope,arm,n,key,_,_=case
    mode="convoy" if arm=="span4" else arm
    cmd=args_for(mode,n,settings(mode,key),str(model),False,chat=True,scope=scope)
    if mode=="llama-batch":cmd[-3]=LIMIT
    if scope=="server" and mode in ("convoy","interleaved"):cmd[1]="serve"
    return mode,cmd


def select(rows):
    scores=defaultdict(list)
    for r in rows:
        scores[r["scope"],r["arm"],r["tuning"]].append(r["tasks_per_hour"])
    selected={}
    for (scope,arm),keys in CAL.items():
        def score(key):
            values=scores[scope,arm,key]
            need(len(values)==4,"calibration block missing")
            return statistics.geometric_mean(values)
        selected[scope,arm]=max(keys,key=score)
    return selected


def text(ids):
    need(0<len(ids)<LIMIT and all(t in HEX.encode() for t in ids),
         "reference does not meet the EOS and alphabet requirements")
    return bytes(ids).decode()


def expected_answers(record):
    dev,test=histories()
    need(len(record["development"])==len(dev) and len(record["reference"])==len(test),"missing answers")
    test_ids=[x["token_ids"] for x in record["reference"]]
    return [[text(ids) for ids in seq] for seq in (record["development"],test_ids)]


def stream(c,case,mode):
    started=time.perf_counter_ns()
    if mode=="llama-server":
        body=dict(model="convoy",messages=case.messages(),stream=True,max_tokens=LIMIT,
                  temperature=0,repeat_penalty=1,cache_prompt=True,stream_options=dict(include_usage=True))
        resp=c.start("/v1/chat/completions",body)
    else:
        body=dict(model="convoy",messages=case.messages(),stream=True,
                  options=dict(temperature=0,repeat_penalty=1.,num_predict=LIMIT))
        resp=c.start("/api/chat",body)
    need(resp.status==200,"HTTP failure")
    answer,first,prompt,cached,reported=(response_sse(resp) if mode=="llama-server"
                                         else response_ndjson(resp,mode))
    return dict(text=answer,tokens=len(answer.encode()),prefill=prompt,cached=cached,
                reported_eval=reported,first_ns=first-started,elapsed_ns=time.perf_counter_ns()-started)


def http(mode,cmd,n,order,cases,counters,model,sha,store):
    runner=mode=="ollama"
    service=(ollama(model,n,cmd[2],sha,store) if runner else
             server(cmd,n,service=mode=="llama-server",startup=600))
    with service as (clients,ctrl,p):
        if mode=="llama-server":
            rendered=ctrl.json("/apply-template",dict(messages=cases[0].messages()))
            need(rendered["prompt"]==cases[0].render(),"chat template mismatch")
        elif runner:probe(ctrl,mode)
        with measure_http(p,counters,runner) as observed:
            todo=iter(order[n:])
            mutex=threading.Lock()
            def begin():
                nonlocal start
                start=time.perf_counter_ns()
            start=0
            barrier=threading.Barrier(n,action=begin)
            def worker(i):
                k=order[i]
                samples=[]
                barrier.wait(timeout=120)
                while k is not None:
                    samples.append(dict(task=k,**stream(clients[i],cases[k],mode)))
                    with mutex:k=next(todo,None)
                return samples,time.perf_counter_ns()
            with ThreadPoolExecutor(max_workers=n) as pool:
                batches=list(pool.map(worker,range(n)))
            elapsed=max(t for _,t in batches)-start
            samples=[sample for batch,t in batches for sample in batch]
        stats=ctrl.json("/metrics") if mode in ("convoy","interleaved") else {}
        if stats:
            need(stats["completed"]==len(samples) and stats["accepted_tokens"]==sum(s["tokens"] for s in samples),
                 "runtime and observer disagree")
        stats.update(observed)
        stats.update(completed=len(samples),accepted_tokens=sum(s["tokens"] for s in samples),elapsed_ns=elapsed)
    if not runner:stats["peak_rss_bytes"]=p.peak_rss_bytes
    return samples,stats


def engine(mode,cmd,order,cases):
    raw=mode=="llama-batch"
    inputs=[]
    for i in order:
        prompt=cases[i].render()
        if raw:inputs.append(prompt.encode().hex())
        else:
            body=dict(model="convoy",prompt=prompt,raw=True,stream=False,
                      options=dict(temperature=0,repeat_penalty=1.,num_predict=LIMIT))
            inputs.append(json.dumps(body))
    proc=subprocess.run(list(map(str,cmd)),input="\n".join(inputs)+"\n",text=True,
                        capture_output=True,timeout=1800)
    need(proc.returncode==0,"engine error "+proc.stderr[-320:])
    stats=json.loads(proc.stderr.splitlines()[-1])
    samples=[]
    for row in map(json.loads,proc.stdout.splitlines()):
        need(1<=row["id"]<=len(order),"invalid request ID")
        if raw:
            item=row
            answer=text(item["token_ids"])
            length=len(item["token_ids"])
        else:
            item=row["body"]
            need(row["status"]==200 and item["done"] and item["done_reason"]=="stop","missing stop")
            answer=item["response"]
            length=item["eval_count"]
        samples.append(dict(task=order[row["id"]-1],text=answer,tokens=length,cached=0,reported_eval=length,
                            prefill=item["prompt_eval_count"],first_ns=item["prompt_eval_duration"],
                            elapsed_ns=item["total_duration"]))
    return samples,stats


def check(row,case,cases,answers):
    scope,arm,n,key,rep,order=case
    need([row[k] for k in ("scope","arm","agents","tuning","repeat","order")]==list(case),"changed trial")
    mode,cmd=command(case,LABEL)
    need(row["mode"]==mode and row["cmd"]==list(map(str,cmd)),"command drift")
    s=row["stats"]
    samples=row["samples"]
    need(sorted(a["task"] for a in samples)==sorted(order),"lost, duplicate or invalid task")
    need(s["completed"]==len(order) and s["accepted_tokens"]==sum(a["tokens"] for a in samples),
         "missing output")
    for a in samples:
        i=a["task"]
        need(a["text"]==answers[i] and a["tokens"]==len(answers[i]) and a["prefill"]==61,
             "wrong greedy answer or prompt")
        need(0<=a["first_ns"]<=a["elapsed_ns"] and a["elapsed_ns"]>0,"bad task times")
    need(row["correct"]==sum(a["text"]==cases[a["task"]].answer for a in samples),"wrong task score")
    verify_stats(scope,mode,n,s,samples,row["cmd"])
    if arm in CONFIGS:
        limit=4 if arm=="span4" else 1
        need(0<s["widest_read"]<=limit and s["max_dispatches_per_turn"]<=2*limit
             and s["fetches"]==s["read_batches"]+s["merged_fetches"]
             and s["fetches"]+s["hits"]==s["dispatches"]
             and s["pread_calls"]>=3*s["read_batches"]
             and s["cache_bytes"]==4*49152 and s["expert_bytes"]==s["fetches"]*49152,"bad I/O accounting")
        if n==1 or arm=="interleaved":need(s["additional_lanes"]==0,"unexpected cross-request work")
        if limit==1:need(s["eviction_assists"]==s["merged_fetches"]==0,"unexpected read grouping")
    if mode=="ollama":
        need(s["runner"]=="llamacpp" and s["version"]=="0.40.22" and s["rss_processes"]==2,"wrong runner")
    rebuilt=result(scope,mode,n,key,rep,order,s,samples,row["idle"],cmd)
    for name,x in rebuilt.items():
        if isinstance(x,float):need(math.isclose(row[name],x,rel_tol=1e-11),"different "+name)
        if x is None:need(row[name] is None,"unsupported counter invented")


def read_part(folder,tuning,cases,answers,selected=None,complete=True):
    path=folder/("tuning.jsonl" if tuning else "trials.jsonl")
    grid=list(plan(tuning,selected))
    if path.is_symlink():raise ValueError("refuse linked result")
    rows=[json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    need(len(rows)<=len(grid) and (not complete or len(rows)==len(grid)),"incomplete or extra trials")
    for row,case in zip(rows,grid):check(row,case,cases,answers)
    return path,rows,grid


def run_part(folder,tuning,cases,answers,model,sha,store,options,selected=None):
    path,rows,grid=read_part(folder,tuning,cases,answers,selected,complete=False)
    counters=Counters()
    with path.open("a") as f:
        for i,case in enumerate(grid[len(rows):],start=len(rows)+1):
            guard(folder,options.reserve_gib,options.min_free_percent)
            scope,arm,n,key,rep,order=case
            mode,cmd=command(case,model)
            background=counters.environment()
            if scope=="engine":samples,stats=engine(mode,cmd,order,cases)
            else:samples,stats=http(mode,cmd,n,order,cases,counters,model,sha,store)
            public=command(case,LABEL)[1]
            row=result(scope,mode,n,key,rep,order,stats,samples,background,public)
            row.update(arm=arm,correct=sum(s["text"]==cases[s["task"]].answer for s in samples))
            check(row,case,cases,answers)
            f.write(json.dumps(row,separators=(",",":"),allow_nan=False)+"\n")
            f.flush()
            os.fsync(f.fileno())
            rows.append(row)
            print(i,len(grid),scope,arm,n,key,round(row["tasks_per_hour"]),row["correct"],flush=True)
    return rows


def build_meta(options,reference,development):
    suffix=".dylib" if sys.platform=="darwin" else ".so"
    binaries=["build/"+name for name in ("convoy","llama-batch","llama-server-fd","ollama-fd")]
    binaries.extend("build/lib/libconvoy_"+k+suffix for k in ("native","counters"))
    sources=["bench/"+k+".py" for k in ("measure","sampling","chat_workload","wire","ollama_fd","swatch","swatch_runs")]
    sources+=["tools/train_swatch.py","tools/train_cues.py","tests/prompt_reference.py"]
    return dict(model=reference["training"]["sha256"],reference=digest(options.record),inputs=reference["inputs"],
                binaries={k:digest(k) for k in binaries},sources={k:digest(k) for k in sources},
                system=platform.system(),cpu=platform.machine(),os_version=platform.release(),
                mem_bytes=os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                device=os.getenv("CONVOY_DEVICE","disk0" if sys.platform=="darwin" else None),
                reserve_gib=options.reserve_gib,min_free_percent=options.min_free_percent,
                development=development)


def run(options):
    sys.path.insert(0,str(ROOT/"tools"))
    sys.path.insert(0,str(ROOT/"tests"))
    from train_swatch import train
    from prompt_reference import independent
    reference=json.loads(options.record.read_text())
    dev,cases=histories()
    folder=options.folder
    folder.mkdir(parents=True,exist_ok=True)
    guard(folder,options.reserve_gib,options.min_free_percent)
    guard(Path(tempfile.gettempdir()),options.reserve_gib,options.min_free_percent)
    with tempfile.TemporaryDirectory(prefix="convoy-swatch-measure-") as tmp:
        model=Path(tmp)/"swatch.gguf"
        trained=train(model,options.reserve_gib,options.min_free_percent)
        need(trained["sha256"]==reference["training"]["sha256"],"regenerated GGUF differs")
        print("regenerated the first checkpoint",trained["sha256"],flush=True)
        guard(folder,options.reserve_gib,options.min_free_percent)
        truth=independent(model,[c.render() for c in cases],64,LIMIT,256)
        need(truth==reference["reference"],"different independent routing or accepted IDs")
        print("rechecked all",len(truth),"greedy outputs and ordered ranks before calibration",flush=True)
        development=independent(model,[c.render() for c in dev],64,LIMIT,256)
        dev_ids=[q["token_ids"] for q in development]
        expected_dev,expected_test=expected_answers(dict(reference,development=dev_ids))
        meta=build_meta(options,reference,dev_ids)
        manifest=folder/"manifest.json"
        if manifest.exists():
            need(not manifest.is_symlink() and json.loads(manifest.read_text())==meta,"changed inputs")
        else:
            need(not any(folder.iterdir()),"use an empty run directory")
            with manifest.open("x") as f:
                json.dump(meta,f,indent=2)
                f.write("\n")
        store=Path(tmp)/"ollama"
        cal=run_part(folder,True,dev,expected_dev,model,trained["sha256"],store,options)
        winners=select(cal)
        run_part(folder,False,cases,expected_test,model,trained["sha256"],store,options,winners)
        need(digest(model)==trained["sha256"],"input changed")
    need(not Path(tmp).exists(),"scratch cleanup failed")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--record",type=Path,default=Path("results/swatch/recall.json"))
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=p.parse_args()
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100:p.error("bad reserve")
    run(a)
