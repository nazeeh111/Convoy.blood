"""Independent finite search for the best paired certificates."""
from itertools import product
import csv
import io
from pathlib import Path
import random
import sys
from fractions import Fraction

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from joint_paths import frontier,choose,outputs


def brute(groups,g):
    unique={}
    for map_ in product(range(2),repeat=len(groups)):
        totals=tuple(sum(pair[which][k] for pair,which in zip(groups,map_,strict=True)) for k in ("loads","ranges"))
        unique.setdefault(totals,"".join(map(str,map_)))
    best=[]
    winner=None
    for (l,r),string in unique.items():
        q=min(Fraction(g[0]-l,g[0]),Fraction(g[1]-r,g[1]))
        candidate=(-q,l,r,string)
        if winner is None or candidate<winner:winner=candidate
        if all((x,y)==(l,r) or x>l or y>r for x,y in unique):best.append((l,r,string))
    return sorted(best),winner[1:]


def test():
    rng=random.Random(9065)
    for n in range(1,10):
        for _ in range(8):
            pairs=[[dict(loads=rng.randint(5,9),ranges=rng.randint(1,5)) for j in range(2)] for i in range(n)]
            g=(n*10,n*4)
            trial=frontier(pairs)
            expected,winner=brute(pairs,g)
            assert trial==expected and choose(trial,g)==winner
    print("72 exhaustive two-objective checks with ties")


def stored(folder):
    files=outputs(folder)
    for name,text in files.items():assert (folder/name).read_text()==text
    points=list(csv.DictReader(io.StringIO(files["frontier.csv"])))
    rows=list(csv.DictReader(io.StringIO(files["joint.csv"])))
    assert len(rows)==12
    for n in (4,8,16):
        selections=[r for r in rows if int(r["agents"])==n]
        assert [r["rule"] for r in selections]==["Greedy","Load search","Range search","Balanced"]
        a,b,c,d=selections
        pts=[r for r in points if int(r["agents"])==n]
        assert len({r["choices"] for r in pts})==len(pts)
        assert all(int(x["loads"])<int(y["loads"]) and int(x["ranges"])>int(y["ranges"])
                   for x,y in zip(pts,pts[1:]))
        def loss(row):
            return max(Fraction(int(row[k]),int(a[k])) for k in ("loads","ranges"))
        assert loss(d)==min(map(loss,pts))<=min(loss(b),loss(c))
        assert next(r for r in pts if r["choices"]==d["choices"])=={k:d[k] for k in pts[0]}
        assert all(int(r["ranks"])==11904 and len(r["choices"])==64//n+1 for r in pts)
    print(len(points),"joint feasible points checked against measured ranks and schedules")


if __name__=="__main__":
    test()
    if len(sys.argv)>1:stored(Path(sys.argv[1]))
