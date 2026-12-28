"""Exhaust the frozen-frontier bound independently, then check recorded counts."""
from collections import Counter
import csv
from functools import lru_cache
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from extents import WIDTHS, anchored, split_runs


@lru_cache(maxsize=None)
def optimum(mask,width):
    if not mask:return 0
    # Enumerate every legal hole-free subinterval, including nonmaximal ones.
    choices=[]
    for first in range(mask.bit_length()):
        for length in range(1,width+1):
            selected=((1<<length)-1)<<first
            if selected&mask!=selected:break
            choices.append(1+optimum(mask^selected,width))
    return min(choices)


def exhaustive():
    cases=0
    for width in (1,2,3,4,5,8,16):
        for mask in range(1,1<<9):
            target=optimum(mask,width)
            assert sum((n+width-1)//width for n in split_runs(mask))==target
            for k in range(9):
                if not (mask>>k)&1:continue
                group=anchored(mask,k,width)
                assert group&mask==group and (group>>k)&1
                assert group.bit_count()<=width and len(list(split_runs(group)))==1
                assert 1+optimum(mask^group,width)==target
                cases+=1
    return cases


def trace():
    base=Counter()
    with (ROOT/"results/trace/waves.csv").open() as f:
        for row in csv.DictReader(f):
            if row["slots"]!="0":continue
            for k in ("tokens","demand","union"):
                base[row["model"],row["agents"],row["skew"],k]+=int(row[k])
    seen=set()
    with (ROOT/"results/trace/extents.csv").open() as f:
        for row in csv.DictReader(f):
            key=row["model"],row["agents"],row["skew"]
            w=int(row["width"])
            size=int(row["experts_fetched"])
            count=int(row["ranges_per_tensor"])
            assert base[key+("union",)]==size
            assert all(base[key+(k,)]==int(row[k]) for k in ("tokens","demand"))
            assert count<=size<=count*w and w in WIDTHS
            assert (key,w) not in seen
            seen.add((key,w))
    assert len(seen)==(16+12)*2*len(WIDTHS)
    return len(seen)


if __name__=="__main__":
    print("verified",exhaustive(),"anchored decisions and",trace(),"trace rows")
