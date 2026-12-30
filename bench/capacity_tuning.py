"""Deterministic calibration for the short-suffix capacity benchmark."""
from __future__ import annotations

from fractions import Fraction
import json
import math
import os
import random
import stat

from fixtures import digest
from measure import INPUTS

SETTINGS={
    "interleaved":("8-0-sync","8-0-pipe"),
    "convoy":("8-0-sync","8-0-pipe","8-100-pipe","8-0-sync-span","8-0-sync-planes"),
    "llama-batch":("1-unified","2-unified","4-unified","4-split"),
    "llama-server":("1-unified","2-unified","4-unified","4-split"),
    "ollama":("1","2","4"),
}
# Keep all calibration inputs distinct from the 16 evaluation prompts.
TEXT=("Light travels at","The Roman numeral","In chess a knight","On the periodic table",
      "A triangle has","The Pacific Ocean","To bake a loaf","The main verb")
CUES=(16,17,18,19,20,21,22,27)
BOUND=("model","model_bytes","cpu","system","os_version","mem_bytes","device","uncached",
       "cue_check","reserve_gib","min_free_percent","binaries","limit","harness")


def need(flag,reason):
    if not flag:raise ValueError(reason)


def prompts(cues):
    return [INPUTS[i][0]+":" for i in CUES] if cues else list(TEXT)


def private(path):
    if path.is_symlink():raise ValueError("linked measurement path")
    if path.exists():
        s=path.stat()
        need(stat.S_ISREG(s.st_mode) and s.st_nlink==1,"choose a private regular result file")


def saved(path,expected):
    """Save once, then verify the actual bytes before relying on the result."""
    private(path)
    if not path.exists():
        with path.open("x") as f:
            json.dump(expected,f,indent=2,allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
    need(json.loads(path.read_text())==expected,"changed inputs or plan, preserve this run and use a fresh directory")


def plan(pairs,maximum,repeats):
    for rep in range(repeats):
        for n in sorted({1,min(8,maximum)}):
            tasks=list(range(8))
            random.Random(21703+rep*159+n).shuffle(tasks)
            choices=[(scope,mode,n,rep,k) for scope,mode in sorted(pairs) for k in SETTINGS[mode]]
            random.Random(21716+rep*157+n).shuffle(choices)
            for case in choices:yield case,tasks[:n]


def select(pairs,maximum,repeats,rows):
    rates={}
    covered={}
    for (case,tasks),r in zip(plan(pairs,maximum,repeats),rows,strict=True):
        scope,mode,n,rep,key=case
        need([r[k] for k in ("scope","mode","agents","repeat","tuning")]==list(case)
             and r["order"]==tasks,"bad selection inputs")
        count=r["matches"]
        elapsed=r["stats"]["elapsed_ns"]
        need(0<=count<=n and elapsed>0,"invalid calibration count")
        arm=scope,mode,key
        rates.setdefault(arm,[]).append(Fraction(count,elapsed))
        covered[arm]=covered.get(arm,0)+count
    result={}
    for scope,mode in sorted(pairs):
        def score(key):
            arm=scope,mode,key
            # Multiplication ranks geometric means exactly, including ties.
            return math.prod(rates[arm]),covered[arm]
        result.setdefault(scope,{})[mode]=max(SETTINGS[mode],key=score)
    return result


def paths(folder,uncached):
    stem="nocache" if uncached else "sweep"
    base=stem+".calibration."
    return {name:folder/(base+name+(".jsonl" if name=="trials" else ".json"))
            for name in ("reference","manifest","trials","selection","stock")}


def verify(folder,meta,reader,validate):
    """Recompute selection from all planned trials before accepting a sweep."""
    files=paths(folder,meta["uncached"])
    for name,path in files.items():
        private(path)
        need(digest(path)==meta["calibration"][name],"calibration file changed")
    config=json.loads(files["manifest"].read_text())
    need(all(config[key]==meta[key] for key in BOUND),"calibration on a different build or host")
    need(config["reference"]==meta["calibration"]["reference"] and config["stock"]==meta["calibration"]["stock"]
         and config["evaluation"]==meta["reference"],"different reference in calibration")
    data=json.loads(files["reference"].read_text())
    need(data["model"]==meta["model"] and data["limit"]==meta["limit"]
         and data["prompts"]==prompts(meta["cue_check"]),"wrong development sample")
    dev=data["samples"]
    validate(dev,count=8)
    oracle=json.loads((folder/"reference.json").read_text())
    stock=json.loads(files["stock"].read_text())
    need(stock["model"]==meta["model"] and stock["binary"]==meta["binaries"]["build/llama-batch"]
         and stock["reference"]==meta["reference"] and stock["development"]==config["reference"],
         "different independent checks")
    all_inputs=oracle["samples"]+dev
    need(stock["ids"]==[r["ids"] for r in all_inputs] and
         stock["prefill"]==[r["prefill"] for r in all_inputs],"stock decoder disagreement")
    pairs={(s,m) for s,m,*_ in meta["plan"]}
    maximum=max(c[2] for c in meta["plan"])
    expected=list(plan(pairs,maximum,config["repeats"]))
    need(config["plan"]==[[*case,tasks] for case,tasks in expected],"different candidate grid")
    rows=reader(files["trials"],expected,dev,config)
    winners=select(pairs,maximum,config["repeats"],rows)
    need(winners==json.loads(files["selection"].read_text()),"changed selection")
    for scope,mode,n,rep,key in meta["plan"]:
        need(key==winners[scope][mode],"evaluation used a different configuration")
    return winners
