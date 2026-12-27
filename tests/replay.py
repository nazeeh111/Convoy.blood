"""Check ceiling arithmetic by enumerating every legal boundary cache."""
import csv
from itertools import combinations, product
from pathlib import Path
import sys

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"bench"))
from replay import floor, lru


def subsets(keys,c):
    for k in range(min(len(keys),c)+1):
        yield from map(frozenset,combinations(keys,k))


def brute(waves,c):
    states={frozenset():0}
    for wave in waves:
        keys=set(wave)
        new={}
        for before,cost in states.items():
            reads=cost+len(keys-before)
            for after in subsets(before|keys,c):
                new[after]=min(reads,new.get(after,reads))
        states=new
    return min(states.values())


def main():
    count=0
    for waves in product([[],[0,0],[1],[2],[0,1],[0,2],[1,2],[2,0,1]],repeat=3):
        for cap in range(4):
            n=floor(waves,cap)
            assert n==brute(waves,cap)
            assert n<=min(lru(waves,cap,True),lru(waves,cap,False))
            count+=1
    with (root/"results/trace/waves.csv").open() as f:
        data=[dict(r,**{k:int(v) for k,v in r.items() if k!="model"}) for r in csv.DictReader(f)]
    pairs={}
    for r in data:
        assert r["demand"]==r["tokens"]*8*{"olmoe":16,"granite":24}[r["model"]]
        assert r["offline"]<=min(r["fanout"],r["interleaved"])<=r["demand"]
        if r["slots"]==0:assert r["union"]==r["fanout"]==r["offline"]
        if not r["skew"] and r["slots"]==64:assert r["fanout"]==r["interleaved"]
        key=(r["model"],r["agents"],r["first"],r["slots"])
        pairs.setdefault(key,[]).append((r["skew"],r["demand"]))
    assert all(sorted(x)==[(0,x[0][1]),(1,x[0][1])] for x in pairs.values())
    for model,limit in [("olmoe",16),("granite",12)]:
        assert {r["agents"] for r in data if r["model"]==model}==set(range(1,limit+1))
    print(f"verified {count} exhaustive schedules and {len(data)} replay rows")


if __name__=="__main__":
    main()
