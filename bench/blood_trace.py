"""Drive the shipped Blood binary using only router IDs and a symbolic Host.

No model inference, disk timing or sockets. The temporary Host checks every
rank and source address. An independent Python replay supplies the expected
stream of reads, destinations and dispatch boundaries.
"""
from __future__ import annotations

import argparse
from collections import Counter
import contextlib
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile

import checkpoint
from fixtures import digest
from measure import guard
from replay import INPUTS,selections
from sweep_replay import COSTS,pack,simulate

ROOT=Path(__file__).resolve().parents[1]
POLICIES={"interleaved":(1,0),"cyclic":(4,0),"sweep":(4,32)}
METRICS={"tokens":"accepted_tokens","ranks":"rank_outputs","fetches":"fetches","ranges":"read_batches",
         "hits":"hits","assists":"eviction_assists","shared_misses":"decode_shared_reads","turns":"owner_turns",
         "forced":"urgent_turns","max_turn_gap":"max_turn_gap","elapsed_units":"elapsed_ns"}
FIELDS="elapsed_units max_first_wait slowest_units sum_completion_units calls interrupts short_reads".split()


def need(condition,message):
    if not condition:raise ValueError(message)


def sha(data):return hashlib.sha256(data).hexdigest()


@contextlib.contextmanager
def test_engine(o):
    """Compile a test double in fresh scratch. Never replace a checkout library."""
    root=Path(tempfile.gettempdir())
    guard(root,o.reserve_gib,o.min_free_percent)
    binary=Path(o.binary).resolve(strict=True) if o.binary else ROOT/"build/convoy"
    info=binary.stat()
    need(binary.is_file() and not binary.is_symlink() and os.access(binary,os.X_OK)
         and 0<info.st_size<8<<20,"build the ordinary project executable first")
    expected=digest(binary)
    with tempfile.TemporaryDirectory(prefix="convoy-trace-") as d:
        base=Path(d)
        libs=base/"lib"
        libs.mkdir()
        exe=base/"blood-controller"
        shutil.copyfile(binary,exe)
        exe.chmod(0o700)
        mac=sys.platform=="darwin"
        target=libs/("libconvoy_native.dylib" if mac else "libconvoy_native.so")
        cmd=[o.cxx,"-std=c++17","-O2","-fPIC","-Wall","-Wextra","-Werror",
             "-dynamiclib" if mac else "-shared",ROOT/"bench/trace_host.cpp","-o",target]
        subprocess.run(cmd,cwd=base,check=True,timeout=300,env=dict(os.environ,TMPDIR=d))
        need(digest(exe)==expected and 0<target.stat().st_size<4<<20,"changed test controller or host")
        env={"HOME":d,"TMPDIR":d,"LANG":"C","PATH":"/usr/bin:/bin"}
        # The production macOS executable already searches @loader_path/lib.
        if not mac:env["LD_LIBRARY_PATH"]=str(libs)
        yield exe,env
        need(digest(binary)==expected==digest(exe),"controller changed during audit")
    need(not base.exists(),"test host cleanup failed")


def payload(group,layers,experts,cost,fault):
    n=len(group)
    steps,left=divmod(len(group[0]),layers)
    top=len(group[0][0])
    need(not left and 1<=steps<=64 and 1<=layers<=64 and 1<=n<=16 and 1<=top<=16
         and top<=experts<=256 and fault in range(6),"invalid trace dimensions")
    header=struct.pack("<4s10H",b"BRT1",n,layers,experts,top,steps,*cost,fault)
    body=bytearray()
    for seq in group:
        need(len(seq)==steps*layers,"different sequence sizes")
        for row in seq:
            need(len(row)==len(set(row))==top and min(row)>=0 and max(row)<experts,"invalid expert rank")
            body.extend(row)
    return header+body


