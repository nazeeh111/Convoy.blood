"""Independent enumeration of paths, layer masks and price terms on tiny cases."""
from __future__ import annotations

from itertools import product
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import path_bounds as calc
from branch_oracle import exact,Position


def brute(frames,prices,metric):
    """Enumerate every allowed per-lane path, without shortest paths."""
    n=len(frames[0].lanes)
    def cost(mask):
        if metric=="loads":return mask.bit_count()
        # Minimum number of legal adjacent runs by checking every partition.
        if mask==0:return 0
        k=(mask&-mask).bit_length()-1
        return min(1+cost(mask^run) for size in range(1,5)
                   if (run:=((1<<size)-1)<<k)&mask==run)
    def charged(wave,i,flags):
        start=24*((n+1)*wave+i)
        return sum(prices[start+l*8+e] for l in range(3) for e in range(8) if flags[l]>>e&1)
    def totals(i,pos,w,subtotal):
        if w==len(frames):
            if pos==len(frames):yield subtotal
            return
        for left,right,start,needed in frames[w].lanes[i]:
            if left==pos:
                amount=charged(w,i,needed)-charged(w,n,start)
                yield from totals(i,right,w+1,subtotal+amount)
    result=sum(min(totals(i,0,0,0)) for i in range(n))
    for w,f in enumerate(frames):
        for l,options in enumerate(f.possible):
            values=[]
            for union in options:
                only=[0,0,0]
                only[l]=union
                adjusted=charged(w,n,only)-sum(charged(w,i,only) for i in range(n))
                values.append(256*cost(union)+adjusted)
            result+=min(values)
    return result


def random_path(rng,length,keys):
    base=[tuple(sum(1<<e for e in rng.sample(range(keys),2)) for l in range(3))
          for j in range(length)]
    result=[]
    for j in range(length):
        prefixes=[base[j]]
        for k in range(1,rng.randint(0,min(3,length-1-j))+1):
            prefixes.append(tuple(x|y for x,y in zip(prefixes[-1],base[j+k],strict=True)))
        result.append(Position(tuple(prefixes)))
    return result


def reject(call):
    try:call()
    except ValueError:return
    raise AssertionError("bad proof accepted")


def main():
    rng=random.Random(913177)
    trials=0
    improved=0
    for sample in range(96):
        n=1+sample%4
        keys=rng.choice((2,3,4,5,8))
        length=rng.randint(3,6)
        paths=[random_path(rng,length,keys) for _ in range(n)]
        frames,lower=calc.prepare(paths)
        optima,_=exact(paths)
        profile=length*(n+1)*24
        for metric in calc.OBJECTIVES:
            init=calc.evaluate(frames,metric,[0]*profile)
            assert init==256*getattr(lower,metric)
            prices=[rng.randrange(30) for _ in range(profile)]
            raw=calc.evaluate(frames,metric,prices)
            assert raw==brute(frames,prices,metric)
            start=[[1]*length for _ in range(n)]
            high=calc.score(paths,start,metric)
            chosen=calc.polish(paths,start,metric)
            better=calc.score(paths,chosen,metric)
            assert (raw+255)//256<=getattr(optima,metric)<=better<=high
            improved+=int(better<high)
            bad=[x[:] for x in chosen]
            bad[0][0]=0
            reject(lambda:calc.score(paths,bad,metric))
            bad[0][0]=5
            reject(lambda:calc.score(paths,bad,metric))
            reject(lambda:calc.evaluate(frames,metric,prices[:-1]))
            prices[-1]=-1
            reject(lambda:calc.evaluate(frames,metric,prices))
            trials+=1
    assert improved>0
    # A legal draft on one lane can become infeasible when the other
    # lane advances away from a needed expert. Check coverage at every wave.
    a,b=(3,3,3),(12,12,12)
    paths=[(Position((a,(15,15,15))),Position((b,))),
           (Position((a,)),Position((b,)))]
    reject(lambda:calc.score(paths,[[2,0],[1,1]],"loads"))
    print(trials,"independent price and interval checks,",improved,"strict schedule improvements")


if __name__=="__main__":main()
