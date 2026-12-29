"""Check the finished plot coordinates from the original request durations."""
import json
from pathlib import Path
import re
from statistics import median
import sys
from xml.etree import ElementTree

ROOT=Path(__file__).resolve().parents[1]


def check(folder,kernel):
    target,baseline=("grouped-neon","grouped") if kernel else ("span4","interleaved")
    paths=[folder/f"block{i}.jsonl" for i in (1,2,3,4)] if kernel else [folder/"trials.jsonl"]
    runs={}
    for file in paths:
        with file.open() as f:
            for line in f:
                r=json.loads(line)
                if r["arm"] not in (target,baseline):continue
                key=r["scope"],r["agents"],r["arm"],r["repeat"]
                assert key not in runs
                durations=sorted(q[-1] if kernel else q["elapsed_ns"] for q in r["samples"])
                assert len(durations)==32 and durations[0]>0
                runs[key]=r["stats"]["elapsed_ns"],durations
    assert len(runs)==256
    svg=ElementTree.parse(folder/"effects.svg")
    texts=svg.findall(".//{*}text")
    def value(text):return float(text.replace("−","-").removesuffix("%"))
    def label(x,y):
        selected=[t for t in texts if float(t.get("x"))==x and float(t.get("y"))==y]
        assert len(selected)==1
        return selected[0].text
    points={(g.get("data-scope"),int(g.get("data-lanes"))):g
            for g in svg.findall(".//{*}g") if g.get("data-scope")}
    assert len(points)==32
    for scope,left in (("engine",111),("server",627)):
        ticks=sorted((float(t.get("x")),value(t.text)) for t in texts
                     if t.get("y")=="181" and left<=float(t.get("x"))<=left+390)
        assert ticks[0][0]==left and ticks[-1][0]==left+390
        assert ticks[0][1]<0<ticks[-1][1]
        def location(change):
            return left+390*(100*change-ticks[0][1])/(ticks[-1][1]-ticks[0][1])
        rates=[]
        latency=[]
        wins=0
        for n in range(1,17):
            data=[[runs[scope,n,a,j] for j in range(4)] for a in (target,baseline)]
            def total(ix,skip):
                return sum(t for j,(t,_) in enumerate(data[ix]) if j!=skip)
            def delta(skip):return total(1,skip)/total(0,skip)-1
            rate=delta(None)
            low,_,_,high=sorted(delta(k) for k in range(4))
            element=points[scope,n]
            circle=element.find("{*}circle")
            path=element.find("{*}path")
            line=re.fullmatch(r"M([0-9.]+) ([0-9.]+)L([0-9.]+) ([0-9.]+)",path.get("d"))
            x0,y0,x1,y1=map(float,line.groups())
            assert abs(float(circle.get("cx"))-location(rate))<.006
            assert abs(x0-location(low))<.006 and abs(x1-location(high))<.006
            assert y0==y1==float(circle.get("cy")) and int(label(55,y0+5))==n
            assert abs(value(element.find("{*}text").text)-rate*100)<=.050001
            if n>=8:
                rates.append(rate)
                first,second=[sorted(v for _,durations in arm for v in durations)[121] for arm in data]
                latency.append(first/second-1)
                wins+=sum(a[0]<b[0] for a,b in zip(*data,strict=True))
        assert abs(value(label(left,699))-median(rates)*100)<.050001
        assert abs(value(label(left+160,699))-median(latency)*100)<.050001
        assert label(left+343,699)==f"{wins} / 36"
    print(target,"vs",baseline,"32 points, 64 endpoints and both summaries match individual durations")


if __name__=="__main__":
    check(ROOT/"results/swatch/performance",False)
    if len(sys.argv)>1:check(Path(sys.argv[1]),True)