class Events:
    """Serialize the Python model independently of the Blood implementation."""
    def __init__(self):
        self.data=bytearray()

    def append(self,job):
        i,pos,rank,layer,expert=job
        self.data.extend(struct.pack("<BBHBB",2,i,pos,rank,expert))

    def read(self,layer,first,count):
        self.data.extend(struct.pack("<BBHBB",1,count,layer,first,0))

    def dispatched(self,layer,expert,count,fresh):
        self.data.extend(struct.pack("<BBHBB",3,count,layer,expert,fresh))


def compare_events(expected,actual):
    if actual==expected:return
    for j in range(0,max(len(expected),len(actual)),6):
        pair=expected[j:j+6],actual[j:j+6]
        if pair[0]==pair[1]:continue
        values=[struct.unpack("<BBHBB",x) if len(x)==6 else None for x in pair]
        raise ValueError(f"controller event {j//6} differs, expected and actual {values}")


def run(runtime,group,layers,experts,cost,*,slots=8,width=4,slack=0,share=True,fault=0,planar=False,
        deadline=False):
    exe,env=runtime
    raw=payload(group,layers,experts,cost,fault)
    mode="convoy" if share else "interleaved"
    args=[exe,"engine","--model","trace","--lanes",len(group),"--ctx",256,"--slots",slots,
          "--mode",mode,"--window-us",0,"--sync","--timeout-ms",3600000]
    if share:args+=["--drain-victims","--read-span",width,"--sweep-turns",slack]
    if deadline:args.append("--deadline-order")
    if planar:args+=["--cache-layout","planes"]
    p=subprocess.run(list(map(str,args)),input=raw,env=env,cwd=exe.parent,capture_output=True,timeout=600)
    lines=p.stderr.decode().splitlines()
    need(p.returncode==int(fault>=2) and len(lines)>=2 and lines[-1].startswith("BRT1 "),
         f"trace exit {p.returncode}, diagnostics {lines[-4:]}")
    m=json.loads(lines[-2])
    h=dict(zip(FIELDS,map(int,lines[-1].split()[1:]),strict=True))
    need(m["pread_calls"]==h["calls"] and m["admitted"]==len(group)
         and not (m["active_requests"] or m["cancelled"] or m["rejected"]),"service accounting")
    if fault>=2:
        # Force failure on the second stripe of the first load. Even though
        # the first stripe succeeded, no dispatch may consume those bytes.
        need(m["failures"]==len(group) and m["completed"]==m["fetches"]==m["rank_outputs"]==0
             and not p.stdout and m["expert_bytes"]>0,"partly installed expert after read error")
        need(h["calls"]==(10 if fault==2 else 2) and h["interrupts"]==(9 if fault==2 else 0),
             "wrong failure retry count")
        return None
    events=Events()
    expected=simulate(group,layers,cost,slots=slots,width=width,slack=slack,share=share,
                      audit=events,observer=events,deadline=deadline)
    if deadline:
        need(m["deadline_order"] and m["layer_turns"]==m["owner_turns"] and not m["urgent_turns"]
             and not slack and share, "deadline order disabled or relaxed")
    compare_events(events.data,p.stdout)
    for a,b in METRICS.items():
        if a=="forced" and deadline:b="tight_turns"
        need(expected[a]==m[b],f"Blood {b} {m[b]} differs from replay {a} {expected[a]}")
    for k in FIELDS[:4]:need(expected[k]==h[k],"host disagrees on "+k)
    need(m["completed"]==len(group) and not m["failures"] and m["decode_rank_outputs"]==m["rank_outputs"]
         and m["expert_bytes"]==112*m["fetches"] and m["turn_gap_limit"]==len(group)+slack,
         "invalid completion, byte count or wait bound")
    need(m["dispatches"]==m["hits"]+m["fetches"] and
         m["dispatches"]+m["additional_lanes"]==m["rank_outputs"],"private rank conservation")
    need(len(p.stdout)==6*(m["read_batches"]+m["dispatches"]+m["rank_outputs"]),"bad event count")
    need(m["read_ns"]==cost.startup*m["read_batches"]+cost.payload*m["fetches"],"transfer cost differs")
    need(m["pread_calls"]==3*m["read_batches"]+h["interrupts"]+h["short_reads"],"missing retry")
    if fault:
        need(h["interrupts"]==6*m["read_batches"] and h["short_reads"]>=3*m["read_batches"],
             "short read path missing")
    else:need(not (h["interrupts"] or h["short_reads"]),"unrequested I/O fault")
    return dict(**expected,dispatches=m["dispatches"],records=len(p.stdout)//6,
                route_sha256=sha(raw[24:]),event_sha256=sha(p.stdout),
                interrupts=h["interrupts"],short_reads=h["short_reads"])


