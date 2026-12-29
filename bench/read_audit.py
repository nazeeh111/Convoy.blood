"""Validate consumers of fresh decoder loads against actual ordered routes."""
from __future__ import annotations
from collections import defaultdict
from itertools import combinations


class AuditError(ValueError):
    """A fixed diagnostic that never contains an input or output value."""


def require(condition,message):
    if not condition:raise AuditError(message)


def diverged(a,b):
    """An unequal length alone is insufficient. Require a mismatching common position."""
    return any(x!=y for x,y in zip(a,b))


def group(records):
    readers=defaultdict(list)
    for i,q in enumerate(records):
        for entry in q["shared_reads"]:
            key=tuple(entry[k] for k in ("fetch","batch","width","layer","expert"))
            readers[key].append([i,entry["step"],entry["rank"]])
    return [dict(fetch=f,batch=b,width=w,layer=l,expert=e,readers=r)
            for (f,b,w,l,e),r in sorted(readers.items())]


def prefill_rows(count,batch,layers):
    """Only the final prompt chunk requests logits at the last layer."""
    require(count>=1 and batch>=1 and layers>=1,"invalid prefill shape")
    return (count-1)//batch*(layers-1)+layers


def check_routes(record,batch,layers,experts,top):
    count=record["prompt_eval_count"]
    ids=record["token_ids"]
    require(count>0 and 1<=top<=min(16,experts) and layers>0,"invalid router shape")
    require(len(record["layers"])==len(record["routes"]),"missing route")
    offset=0
    def verify(layer,positions):
        nonlocal offset
        require(offset<len(record["layers"]) and record["layers"][offset]==layer,"invalid layer order")
        route=record["routes"][offset]
        require(len(route)==top*positions and all(0<=e<experts for e in route),"invalid router IDs")
        for start in range(0,len(route),top):
            require(len(set(route[start:start+top]))==top,"repeated expert in one selection")
        offset+=1
    for begin in range(0,count,batch):
        size=min(count-begin,batch)
        for layer in range(layers-1):verify(layer,size)
    verify(layers-1,1)
    require(offset==prefill_rows(count,batch,layers),"invalid prefill")
    # A final EOS prediction needs the last accepted token as input.
    # At the generation cap there is no need for this extra decode pass.
    steps,tail=divmod(len(record["routes"])-offset,layers)
    require(not tail and steps in (len(ids),len(ids)-1),"wrong decode length")
    for _ in range(steps):
        for layer in range(layers):verify(layer,1)


def verify(ref,stats,events,*,lanes,layers,experts,top,batch,span,slack=0):
    """Count every fresh shared fetch once, including inside a merged range.

    Earlier single-chunk traces lack prompt counts. Their caller separately
    verifies the one-chunk restriction before using the default count.
    """
    require(stats["rank_outputs"]==sum(len(row) for q in ref for row in q["routes"])
            and stats["completed"]==len(ref) and
            stats["accepted_tokens"]==sum(len(q["token_ids"]) for q in ref),"work differs")
    require(0<stats["max_turn_gap"]<=lanes+slack,"turn limit exceeded")
    require(len(events)==stats["decode_shared_reads"]<=stats["decode_misses"]<=stats["fetches"],
            "missing or extra shared reads")
    require(0<stats["read_batches"]<=stats["fetches"]<=stats["read_batches"]*span and
            stats["pread_calls"]>=3*stats["read_batches"],"invalid transfer counts")
    if "dispatches" in stats:
        require(stats["dispatches"]==stats["fetches"]+stats["hits"],"missing cache outcome")
        uses=sum(len(set(row)) for q in ref for row in q["routes"])
        require(stats["dispatches"]+stats["additional_lanes"]==uses,"private work differs")
    previous=previous_batch=services=disjoint=different_rank=asynchronous=0
    used=set()
    grouped=defaultdict(list)
    for event in events:
        fetch,number,width,layer,expert,readers=(event[k] for k in
            ("fetch","batch","width","layer","expert","readers"))
        require(previous<fetch<=stats["fetches"] and 0<number<=stats["read_batches"] and
                previous_batch<=number<=fetch and 0<width<=span and
                stats["fetches"]-fetch>=stats["read_batches"]-number,"invalid load ordering")
        previous,previous_batch=fetch,number
        grouped[number].append(event)
        require(0<=layer<layers and 0<=expert<experts and len({r[0] for r in readers})==len(readers)
                and 2<=len(readers)<=lanes,"invalid key or duplicate request")
        prefixes=[]
        for i,step,rank in readers:
            require(0<=i<len(ref) and 0<step<=len(ref[i]["token_ids"]) and 0<=rank<top,
                    "invalid destination")
            q=ref[i]
            prefill=prefill_rows(q.get("prompt_eval_count",1),batch,layers)
            at=prefill+(step-1)*layers+layer
            require(at<len(q["layers"]) and q["layers"][at]==layer and
                    len(q["routes"][at])==top and q["routes"][at][rank]==expert,
                    "wrong expert or rank")
            destination=i,step,layer,rank
            require(destination not in used,"rank served more than once")
            used.add(destination)
            prefixes.append(q["token_ids"][:step])
        services+=len(readers)-1
        pairs=[(i,j) for i,j in combinations(range(len(readers)),2) if diverged(prefixes[i],prefixes[j])]
        disjoint+=bool(pairs)
        different_rank+=any(readers[i][2]!=readers[j][2] for i,j in pairs)
        asynchronous+=any(readers[i][1]!=readers[j][1] for i,j in pairs)
    for bundle in grouped.values():
        require(len({(q["width"],q["layer"],q["fetch"]-q["expert"]) for q in bundle})==1 and
                bundle[-1]["fetch"]-bundle[0]["fetch"]<bundle[0]["width"],"inconsistent extent")
    require(services<=stats["decode_additional_lanes"],"more readers than accounted for")
    if events and "max_decoders_on_miss" in stats:
        require(max(len(r["readers"]) for r in events)==stats["max_decoders_on_miss"],
                "maximum consumer count differs")
    return dict(shared=len(events),diverged=disjoint,different_ranks=different_rank,
                different_steps=asynchronous,extra_decode_consumers=services)
