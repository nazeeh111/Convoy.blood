"""Check the timed color task without importing the benchmark or its report."""
from collections import Counter,defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from swatch import examples,suite

ARMS={"engine":["interleaved","convoy","span4","llama-batch"],
      "server":["interleaved","convoy","span4","llama-server","ollama"]}


def same(actual,expected):
    assert math.isclose(float(actual),expected,abs_tol=1e-10,rel_tol=1e-10)


def lines(path):
    with path.open() as f:
        return [json.loads(row) for row in f]


def check(folder,proof):
    doc=json.loads(proof.read_text())
    manifest=json.loads((folder/"manifest.json").read_text())
    assert hashlib.sha256(proof.read_bytes()).hexdigest()==manifest["reference"]
    assert manifest["model"]==doc["training"]["sha256"]
    assert manifest["binaries"]["build/llama-batch"]==doc["oracle"]
    assert manifest["binaries"]["build/convoy"]==doc["binary"]
    assert manifest["binaries"]["build/lib/libconvoy_native.dylib"]==doc["library"]
    assert manifest["mem_bytes"]==32*2**30 and manifest["cpu"]=="arm64"
    assert manifest["reserve_gib"]==40 and manifest["min_free_percent"]==16
    histories=suite()
    rng=examples("dev")
    dev=[next(rng) for _ in range(8)]
    eval_ids=[q["token_ids"] for q in doc["reference"]]
    counters=Counter()
    trials={}
    times=defaultdict(lambda:defaultdict(dict))
    orders={}
    for stage,path in (("dev","tuning.jsonl"),("test","trials.jsonl")):
        values=lines(folder/path)
        assert len(values)==(44 if stage=="dev" else 576)
        prompts=dev if stage=="dev" else histories
        tokens=manifest["development"] if stage=="dev" else eval_ids
        assert len(tokens)==len(prompts)
        for row in values:
            n,scope,mode,rep,arm=(row[k] for k in ("agents","scope","mode","repeat","arm"))
            assert arm in ARMS[scope] and 1<=n<=16
            assert mode==("convoy" if arm=="span4" else arm)
            if stage=="dev":
                assert n in (1,8) and rep in (0,1)
                assert mode in ("llama-batch","llama-server","ollama")
                block=times[scope,mode][row["tuning"]]
                assert (n,rep) not in block
                block[n,rep]=row["stats"]["elapsed_ns"]
                ids=range(8)
            else:
                assert 0<=rep<=3
                ids=range(32*rep,32*(rep+1))
                assert (scope,arm,n,rep) not in trials
                trials[scope,arm,n,rep]=row
            assert sorted(row["order"])==list(ids)
            assert orders.setdefault((stage,n,rep),row["order"])==row["order"]
            assert all(not s.startswith("/") for s in row["cmd"])
            assert "generated/swatch.gguf" in row["cmd"]
            samples=row["samples"]
            assert sorted(x["task"] for x in samples)==list(ids)
            correct=0
            for sample in samples:
                i=sample["task"]
                answer=bytes(tokens[i]).decode()
                assert sample["text"]==answer and sample["tokens"]==len(tokens[i])
                assert 0<=sample["first_ns"]<=sample["elapsed_ns"] and sample["elapsed_ns"]>0
                assert sample["prefill"]==len(prompts[i].input_ids())==61
                assert sample["reported_eval"]==len(answer)+int(mode in ("llama-server","ollama"))
                assert 0<=sample["cached"]<61
                if mode not in ("llama-server","ollama"):assert sample["cached"]==0
                correct+=answer==prompts[i].answer
            assert correct==row["correct"]
            stats=row["stats"]
            assert stats["completed"]==len(samples)==len(ids)
            assert stats["accepted_tokens"]==sum(s["tokens"] for s in samples)
            assert not any(stats.get(k,0) for k in ("cancelled","rejected","failures"))
            same(row["tasks_per_hour"],3.6e12*len(samples)/stats["elapsed_ns"])
            if arm in ("convoy","interleaved","span4"):
                assert stats["rank_outputs"]==246*len(samples)+6*stats["accepted_tokens"]
                assert 0<stats["max_turn_gap"]<=stats["turn_gap_limit"]==n
                assert stats["cache_bytes"]==196608 and stats["expert_bytes"]==stats["fetches"]*49152
                assert stats["read_batches"]<=stats["fetches"]<=stats["read_batches"]*4
                if arm!="span4":assert stats["read_batches"]==stats["fetches"]==stats["owner_turns"]-stats["hits"]
                if arm=="interleaved" or n==1:assert stats["decode_shared_reads"]==0
                assert 0<stats["max_decoders_on_miss"]<=stats["peak_active_requests"]<=n
            counters[stage]+=len(samples)
    assert counters=={"dev":352,"test":18432}
    assert {k:len(v) for k,v in times.items()}=={("engine","llama-batch"):4,("server","ollama"):3,("server","llama-server"):4}
    winners={}
    for key,configs in times.items():
        assert all(set(x)=={(1,0),(1,1),(8,0),(8,1)} for x in configs.values())
        winners[key]=min(configs,key=lambda k:math.prod(configs[k].values()))
    untouched=set(winners)
    with (folder/"calibration.csv").open() as f:
        for r in csv.DictReader(f):
            arm=(r["scope"],r["arm"])
            untouched.remove(arm)
            assert r["selected"]==winners[arm]
            entries=times[arm]
            assert int(r["candidates"])==len(entries)
            products=sorted(math.prod(block.values()) for block in entries.values())
            same(r["lead"],(products[1]/products[0])**.25-1)
            unchanged=0
            for n in (1,8):
                for j in range(2):
                    chosen=min(entries,key=lambda k:math.prod(t for p,t in entries[k].items() if p!=(n,j)))
                    unchanged+=int(chosen==winners[arm])
                    assert r[f"drop_{n}_{j+1}"]==chosen
            assert unchanged==int(r["unchanged"])
    assert not untouched
    for (scope,arm,n,rep),r in trials.items():
        if (scope,arm) in winners:assert r["tuning"]==winners[scope,arm]
        if arm!="convoy":continue
        control=trials[scope,"interleaved",n,rep]["cmd"].copy()
        control[control.index("--mode")+1]="convoy"
        assert control==r["cmd"]
        assert control[control.index("--batch")+1]=="64" and "--sync" in control
        assert control[control.index("--window-us")+1]=="0"
        grouped=trials[scope,"span4",n,rep]["cmd"].copy()
        j=grouped.index("--read-span")
        assert grouped[j+1]=="4"
        del grouped[j:j+2]
        assert grouped==control

    summaries={}
    for scope,arms in ARMS.items():
        expected={(arm,n) for arm in arms for n in range(1,17)}
        with (folder/(scope+".csv")).open() as f:
            for row in csv.DictReader(f):
                arm,n=row["mode"],int(row["agents"])
                expected.remove((arm,n))
                runs=[trials[scope,arm,n,i] for i in range(4)]
                stats=[r["stats"] for r in runs]
                samples=[x for r in runs for x in r["samples"]]
                assert int(row["completed"])==len(samples)==128
                assert int(row["correct"])==sum(r["correct"] for r in runs)==doc["accuracy"]["exact"]
                accepted=sum(len(x) for x in eval_ids)
                assert int(row["accepted_tokens"])==accepted
                assert int(row["prompt_tokens"])==128*61
                assert int(row["cached_prompt_tokens"])==sum(s["cached"] for s in samples)
                dt=sum(s["elapsed_ns"] for s in stats)
                same(row["tasks_per_hour"],128*3.6e12/dt)
                same(row["correct_per_hour"],int(row["correct"])*3.6e12/dt)
                same(row["p95_ms"],sorted(s["elapsed_ns"] for s in samples)[121]/1e6)
                same(row["p95_first_ms"],sorted(s["first_ns"] for s in samples)[121]/1e6)
                same(row["peak_mib"],max(s["peak_rss_bytes"] for s in stats)/2**20)
                for col,field in (("device_read_ops_per_token","device_read_ops"),
                                  ("device_read_bytes_per_token","device_read_bytes"),
                                  ("process_disk_bytes_per_token","process_disk_read_bytes")):
                    assert all(s[field]>=0 for s in stats)
                    same(row[col],sum(s[field] for s in stats)/accepted)
                for col in ("fetches","read_batches","owner_turns"):
                    if arm in ("convoy","interleaved","span4"):same(row[col],sum(s[col] for s in stats))
                    else:assert row[col]==""
                summaries[scope,arm,n]=row
        assert not expected
    # Reconstruct private work directly from the independent route tensors.
    # A private operation only needs one dispatch per distinct expert.
    uses=sum(len(Counter(ids)) for v in doc["reference"] for ids in v["routes"])
    remaining={(s,n,a) for s in ARMS for n in range(1,17) for a in ("convoy","span4")}
    with (folder/"balance.csv").open() as f:
        for row in csv.DictReader(f):
            s,n,a=row["scope"],int(row["agents"]),row["candidate"]
            remaining.remove((s,n,a))
            def tally(arm,key):
                return sum(trials[s,arm,n,i]["stats"][key] for i in range(4))
            def control(key):return tally("interleaved",key)
            def candidate(key):return tally(a,key)
            assert uses==int(row["private_uses"])==control("dispatches")
            assert int(row["control_hits"])==control("hits")==uses-control("fetches")
            assert int(row["control_loads"])==control("fetches")
            assert int(row["hits"])==candidate("hits")
            assert int(row["loads"])==candidate("fetches")
            dispatches=candidate("hits")+candidate("fetches")
            assert dispatches==int(row["dispatches"])==candidate("dispatches")
            assert uses-dispatches==int(row["saved_dispatches"])==candidate("additional_lanes")
            assert int(row["fewer_hits"])==control("hits")-candidate("hits")
            assert int(row["saved_loads"])==control("fetches")-candidate("fetches")
            assert int(row["saved_loads"])==int(row["saved_dispatches"])-int(row["fewer_hits"])
            assert int(row["saved_read_batches"])==control("read_batches")-candidate("read_batches")
            if n==1 and a=="convoy":
                assert int(row["saved_loads"])==int(row["saved_dispatches"])==0
    assert not remaining
    expected_pairs={(s,x,y,n) for s,arms in ARMS.items() for n in range(1,17)
                    for x in ("convoy","span4") for y in arms if x!=y and y!="span4"}
    count=0
    pairs=set()
    with (folder/"comparisons.csv").open() as f:
        for row in csv.DictReader(f):
            key=(row["scope"],row["candidate"],row["control"],int(row["agents"]))
            assert key not in pairs
            pairs.add(key)
            scope,candidate,base,n=key
            a,b=(summaries[scope,m,n] for m in (candidate,base))
            for src,col in (("tasks_per_hour","rate_change"),("p95_ms","p95_change"),
                            ("fetches","fetch_change"),("read_batches","range_change"),("owner_turns","owner_turn_change")):
                if not b[src]:assert row[col]==""
                else:same(row[col],float(a[src])/float(b[src])-1)
            won=sum(trials[scope,candidate,n,j]["stats"]["elapsed_ns"]<trials[scope,base,n,j]["stats"]["elapsed_ns"]
                    for j in range(4))
            assert int(row["faster_blocks"])==won
            def duration(what,skip):
                values=[trials[scope,what,n,i]["stats"]["elapsed_ns"] for i in range(4)]
                return sum(values)-values[skip]
            rates=[duration(base,j)/duration(candidate,j)-1 for j in range(4)]
            same(row["omit_one_min_rate_change"],min(rates))
            same(row["omit_one_max_rate_change"],max(rates))
            count+=1
    assert pairs==expected_pairs and count==192
    print(len(trials),"Swatch trials,",len(summaries),"cells,",counters["test"],"answers,",counters["dev"],"calibration outputs")


if __name__=="__main__":
    folder=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"results/swatch/performance"
    check(folder,ROOT/"results/swatch/recall.json")