def control_cases(runtime):
    a=[[(2,3),(1,0),(0,2),(2,3)],[(1,2),(0,1),(3,0),(2,1)]]
    b=[[(0,1,2,3),(2,1,4,0),(3,0,2,5)],[(4,0,3,2),(3,0,2,1),(1,3,4,5)]]
    samples=0
    damaged=0
    for group,depth,experts in ((a,2,4),(b,3,6)):
        for width,slots,slack,share in ((1,1,0,False),(1,1,2,True),(2,3,0,True),(4,4,2,True)):
            plain=run(runtime,group,depth,experts,COSTS["burst"],width=width,slots=slots,
                      slack=slack,share=share)
            fixed=run(runtime,group,depth,experts,COSTS["burst"],width=width,slots=slots,
                      slack=slack,share=share,fault=1,planar=share)
            need(plain["event_sha256"]==fixed["event_sha256"],"retry changed events")
            samples+=2
            for fault in range(2,6):
                run(runtime,group,depth,experts,COSTS["burst"],width=width,slots=slots,
                    slack=slack,share=share,fault=fault)
                damaged+=1
    rng=random.Random(66114)
    ordinal=0
    for n in range(1,17):
        for profile,cost in COSTS.items():
            layers=rng.randrange(2,6)
            experts=rng.choice((8,16,32,64))
            top=rng.choice([x for x in (1,2,4,8,16) if x<=experts])
            group=[[rng.sample(range(experts),top) for _ in range(4*layers)] for _ in range(n)]
            slots=rng.choice((1,4,8,16))
            width=rng.randint(1,min(slots,8))
            share=ordinal%5!=0
            run(runtime,group,layers,experts,cost,slots=slots,width=width if share else 1,
                slack=rng.choice((0,1,8,32)) if share else 0,share=share,fault=ordinal%2,
                planar=share and ordinal%3==0)
            samples+=1
            ordinal+=1
    print(samples,"controller traces and",damaged,"intentional failed transfers verified",flush=True)
    return dict(schedules=samples,failures=damaged)


def natural(runtime=None):
    """The small decoder-only comparison can be regenerated from the repository."""
    src=ROOT/"results/language/reference.json"
    doc=json.loads(src.read_text())
    rows=doc["test"]["routes"]
    need(len(rows)==64,"unexpected continuation count")
    sequences=[]
    for item in rows:
        need(item["prompt_eval_count"]==96 and len(item["token_ids"])==32 and
             item["layers"]==[0,1,0,1,2]+[0,1,2]*31,"wrong layer order")
        line=[tuple(w) for w in item["routes"][5:]]
        need(len(line)==93 and all(len(r)==len(set(r))==2 for r in line),"wrong decoder ranks")
        sequences.append(line)
    records=[]
    for j in range(0,64,16):
        for policy,(width,slack) in POLICIES.items():
            shared=policy!="interleaved"
            group=sequences[j:j+16]
            # The fast graph cost deliberately causes arrivals near read boundaries.
            cost=COSTS["stagger"]
            events=Events()
            expected=simulate(group,3,cost,slots=4,width=width,slack=slack,share=shared,
                              audit=events,observer=events)
            summary=dict(first=j,policy=policy,events=sha(events.data),**expected)
            if runtime:
                result=run(runtime,group,3,8,cost,slots=4,width=width,slack=slack,share=shared)
                need(result["event_sha256"]==summary["events"] and
                     all(result[k]==v for k,v in expected.items()),"controller changed in replay")
            records.append(summary)
    return dict(reference=digest(src),runs=records)


