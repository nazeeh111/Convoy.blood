"""Check the matched history plan without loading a model or training framework."""
from __future__ import annotations

from collections import Counter,defaultdict
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from swatch_runs import ARMS,CAL,LABEL,command,histories,plan,select,text,check
from swatch import split
from measure import result


def must_fail(call):
    try:call()
    except ValueError:return
    raise AssertionError("invalid condition accepted")


def main():
    development,test=histories()
    for pool,expected in ((development,"dev"),(test,"test")):
        assert all(split(c.a)==split(c.b)==expected and len(c.input_ids())==61 for c in pool)
    assert len(set(development))==8 and len(set(test))==128
    assert text([65,66,48,49,50,51])=="AB0123"
    for invalid in ([],[4,65],[65]*7,[256]):
        must_fail(lambda:text(invalid))
    cal=list(plan(True))
    assert len(cal)==44
    groups=Counter()
    rows=[]
    for s,arm,n,key,rep,ids in cal:
        assert n in (1,8) and sorted(ids)==list(range(8))
        groups[s,arm,n,key,rep]+=1
        rows.append(dict(scope=s,arm=arm,tuning=key,
                         tasks_per_hour=(2 if key==CAL[s,arm][-1] else 1)))
    assert len(groups)==44 and all(x==1 for x in groups.values())
    assert set(groups)=={(s,a,n,k,i) for (s,a),keys in CAL.items() for k in keys
                         for n in (1,8) for i in range(2)}
    winners=select(rows)
    assert winners=={k:v[-1] for k,v in CAL.items()}
    must_fail(lambda:select(rows[:-1]))

    trials=list(plan(False,winners))
    assert len(trials)==576
    cells=defaultdict(list)
    orders={}
    commands={}
    for item in trials:
        scope,arm,n,key,rep,ids=item
        assert 1<=n<=16 and sorted(ids)==list(range(32*rep,32*(rep+1)))
        cells[scope,arm,n].extend(ids)
        assert orders.setdefault((n,rep),ids)==ids
        mode,cmd=command(item,LABEL)
        assert LABEL in cmd and not any(str(t).startswith("/") for t in cmd)
        commands[scope,n,rep,arm]=cmd
        if arm in ("convoy","interleaved","span4"):
            assert int(cmd[cmd.index("--slots")+1])==4
            assert int(cmd[cmd.index("--window-us")+1])==0
            assert int(cmd[cmd.index("--batch")+1])==64
            assert "--sync" in cmd and "--sweep-turns" not in cmd
            assert ("--read-span" in cmd)==(arm=="span4")
        else:
            assert key==winners[scope,arm]
            if arm=="llama-batch":assert cmd[-3:]==[7,1,"--hex-prompts"]
            if arm=="llama-server":assert "--cache-prompt" in cmd
    assert set(cells)=={(s,a,n) for s,arms in ARMS.items() for a in arms for n in range(1,17)}
    assert all(sorted(v)==list(range(128)) for v in cells.values())
    for n,rep in orders:
        for scope in ARMS:
            def arm(name):return commands[scope,n,rep,name]
            interleaved=arm("interleaved").copy()
            interleaved[interleaved.index("--mode")+1]="convoy"
            assert interleaved==arm("convoy")
            grouped=arm("span4").copy()
            idx=grouped.index("--read-span")
            assert grouped[idx+1]==4
            del grouped[idx:idx+2]
            assert grouped==arm("convoy")

    # A synthetic validation case never enters the timed files.
    case=next(c for c in trials if c[1]=="llama-batch")
    scope,arm,n,key,rep,ids=case
    mode,cmd=command(case,LABEL)
    answers=[c.answer for c in test]
    samples=[dict(task=i,text=test[i].answer,prefill=61,elapsed_ns=1000,first_ns=500,
                  reported_eval=6,cached=0,tokens=6) for i in ids]
    stats=dict(completed=32,accepted_tokens=192,elapsed_ns=64000,peak_rss_bytes=300000)
    row=result(scope,mode,n,key,rep,ids,stats,samples,{},cmd)
    row.update(arm=arm,correct=32)
    check(row,case,test,answers)
    for delta in (dict(correct=31),dict(cmd=[]),dict(samples=samples[:-1]),dict(tasks_per_hour=1),
                  dict(order=ids[::-1])):
        must_fail(lambda:check(dict(row,**delta),case,test,answers))
    altered=json.loads(json.dumps(row))
    altered["samples"][0]["text"]="AAAAAA" if samples[0]["text"]!="AAAAAA" else "BBBBBB"
    must_fail(lambda:check(altered,case,test,answers))
    print(len(cal),"calibration and",len(trials),"evaluation settings checked over",len(cells),"cells")


if __name__=="__main__":main()
