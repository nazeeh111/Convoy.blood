"""Verify bounds without a model or network."""
import csv
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from draft_replay import extremes,propose


def groups(mask,size):
    runs=0
    remaining=0
    while mask:
        if not mask&1:remaining=0
        elif remaining:remaining-=1
        else:runs+=1;remaining=size-1
        mask>>=1
    return runs


def main():
    assert propose([8,1,4,5,8,1],2,3)==[4,5,8]
    assert propose([8,1,4,5,8,1],3,3)==[]
    assert propose([1,2,7,1,2,8,1,2],2,2)==[8,1]
    assert propose([5,6,7],1,2)==[]
    # Adding the middle key can collapse two extents into one.
    assert extremes(0b101,3,1,4)==(1,2)
    checks=0
    size=7
    for fixed in range(1<<size):
        for budget in range(size-fixed.bit_count()+1):
            possible=[m for m in range(1<<size) if m&fixed==fixed and (m^fixed).bit_count()<=budget]
            for width in (1,2,3,4,7):
                values=[groups(m,width) for m in possible]
                assert extremes(fixed,size,budget,width)==(min(values),max(values))
                checks+=1
    with (ROOT/"results/trace/draft-replay.csv").open() as f:rows=list(csv.DictReader(f))
    assert len(rows)==60
    seen=set()
    for r in rows:
        s={k:int(v) for k,v in r.items() if k!="policy"}
        key=(s["agents"],r["policy"],s["min_suffix"])
        assert key not in seen
        seen.add(key)
        assert s["groups"]==12//s["agents"]
        assert s["transitions"]==11*s["agents"]*s["groups"]==s["matched"]+s["primary_steps"]
        assert 0<=s["matched"]<=s["proposed"]
        assert 0<s["min_keys"]<=s["max_keys"]
        assert 0<s["min_ranges"]<=s["max_ranges"]
        if r["policy"]!="full":
            assert s["unobserved_rows"]==0
            assert s["min_keys"]==s["max_keys"] and s["min_ranges"]==s["max_ranges"]
        else:
            assert s["unobserved_rows"]==s["proposed"]-s["matched"]
    print("verified",checks,"exhaustive interval bounds and",len(rows),"replay cells")


if __name__=="__main__":main()