def plans(name,sequences):
    maximum=16 if name=="olmoe" else 12
    for profile in ("stagger","burst","cheap","slow_graph"):
        for n in (range(1,maximum+1) if profile=="stagger" else [maximum]):
            for first in range(0,sequences-n+1,n):
                for policy in POLICIES:
                    yield profile,n,first,policy


def test_real(runtime,o,records,append):
    completed = len(records)
    cursor = 0
    for model,experts,layers,streams in selections(o.routes):
        paths=pack(streams,experts,layers)
        previous=None
        for profile,n,first,policy in plans(model,len(paths)):
            if cursor < completed:
                cursor += 1
                continue
            if previous!=(profile,n):
                print(model,profile,n,"agents",len(records),"cohorts checked so far",flush=True)
                guard(Path(tempfile.gettempdir()),o.reserve_gib,o.min_free_percent)
                previous=profile,n
            group=paths[first:first+n]
            width,slack=POLICIES[policy]
            data=run(runtime,group,layers,experts,COSTS[profile],width=width,slack=slack,
                     share=policy!="interleaved",fault=int(profile=="cheap"),planar=profile=="cheap")
            row = dict(model=model,profile=profile,agents=n,first=first,policy=policy,**data)
            append(row)
            records.append(row)
            cursor += 1
    return records


def records(doc):
    profiles={}
    inputs={}
    need(doc["schema"]==1 and doc["inputs"]=={k:v[1] for k,v in INPUTS.items()},"wrong trace inputs")
    need(doc["controls"]==dict(schedules=80,failures=32),"missing controls")
    need(doc["language"]==natural(),"published language event streams differ")
    need(len(bytes.fromhex(doc["controller"]))==32,"missing build identity")
    ordered=[(model,*p) for model,size in (("olmoe",36),("granite",12)) for p in plans(model,size)]
    need(len(doc["runs"])==len(ordered),"missing cohort comparisons")
    for row,(model,profile,n,first,policy) in zip(doc["runs"],ordered,strict=True):
        need([row[k] for k in ("model","profile","agents","first","policy")]==[model,profile,n,first,policy],
             "changed schedule")
        for field in ("route_sha256","event_sha256"):
            need(len(bytes.fromhex(row[field]))==32,"changed stream fingerprint")
        need(inputs.setdefault((model,n,first),row["route_sha256"])==row["route_sha256"],
             "different router rows within a comparison")
        width,slack=POLICIES[policy]
        size,layers=(32,16) if model=="olmoe" else (12,24)
        need(row["tokens"]==n*size and row["ranks"]==n*size*layers*8,"lost positions")
        need(row["dispatches"]==row["fetches"]+row["hits"]<=row["ranks"]
             and row["records"]==row["ranks"]+row["ranges"]+row["dispatches"],"lost events")
        need(0<row["ranges"]<=row["fetches"]<=width*row["ranges"] and
             0<=row["shared_misses"]<=row["fetches"] and 0<=row["assists"]<=row["hits"],"invalid loads")
        need(0<row["max_turn_gap"]<=n+slack and 0<=row["forced"]<=row["turns"] and
             (slack or not row["forced"]),"invalid service bound")
        need(0<row["slowest_units"]<=row["elapsed_units"] and
             row["slowest_units"]<=row["sum_completion_units"]<=row["slowest_units"]*n,
             "invalid completion budget")
        cost=COSTS[profile]
        need(row["elapsed_units"]>=row["ranks"]+cost.payload*row["fetches"]+cost.startup*row["ranges"],
             "invalid modeled cost")
        if policy=="interleaved" or n==1:
            need(row["dispatches"]==row["ranks"] and not row["shared_misses"],"private sharing")
        if profile=="cheap":
            need(row["interrupts"]==6*row["ranges"] and row["short_reads"]>=3*row["ranges"],"missing retries")
        else:need(row["interrupts"]==row["short_reads"]==0,"unexpected retries")
        profile_key=model,profile,n,policy
        x=profiles.setdefault(profile_key,Counter())
        x["groups"]+=1
        for k,value in row.items():
            if type(value) is int and k not in ("first","agents"):
                if k.startswith(("max_","slowest")):x[k]=max(x[k],value)
                else:x[k]+=value
    return profiles


