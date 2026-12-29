"""Lower bounds on post-divergence service without enabling trace callbacks.

This diagnostic is specific to the verified Swatch byte vocabulary, its
complete six-character replies and the fixed three-layer top-2 graph.
"""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
from itertools import chain
import csv
import io
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def need(ok,message):
    if not ok:raise ValueError(message)


def ambiguous(answers,per_step):
    """A nonunique emitted prefix can appear once per request at each key rank."""
    counts=Counter(a[:j] for a in answers for j in range(1,len(a)+1))
    return per_step*sum(c for c in counts.values() if c>1)


def ceil_div(x,y):
    if not x:return 0
    need(x>0 and y>0,"impossible multiplicity")
    return (x+y-1)//y


def bound(s,n,q):
    d=s["decode_rank_outputs"]             # decoder rank destinations
    x=s["decode_additional_lanes"]         # sum of decoders after the first
    # Older instrumented receipts omit both lane totals. Their decoder
    # extra count alone still bounds each of its hit and miss components.
    u=s.get("additional_lanes")
    a=s.get("additional_lanes_on_miss")
    need((u is None)==(a is None),"incomplete extra-lane data")
    if u is not None:need(x<=u and 0<=a<=u,"inconsistent lane counters")
    cap_hit=x if u is None else u-a
    cap_miss=x if a is None else a
    h=s["max_decoders_on_miss"]
    m=s["decode_misses"]
    joint=s["decode_shared_reads"]
    hits=d-x-m                              # hit dispatches with any decoder
    need(0<=joint<=m<=d-x<=d and 0<=q<=d and
         0<=h<=n and bool(joint)==(h>=2) and bool(m)==(h>0),"inconsistent decode counters")
    # A joint miss necessarily has an extra decoder. At least one reaches
    # the observed maximum. Extra decoders on hits are bounded twice.
    least=max(joint+max(h-2,0),x-cap_hit,x-hits*(n-1))
    most=min(x,cap_miss,joint*max(h-1,0))
    need(0<=least<=most,"invalid range for fresh decoder work")
    shared_min=joint+least
    shared_max=joint+most
    # The rest of x must be on hits, with at most n-1 extras per joint hit.
    all_min=x+joint+ceil_div(x-most,n-1)
    all_max=x+joint+min(hits,x-least)
    need(shared_min<=shared_max<=all_max<=d and shared_min<=all_min<=all_max,"invalid use range")

    # Each nondivergent group consumes at least one ambiguous prefix.
    # Unique full-answer prefixes from different requests must disagree.
    surplus=max(0,least-q)
    events=max(0,joint-q,ceil_div(surplus,h-1))
    need(events<=joint,"impossible number of divergent events")
    # At most one unique prefix in each nondivergent group. Unique
    # recipients in any divergent group necessarily have a differing peer.
    recipients=surplus+events
    unique=max(0,shared_min-q)
    k,r=divmod(unique,max(1,joint))
    pairs=joint*k*(k-1)//2+r*k
    need(recipients<=shared_min and pairs>=events,"inconsistent divergence bound")
    result=dict(decoder_uses=d,ambiguous_uses=q,shared_loads=joint,
                fresh_uses_min=shared_min,fresh_uses_max=shared_max,
                joint_uses_min=all_min,joint_uses_max=all_max,
                diverged_loads_min=events,diverged_uses_min=recipients,diverged_pairs_min=pairs)
    if s.get("f32_neon",False):
        # Three full-width projections per destination. Each dispatch has
        # at most one singleton tail. A lone decoder needs a prefill partner.
        vectors=s["neon_vectors"]
        total=s["rank_outputs"]
        need(vectors%3==0 and 0<=vectors<=3*total and d<=total,"invalid NEON projection count")
        tiled=vectors//3
        lower=max(x,tiled-(total-d))
        upper=min(tiled,d) if u is None else min(tiled,d,all_max+u-x)
        need(0<=lower<=upper,"impossible tile attribution")
        result.update(tiled_uses=tiled,tiled_decode_min=lower,tiled_decode_max=upper,
                      tiled_diverged_min=max(0,recipients+lower-d))
    return result


def estimate(record,expected):
    s=record["stats"]
    samples=record["samples"]
    if not s.get("decode_rank_outputs"):raise ValueError("missing decoder counters")
    answers=[]
    for sample in samples:
        i,value,tokens=sample[:3] if type(sample) is list else (sample["task"],sample["text"],sample["tokens"])
        need(value==expected[i] and tokens==len(value)==6,"not a complete Swatch output")
        answers.append(value)
    need(len(answers)==len(set(answers))==32 and s["decode_rank_outputs"]==36*len(answers)
         and s["rank_outputs"]==282*len(answers),"different workload")
    return bound(s,record["agents"],ambiguous(answers,6))


