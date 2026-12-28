"""Exact serving and memory isolation on a fresh, held-out two-choice task."""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
from itertools import combinations,islice
import json
from pathlib import Path
import sys
import tempfile
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
sys.path.insert(0,str(ROOT/"tools"))
from fixtures import digest
from measure import guard
from parity import invoke,fingerprint
from prompt_reference import independent,shape
from sharing import check_trial,diverged
from swatch import Case,examples,PAIRS,split,suite
from train_swatch import BATCH,DEV,INTERVAL,MAX_STEPS,SEED,train
from wire import server

LIMIT=7
STATS=("admitted","active_requests","completed","cancelled","failures","rejected",
       "peak_active_requests","rank_outputs","fetches","read_batches","pread_calls",
       "decode_misses","decode_shared_reads","decode_additional_lanes","accepted_tokens",
       "max_turn_gap","turn_gap_limit","max_lanes_on_miss","max_decoders_on_miss",
       "cache_bytes","expert_bytes","widest_read","owner_turns","sweep_turns")
# Named schedules. Sweep only changes the optional grouped arm.
ARMS={"solo":(1,"single",0),"serial_control":(1,"interleaved",0),
      "interleaved":(16,"interleaved",0),"single":(16,"single",0),"grouped":(16,"grouped",32)}


def inputs():
    rows=suite()
    assert len(rows)==len(set(rows))==PAIRS*4==128
    colors=set()
    for item in rows[:PAIRS]:
        colors.update((item.a,item.b))
        assert item.key=="A" and item.a!=item.b
        assert all(Case(u,v,k) in rows for u,v in [(item.a,item.b),(item.b,item.a)] for k in "AB")
    assert len(colors)==2*PAIRS and all(split(x)=="test" for x in colors)
    for i in range(0,len(rows),16):
        wave=rows[i:i+16]
        assert len({r.messages()[-1]["content"] for r in wave})==1
        assert len({r.answer for r in wave})==16
    assert all(len(q.input_ids())==61 for q in rows)
    examples_only=[dict(token_ids=list(q.answer.encode())) for q in rows]
    assert accuracy(rows,examples_only)==dict(exact=128,total=128,other_color=0,
             four_correct=32,question_changed=64,history_changed=64)
    stale=[dict(token_ids=list(q.a.encode())) for q in rows]
    assert accuracy(rows,stale)==dict(exact=64,total=128,other_color=64,
             four_correct=0,question_changed=0,history_changed=64)
    return rows


def training(log):
    steps=log["steps"]
    assert log["seed"]==SEED and steps%INTERVAL==0 and INTERVAL<=steps<=MAX_STEPS
    assert 1_500_000<=log["model_bytes"]<1_600_000 and len(bytes.fromhex(log["sha256"]))==32
    assert log["dev_examples"]==DEV and log["train_examples"]==steps*BATCH
    # Two vocab tables, final normalization, three blocks with four
    # attention matrices, norms, a router and three eight-expert banks.
    params=2*260*64+64+3*(4*64*64+2*64+2*32+8*64+3*8*64*64)
    assert log["params"]==params
    assert 0<log["train_examples"]<=38400
    digest=hashlib.sha256()
    keys=Counter()
    used=set()
    for x in islice(examples("train"),steps*BATCH):
        assert split(x.a)==split(x.b)=="train"
        keys[x.key]+=1
        used.update((x.a,x.b))
        digest.update((x.a+x.b+x.key).encode())
    assert len(used)==steps*BATCH*2 and log["train_queries"]==keys
    assert digest.hexdigest()==log["train_inputs"]
    dev={v for r in islice(examples("dev"),DEV) for v in (r.a,r.b)}
    assert len(dev)==DEV*2 and all(split(x)=="dev" for x in dev)
    assert not dev&used
    passes=0
    for i,r in zip(range(INTERVAL,steps+1,INTERVAL),log["history"],strict=True):
        assert r["step"]==i and 0<=r["dev_exact"]<=DEV
        wrong=DEV-r["dev_exact"]
        assert wrong<=r["dev_token_errors"]<=7*wrong
        passes=passes+1 if not wrong else 0
        if passes>=3:assert i==steps
    assert passes==3 or steps==MAX_STEPS