def previous(profiles):
    checked=0
    with (ROOT/"results/trace/sweep.csv").open() as f:
        for row in csv.DictReader(f):
            if int(row["slots"])!=8 or int(row["sweep_turns"]) not in (0,32):continue
            if row["mode"]=="interleaved":policy="interleaved"
            elif int(row["width"])==4:policy="sweep" if int(row["sweep_turns"]) else "cyclic"
            else:continue
            key=row["model"],row["profile"],int(row["agents"]),policy
            if key not in profiles:continue
            for k,v in row.items():
                if k in {"mode","profile","model","slots","width","agents","sweep_turns"}:continue
                need(int(v)==profiles[key][k],f"earlier replay differs at {key} {k}")
            checked+=1
    need(checked==45,"missing historical comparisons")
    return checked


def report(doc):
    profiles=records(doc)
    matched=previous(profiles)
    runs=doc["runs"]
    def total(key):return sum(r[key] for r in runs)
    lines=["# Recorded routes through the compiled Blood scheduler","",
        f"The same executable used for serving processed **{total('ranks'):,} rank destinations** across "
        f"{len(runs):,} cohort runs. The test compared {total('records'):,} ordered events with an "
        "independent CPU simulation. The events identify every logical transfer, consumer rank and "
        "dispatch boundary. Each job also passed a check of every symbolic source address in its slot.","",
        f"All {matched} comparable configurations in the [previous sweep](sweep.csv) reproduced every "
        "published aggregate field. The remaining settings fill in the intermediate agent counts. "
        "Repeated runs of a trace do not represent new prompts.","",
        "A separate 12-run check feeds all 64 [Shakespeare decoder sequences](../language/reference.json) "
        "through the same controller and four cache slots. Across four groups and three policies it checks "
        "35,712 destinations. The offline verifier reconstructs each complete event digest from the "
        "published routes, including partial arrival groups.","",
        "[How the test works](../../docs/controller-replay.md) · [Cohort records](controller.json) · "
        "[Original schedule model](../../bench/sweep_replay.py)","",
        "## Staggered arrivals","",
        "Every policy has eight slots. The interleaved control serves one owner and one key. Cyclic and "
        "sweep both use four-key grouping and eviction assistance. Sweep makes a row urgent after 32 "
        "turns. Counts pool all complete disjoint groups at the specified concurrency.","",
        "| Model | Agents | Interleaved loads | Cyclic loads | Sweep loads | Cyclic ranges | Sweep ranges | Sweep gap / limit |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for model,limit in (("olmoe",16),("granite",12)):
        for n in range(1,limit+1):
            a,b,c=[profiles[model,"stagger",n,k] for k in POLICIES]
            lines.append(f"| {model} | {n} | {a['fetches']:,} | {b['fetches']:,} | {c['fetches']:,} | "
                         f"{b['ranges']:,} | {c['ranges']:,} | {c['max_turn_gap']} / {n+32} |")
    lines.extend(["","## Transfers and failures","",
        f"On the cheap-transfer profile the test returned {total('interrupts'):,} interrupted calls and "
        f"{total('short_reads'):,} short reads. The scheduler still emitted the expected event streams. "
        "Additional small cases repeated identical schedules with and without interruptions. "
        "Thirty-two deliberately failed runs stopped during the second matrix stripe. None dispatched "
        "a rank using the incomplete weights.","",
        "The external input contains only reported expert choices. A deterministic test host supplies "
        "graph arrivals, a clock, symbolic bytes and token markers. No model or disk is accessed to "
        "compute an expert. These comparisons test the controller and loader. They cannot show answer "
        "quality, physical SSD savings or wall-clock speed.",""])
    return "\n".join(lines)


def verify(folder):
    doc=json.loads((folder/"controller.json").read_text())
    need(report(doc)==(folder/"CONTROLLER.md").read_text(),"changed controller report")
    print("verified",len(doc["runs"]),"controller records and 45 cross-study aggregates")


def common_digest(doc):
    """Exclude only build identity, normalizing JSON field order across resumptions."""
    values={k:v for k,v in doc.items() if k!="controller"}
    return sha(json.dumps(values,sort_keys=True,separators=(",",":"),allow_nan=False).encode())


def regression(before,after):
    files=[p/"controller.json" for p in (before,after)]
    a,b=[json.loads(path.read_text()) for path in files]
    for d in (a,b):records(d)
    need(common_digest(a)==common_digest(b),"fixed-policy replay differed")
    need((before/"CONTROLLER.md").read_bytes()==(after/"CONTROLLER.md").read_bytes(),
         "replay report changed")
    return dict(original=digest(files[0]),replayed=digest(files[1]),controller=b["controller"],
                common=common_digest(b),groups=len(b["runs"]),ranks=sum(r["ranks"] for r in b["runs"]),
                records=sum(r["records"] for r in b["runs"]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check",type=Path,help="read published results without a build or traces")
    p.add_argument("--out",type=Path,help="also run the real traces and write a new receipt")
    p.add_argument("--compare",type=Path,help="compare --check or --out with an earlier replay directory")
    p.add_argument("--routes",type=Path,default=ROOT/".local/traces")
    p.add_argument("--download",action="store_true",help="allow fetching missing pinned trace files")
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    p.add_argument("--binary",type=Path,help="test a separately built controller")
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    o=p.parse_args()
    if o.check:
        if o.out or o.download:p.error("use --check alone")
        verify(o.check)
        if o.compare:print(json.dumps(regression(o.compare,o.check),indent=2))
        return
    if o.compare and not o.out:p.error("use --compare with --check or --out")
    if o.reserve_gib<1 or not 0<=o.min_free_percent<=100 or (sys.platform!="darwin" and o.min_free_percent):
        p.error("invalid resource limits")
    if o.out:
        if o.out.is_symlink() or o.out.exists():p.error("use a fresh output directory")
        guard(next(q for q in o.out.parents if q.exists()),o.reserve_gib,o.min_free_percent)
        if any(not (o.routes/k).is_file() for k in INPUTS) and not o.download:
            p.error("missing traces, point --routes at the pinned files or add --download")
    with test_engine(o) as runtime:
        controls=control_cases(runtime)
        language=natural(runtime)
        print("12 measured language cohorts and 35,712 rank destinations verified",flush=True)
        if not o.out:return
        doc=dict(schema=1,controller=digest(runtime[0]),controls=controls,language=language,
                 inputs={k:v[1] for k,v in INPUTS.items()})
        o.out.parent.mkdir(parents=True,exist_ok=True)
        expected=[(name,*x) for name,count in (("olmoe",36),("granite",12)) for x in plans(name,count)]
        def prior(index,row):
            fields=("model","profile","agents","first","policy")
            need(index<len(expected) and tuple(row[k] for k in fields)==expected[index],
                 "wrong trace checkpoint order")
        header=dict(metadata=doc.copy(),harness={k:digest(ROOT/"bench"/k) for k in
                    ("blood_trace.py","trace_host.cpp","sweep_replay.py","replay.py","checkpoint.py")})
        with checkpoint.resume(o.out,header,prior) as (saved,append):
            doc["runs"]=test_real(runtime,o,saved,append)
    text=report(doc)
    o.out.mkdir(mode=0o700,parents=True)
    with (o.out/"controller.json").open("x") as f:
        json.dump(doc,f,sort_keys=True,separators=(",",":"),allow_nan=False)
        f.write("\n")
    with (o.out/"CONTROLLER.md").open("x") as f:f.write(text)
    verify(o.out)
    need(json.loads((o.out/"controller.json").read_text())==doc,"changed result on readback")
    checkpoint.finish(o.out,header,doc["runs"])
    if o.compare:print(json.dumps(regression(o.compare,o.out),indent=2))


if __name__=="__main__":main()
