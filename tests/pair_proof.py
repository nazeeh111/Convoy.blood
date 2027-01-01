"""Compare the finite-cache projection with exact schedules and a separate cut calculation."""
from __future__ import annotations

import argparse
import os
import functools
from itertools import combinations, product
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
from importlib.util import module_from_spec, spec_from_file_location
spec = spec_from_file_location("exact_cache", ROOT/"tests/cache_bound.py")
brute = module_from_spec(spec)
spec.loader.exec_module(brute)
exact = brute.exact
sys.path.insert(0,str(ROOT/"bench"))
import pair_cache as bound


def explicit(left,right,slots,steps):
    """Enumerate possible endpoint subsets instead of using the overlap formula."""
    chains = [[set(row) for row in lane] + [set()] for lane in (left,right)]
    lengths = len(left),len(right)

    def keys(t,i,j):
        return set().union(*chains[t][i:j])

    @functools.lru_cache(None)
    def costs(i,j,clean):
        pos = i,j
        remain = [n-x for x,n in zip(pos,lengths)]
        if max(remain)<=steps:
            options = [(*remain,None)]
        else:
            options = [(steps,k,0) for k in range(steps) if remain[0]>=steps and k<=remain[1]]
            options.extend((k,steps,1) for k in range(steps) if remain[1]>=steps and k<=remain[0])
        candidates=[]
        for dx,dy,nxt in options:
            ends = i+dx,j+dy
            prev = chains[clean][pos[clean]-1] if clean is not None else set()
            dirty = 1-clean if clean is not None else None
            initial = chains[dirty][pos[dirty]] if dirty is not None else set()
            tail = chains[1-nxt][ends[1-nxt]] if nxt is not None else set()
            following = costs(*ends,nxt) if nxt is not None else (0,0)
            seen = keys(0,i,i+dx) | keys(1,j,j+dy) | tail
            credit = 0 if clean is None else slots-int(not seen & prev)
            for price in (0,1):
                full = set()
                need = [set()]
                for t in range(2):
                    a,b = pos[t],ends[t]
                    if t==dirty and not price and a<b:
                        need = [{k} for k in initial]
                        a += 1
                    full.update(keys(t,a,b))
                # The unfinished row at entry may span the entire phase.
                same = dirty is not None and ends[dirty]==pos[dirty] and price==0
                after = following if not same else (following[0],following[0])
                base = 10**9
                for one in need:
                    for k in range(max(1,len(tail))):
                        for group in combinations(tail,k):
                            requested = full | one | set(group)
                            # Allow idle credit to offset a future priced
                            # term, as does the analytic lower bound.
                            value = max(after[0], len(requested)-credit+max(after[0],after[1]-k))
                            base = min(base,value)
                candidates.append((price,base))
        x,y = (min(v for p,v in candidates if p==i) for i in (0,1))
        return x,max(x,y)
    result=costs(0,0,None)[0]
    costs.cache_clear()
    return result


def examples():
    alphabet = ((0,),(1,),(0,1))
    chains = [seq for length in (1,2,3) for seq in product(alphabet,repeat=length)]
    for i,left in enumerate(chains):
        for right in chains[:i+1]:
            for slots in (1,2):
                yield [left,right],slots,2
    rng=random.Random(87168)
    for _ in range(255):
        universe=rng.randint(2,6)
        shapes=rng.choice((2,2,2,3,4))
        length=6-shapes
        group=[[tuple(rng.sample(range(universe),rng.randint(1,min(3,universe))))
                for _ in range(rng.randint(1,length))] for _ in range(shapes)]
        yield group,rng.randint(1,min(universe,3)),universe