def text(ids):
    # The fixture vocabulary has one byte per basic token, two suppressed
    # special tokens in addition to EOS and a single merge.
    return b"".join(bytes([v]) if v<256 else b"zz" if v==259 else b"" for v in ids).decode(errors="replace")


def accuracy(cases,ref):
    scored={c:r["token_ids"] for c,r in zip(cases,ref,strict=True)}
    good={c for c,ids in scored.items() if ids==list(c.answer.encode())}
    wrong_key=sum(ids==list((c.b if c.key=="A" else c.a).encode()) for c,ids in scored.items())
    both=key_changes=swaps=0
    for c in cases[:PAIRS]:
        a,b=c.a,c.b
        probes=[Case(u,v,k) for u,v in ((a,b),(b,a)) for k in "AB"]
        both+=all(x in good for x in probes)
        for x,y in ((0,1),(2,3)):
            key_changes+=scored[probes[x]]!=scored[probes[y]]
        for x,y in ((0,2),(1,3)):
            swaps+=scored[probes[x]]!=scored[probes[y]]
    return dict(exact=len(good),total=len(cases),other_color=wrong_key,
                four_correct=both,question_changed=key_changes,history_changed=swaps)


def command(model,policy,kind):
    n,profile,slack=ARMS[policy]
    cmd=["build/convoy",kind,"--model",str(model),"--mode","interleaved" if profile=="interleaved" else "convoy",
         "--lanes",str(n),"--slots","4","--ctx","128","--batch","64","--window-us","100",
         "--timeout-ms","600000","--chat-template","model","--sweep-turns",str(slack)]
    if kind=="engine":cmd+=["--chat","--audit"]
    if profile=="grouped":cmd+=["--read-span","4","--cache-layout","planes"]
    return cmd


def body(item,raw):
    request=dict(model="convoy",stream=False,options=dict(num_predict=LIMIT,temperature=0))
    if raw:request.update(raw=True,prompt=item.render())
    else:request.update(messages=item.messages())
    return request


def summarize(stats):
    return {k:stats[k] for k in STATS}


def engine(model,policy,cases,ref):
    inputs=[json.dumps(body(q,False)) for q in cases]
    rows,m=invoke(command(model,policy,"engine"),inputs)
    by_key=defaultdict(list)
    actual=[]
    for i,(q,expected) in enumerate(zip(rows,ref,strict=True)):
        v=q["body"]
        assert q["status"]==200 and v["done"] and v["message"]["role"]=="assistant"
        assert v["message"]["content"]==text(expected["token_ids"])
        assert v["done_reason"]==("length" if len(expected["token_ids"])==LIMIT else "stop")
        observed={k:v[k] for k in expected}
        assert observed==expected,(policy,i,"independent route or token mismatch")
        actual.append(observed)
        for event in v["shared_reads"]:
            ix=tuple(event[k] for k in ("fetch","batch","width","layer","expert"))
            by_key[ix].append([i,event["step"],event["rank"]])
    events=[dict(fetch=f,batch=b,width=w,layer=l,expert=e,readers=consumers)
            for (f,b,w,l,e),consumers in sorted(by_key.items())]
    return dict(match=fingerprint(actual),metrics=summarize(m),events=events)