def collect(files):
    proof=json.loads((ROOT/"results/swatch/recall.json").read_text())
    answers=[bytes(q["token_ids"]).decode("ascii") for q in proof["reference"]]
    totals=defaultdict(Counter)
    seen=set()
    for path in files:
        with path.open() as f:
            for line in f:
                r=json.loads(line)
                if r["arm"] in ("llama-batch","ollama","llama-server"):continue
                key=r["scope"],r["arm"],r["agents"]
                tag=key+(r["repeat"],)
                need(tag not in seen,"duplicate trial")
                seen.add(tag)
                totals[key].update(estimate(r,answers))
    return totals,seen


def outputs(folder,kernel):
    files=[folder/f"block{j+1}.jsonl" for j in range(4)] if kernel else [folder/"trials.jsonl"]
    cells,seen=collect(files)
    arms=("interleaved","single","grouped") if kernel else ("interleaved","convoy","span4")
    if kernel:arms=(*arms,*(m+"-neon" for m in arms))
    need(seen=={(s,a,n,j) for s in ("engine","server") for a in arms for n in range(1,17) for j in range(4)},
         "missing trial")
    records=[]
    for (s,a,n),cell in sorted(cells.items()):
        need(cell["decoder_uses"]==4608 and cell["ambiguous_uses"]==720,"input mix changed")
        if n==1 or a.startswith("interleaved"):
            need(cell["shared_loads"]==cell["joint_uses_max"]==cell["tiled_decode_max"]==0,
                 "unexpected cross-request activity")
        records.append(dict(scope=s,arm=a,agents=n,**cell))
    out=io.StringIO()
    fields=list(dict.fromkeys(chain.from_iterable(r.keys() for r in records)))
    writer=csv.DictWriter(out,fields,lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    method="../../docs" if kernel else "../../../docs"
    lines=["# What can timed counters prove about sharing?","",
        "These are lower bounds derived after collection. No router trace was enabled during timing. "
        "Every cell contains 4,608 decoder rank destinations. Up to 720 of those destinations belong to "
        "an emitted prefix shared with another answer in its block. The calculation treats every such prefix "
        "as ambiguous even if the corresponding requests never overlapped.","",
        "Each fresh shared load served at least two decoders. The next three columns count minimum numbers of "
        "loads with a diverged pair, decoder destinations with a diverged peer on a fresh load, and pairs "
        "of differing consumers. A pair can be counted again at another expert. The last column includes "
        "cache hits as well as misses.","",
        f"[Derivation and checks]({method}/consumer-bounds.md) · [All bounds](consumers.csv) · [Timings](REPORT.md)",
        "","## At 16 agents","",
        "| Scope | Policy | Fresh shared loads | Diverged loads ≥ | Diverged uses ≥ | Differing pairs ≥ | Joint uses incl. hits ≥ |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in records:
        if r["agents"]!=16:continue
        values=[r["scope"],r["arm"]]+[f"{r[k]:,}" for k in ("shared_loads","diverged_loads_min","diverged_uses_min",
                                                          "diverged_pairs_min","joint_uses_min")]
        lines.append("| "+" | ".join(values)+" |")
    if kernel:
        lines.extend(["","## Which inputs could have used the NEON tile?","",
            "Each cell below contains 36,096 destinations across prefill and decode. One destination counts once "
            "after all three projections. Interleaving can tile many inputs within a single prompt. Only a joint "
            "dispatch can tile decoder work. The last column lower-bounds the intersection of tiled decoder "
            "work and fresh loads with a diverged peer. It does not assert that the two consumers occupied "
            "the same register tile.","",
            "| Scope | Policy at 16 agents | All tiled uses | Decoder uses in tiles | Tiled uses with a diverged peer ≥ |",
            "| --- | --- | ---: | ---: | ---: |"])
        for r in records:
            if r["agents"]!=16 or not r["arm"].endswith("-neon"):continue
            lines.append(f"| {r['scope']} | {r['arm']} | {r['tiled_uses']:,} | "
                         f"{r['tiled_decode_min']:,}–{r['tiled_decode_max']:,} | {r['tiled_diverged_min']:,} |")
    lines.extend(["","These counts depend on the runtime counter semantics, complete byte outputs and the "
        "Swatch graph geometry. They do not recover individual routing decisions, identify which clients shared "
        "a load or assign physical drive operations to a request.",""])
    return {"consumers.csv":out.getvalue(),"CONSUMERS.md":"\n".join(lines)}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--kernel",action="store_true")
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    for name,content in outputs(a.folder,a.kernel).items():
        dest=a.folder/name
        need(not dest.is_symlink(),"refuse linked output")
        if a.check or dest.exists():need(dest.read_text()==content,"different report")
        else:
            with dest.open("x") as f:f.write(content)
        print(name,len(content))