def exhaustive():
    total = probes = full = exact_pairs = 0
    for group,slots,keys in examples():
        optimum,_ = exact(group,slots,keys,1,len(group))
        pairs = []
        for a,b in combinations(group,2):
            values=[]
            for h in (1,2,3):
                names={}
                x,_=bound.masks(a,names)
                y,_=bound.masks(b,names)
                v=bound.lower_bound(x,y,slots,h)
                assert v==explicit(a,b,slots,h),(v,a,b,slots,h)
                assert v==bound.lower_bound(y,x,slots,h)
                assert v<=optimum,(v,a,b,slots,h,optimum)
                probes+=1
                values.append(v)
            pairs.append(max(values))
        lower=bound.project(group,pairs)
        assert lower<=optimum,(lower,optimum,slots,group)
        if len(group)==2:
            full+=1
            exact_pairs+=lower==optimum
        total+=1
    print(f"{total:,} exact schedules, {probes:,} independent grid calculations. "
          f"Projection tight for {exact_pairs:,} of {full:,} pairs.",flush=True)


def credit():
    # Flatten each row's assignments to one key. Check the claimed
    # capacity by enumerating integer load/use matrices for small cases.
    solved=0
    for n in range(2,5):
        for freq in product(range(1,4),repeat=n):
            for copies in range(1,min(sum(freq),4)+1):
                count=sum(min(x,copies) for x in freq)
                expected=sum(min(count,z*copies) for z in range(1,n))
                possible=[list(combinations(range(copies),min(x,copies))) for x in freq]
                best=0
                for sets in product(*possible):
                    seen=sum(len(set(a)|set(b)) for a,b in combinations(sets,2))
                    best=max(best,seen)
                assert expected==best
                solved+=1
    print(solved,"exact incidence maxima for per-key pair credits.",flush=True)


def native(args):
    import subprocess
    import pair_host
    rng = random.Random(5201145)
    cases = [(group,slots,3) for group,slots,_ in examples()]
    for k in range(65):
        size = 1+k%18
        lanes = 2+k%4
        # Unique layers with varying offsets, including wrap-around at the
        # exact separation. Leave some layers absent from one request.
        group = []
        for r in range(lanes):
            offset = rng.randrange(size)
            group.append([tuple((j+offset)%size*256+i for i in rng.sample(range(27),rng.randint(1,16)))
                          for j in range(rng.randint(1,2*size))])
        cases.append((group,1+k%22,size))
    cases.extend([([[(0,),(1,)],[(1,),(0,)]],1,1),
                  ([[tuple(range(1024))], [tuple(range(700,1400)),(0,1)]],65536,64)])
    answers = []
    for group,slots,h in cases:
        answers.append([bound.pair(a,b,slots,h) for a,b in combinations(group,2)])
    with pair_host.compiled(args) as exe:
        results = pair_host.evaluate(exe,cases)
        for i,(a,b) in enumerate(zip(answers,results,strict=True)):
            assert a==b,(i,a,b,cases[i])
        for invalid in (b"", b"1 2 8 1 0", b"1 2 8 1 2 1 1 0 1 2 1 1",
                        b"1 2 8 2 2 1 1 2 1 1 0", b"1 2 8 1 2 1 1 0 1 1 1 extra"):
            p = subprocess.run([exe],input=invalid,capture_output=True,timeout=10)
            assert p.returncode != 0 and p.stderr
    print(f"Matched {sum(map(len,answers)):,} native pair results to Python. Invalid packets rejected.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiled",action="store_true",help="also check native evaluation of pair inequalities")
    p.add_argument("--cxx",default=os.environ.get("CXX","c++"))
    p.add_argument("--reserve-gib",type=int,default=2)
    p.add_argument("--min-free-percent",type=int,default=16 if sys.platform=="darwin" else 0)
    args=p.parse_args()
    if args.reserve_gib<1 or not 0<=args.min_free_percent<=100 or (
            sys.platform!="darwin" and args.min_free_percent):
        p.error("choose valid storage and memory reserves")
    if not __debug__:
        p.error("enable assertions")
    if args.compiled:
        native(args)
    credit()
    exhaustive()