def http(model,cases,ref):
    results=[]
    with server(command(model,"grouped","serve"),16,startup=600) as (clients,ctrl,_):
        with ThreadPoolExecutor(max_workers=16) as pool:
            for start in range(0,len(cases),16):
                # Each client sees both APIs for every history. Avoid a
                # systematic advantage for the first request on a channel.
                for repeat in range(2):
                    barrier=threading.Barrier(16)
                    def run(i):
                        idx=start+i
                        raw=bool((i+repeat+start//16)%2)
                        req=body(cases[idx],raw)
                        req["stream"]=True
                        endpoint="generate" if raw else "chat"
                        barrier.wait(timeout=300)
                        reply=clients[i].start("/api/"+endpoint,req)
                        assert reply.status==200 and reply.getheader("Content-Type").startswith("application/x-ndjson")
                        parts=[json.loads(line) for line in reply]
                        assert parts[-1]["done"] and sum(x["done"] for x in parts)==1
                        assert all(not {"error","token_ids","shared_reads","routes"}&x.keys() for x in parts)
                        if not raw:assert all(x["message"]["role"]=="assistant" for x in parts)
                        value="".join(x["response"] if raw else x["message"]["content"] for x in parts)
                        final=parts[-1]
                        target=ref[idx]
                        assert value==text(target["token_ids"]) and final["eval_count"]==len(target["token_ids"])
                        assert final["prompt_eval_count"]==target["prompt_eval_count"]
                        assert final["done_reason"]==("length" if len(target["token_ids"])==LIMIT else "stop")
                        return [idx,endpoint,value,final["eval_count"]]
                    results.extend(pool.map(run,range(16)))
        m=ctrl.json("/metrics")
    return dict(transport="inherited",results=results,metrics=summarize(m))


def counters(m,n,slack,ref,repeats=1):
    assert set(m)==set(STATS)
    assert m["admitted"]==m["completed"]==repeats*len(ref)
    assert m["active_requests"]==m["cancelled"]==m["failures"]==m["rejected"]==0
    assert m["accepted_tokens"]==repeats*sum(len(r["token_ids"]) for r in ref)
    assert m["rank_outputs"]==repeats*sum(len(row) for r in ref for row in r["routes"])
    assert 0<m["max_turn_gap"]<=m["turn_gap_limit"]==n+slack
    assert m["sweep_turns"]==slack
    assert 0<m["max_decoders_on_miss"]<=m["max_lanes_on_miss"]<=m["peak_active_requests"]<=n
    assert m["cache_bytes"]==4*49152 and m["expert_bytes"]==49152*m["fetches"]
    assert 0<m["read_batches"]<=m["fetches"]<=m["widest_read"]*m["read_batches"]
    assert m["widest_read"]<=(4 if slack else 1)


def all_lane_meetings(events,ref,cases):
    """Stronger than finding one diverged pair at a load.

    The common-width check discards digits beyond the shortest prefix.
    This is stricter than comparing each pair up to its own shorter prefix.
    """
    full=pairs=common=both=0
    for event in events:
        members=event["readers"]
        if len(members)!=16:continue
        full+=1
        if len({cases[i].key for i,step,rank in members})!=1:continue
        if len({cases[i].answer for i,step,rank in members})!=16:continue
        if not all(step<len(ref[i]["token_ids"]) for i,step,rank in members):continue
        prefixes=[ref[i]["token_ids"][:step] for i,step,rank in members]
        if not all(diverged(a,b) for a,b in combinations(prefixes,2)):continue
        pairs+=1
        width=min(map(len,prefixes))
        if len({tuple(p[:width]) for p in prefixes})==16:
            common+=1
            both+=len({k for i,step,k in members})==2
    return dict(full=full,pairwise=pairs,shortest_prefix=common,both_ranks=both)


def evidence(doc):
    training(doc["training"])
    cases=inputs()
    ref=doc["reference"]
    assert doc["inputs"]==fingerprint(cases)
    assert set(doc["engine"])==set(ARMS)
    for case,r in zip(cases,ref,strict=True):
        assert shape(case.render(),r,64,LIMIT)==0
    score=accuracy(cases,ref)
    assert score==doc["accuracy"]
    print("model",score,flush=True)
    for arm,(n,profile,slack) in ARMS.items():
        trial=doc["engine"][arm]
        assert trial["match"]==fingerprint(ref)
        m=trial["metrics"]
        counters(m,n,slack,ref)
        # Solo runs use the no-sharing checks even with grouping allowed.
        summary=check_trial(ref,profile if n>1 else "interleaved",trial,slack)
        same_question=0
        for event in trial["events"]:
            assert len(event["readers"])<=m["max_decoders_on_miss"]<=n
            for i,step,rank in event["readers"]:
                assert step<LIMIT
            same_question+=any(cases[i].key==cases[j].key and cases[i].answer!=cases[j].answer
                               and diverged(ref[i]["token_ids"][:a],ref[j]["token_ids"][:b])
                               for (i,a,_),(j,b,_) in combinations(event["readers"],2))
        if n>1 and arm!="interleaved":assert same_question>0
        print(arm,m["rank_outputs"],"ranks",m["fetches"],"loads",summary["shared"],"shared",
              summary["diverged"],"diverged",same_question,"same final question and different target",flush=True)
    all_lanes=all_lane_meetings(doc["engine"]["grouped"]["events"],ref,cases)
    print("grouped events with 16 consumers",all_lanes,flush=True)
    h=doc["http"]
    assert h["transport"]=="inherited"
    counters(h["metrics"],16,32,ref,2)
    seen=set()
    for i,endpoint,value,tokens in h["results"]:
        assert (i,endpoint) not in seen
        seen.add((i,endpoint))
        assert text(ref[i]["token_ids"])==value and len(ref[i]["token_ids"])==tokens
    assert seen=={(i,k) for i in range(len(ref)) for k in ("chat","generate")}
    print("runtime matched",len(ref),"independent outputs per engine arm and",len(seen),"streaming answers")


def live(reserve,memory):
    cases=inputs()
    guard(Path(tempfile.gettempdir()),reserve,memory)
    with tempfile.TemporaryDirectory(prefix="convoy-swatch-") as scratch:
        model=Path(scratch)/"swatch.gguf"
        receipt=train(model,reserve,memory)
        training(receipt)
        print("trained",receipt["sha256"],"in",receipt["steps"],"steps",flush=True)
        guard(model.parent,reserve,memory)
        reference=independent(model,[c.render() for c in cases],64,LIMIT,128)
        score=accuracy(cases,reference)
        print("first held-out score",score,flush=True)
        arms={}
        for policy in ARMS:
            guard(model.parent,reserve,memory)
            arms[policy]=engine(model,policy,cases,reference)
            print("independent parity",policy,arms[policy]["metrics"]["rank_outputs"],flush=True)
        guard(model.parent,reserve,memory)
        streamed=http(model,cases,reference)
        assert digest(model)==receipt["sha256"]
    assert not Path(scratch).exists()
    library="build/lib/libconvoy_native."+("dylib" if sys.platform=="darwin" else "so")
    return dict(training=receipt,inputs=fingerprint(cases),oracle=digest("build/llama-batch"),
                binary=digest("build/convoy"),library=digest(library),reference=reference,
                accuracy=score,engine=arms,http=streamed)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--check",type=Path)
    mode.add_argument("--out",type=Path)
    mode.add_argument("--inputs-only",action="store_true")
    parser.add_argument("--reserve-gib",type=int,default=40)
    parser.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    a=parser.parse_args()
    if a.inputs_only:
        print(len(inputs()),"held-out histories with 64 reserved colors")
        raise SystemExit
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100:parser.error("invalid resource reserve")
    if a.out and (a.out.exists() or a.out.is_symlink()):parser.error("choose a fresh destination")
    doc=json.loads(a.check.read_text()) if a.check else live(a.reserve_gib,a.min_free_percent)
    evidence(doc)
    if a.out:
        with a.out.open("x") as f:
            json.dump(doc,f,separators=(",",":"))
            f.write("\n")
