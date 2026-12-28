"""Check chat streaming, prompt-cache attribution and the balanced tuning grid."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import chat_workload as chat
from measure import INPUTS,args_for,candidates,plan,settings,verify,variants


def reject(call):
    try:call()
    except (KeyError,ValueError,TypeError):return
    raise AssertionError("accepted invalid stream or metadata")


class Channel(list):
    status=200

    def start(self,path,body):
        assert body["messages"]==[{"role":"user","content":"France:"}] and body["stream"]
        assert path in ("/v1/chat/completions","/api/chat")
        self.path=path
        return self


def sse(obj):
    return b"data: "+json.dumps(obj).encode()+b"\n"


def test_streams():
    def chunk(text,finish=None):
        return sse(dict(choices=[dict(index=0,delta=dict(role="assistant",content=text),finish_reason=finish)]))
    def usage(m=6,n=20,t=26):
        return sse(dict(choices=[],usage=dict(prompt_tokens=t,completion_tokens=6,
                    prompt_tokens_details=dict(cached_tokens=m)),timings=dict(cache_n=m,prompt_n=n)))
    done=b"data: [DONE]\n"
    parts=[b": ping\n",b"\n",chunk(None),chunk("Pa"),chunk("ris"),chunk("","stop"),usage(),done]
    with patch("chat_workload.time.perf_counter_ns",side_effect=[1,101,150]):
        sample=chat.stream(Channel(parts),"France","llama-server",12,True)
    assert sample==dict(text="Paris",tokens=5,prefill=26,cached=6,reported_eval=6,first_ns=100,elapsed_ns=149)
    for bad in (parts[:-1],parts+[done],parts[:4],parts[:-2]+[usage(n=25),done],
                parts[:-2]+[usage(),usage(),done],parts[:5]+[chunk("","length"),usage(),done],
                parts[:4]+[sse(dict(error="bad"))],parts[:5]+[usage(),done]):
        reject(lambda:chat.stream(Channel(bad),"France","llama-server",12,True))
    reject(lambda:chat.stream(Channel(parts),"France","llama-server",12,False))
    a=dict(message=dict(role="assistant",content="Paris"),done=False)
    b=dict(message=dict(role="assistant",content=""),done=True,done_reason="stop",
           prompt_eval_count=26,prompt_eval_cached_count=6,eval_count=6)
    def ndjson(*rows):
        return Channel([json.dumps(r).encode()+b"\n" for r in rows])
    full=chat.stream(ndjson(a,b),"France","ollama",12,False)
    assert full["cached"]==6 and full["tokens"]==5 and full["reported_eval"]==6
    for rows in ((b,),(a,),(a,b,b),(a,dict(b,eval_count=5)),(a,dict(b,done_reason="length"))):
        reject(lambda:chat.stream(ndjson(*rows),"France","ollama",12,False))
    local=chat.stream(ndjson(a,dict(b,eval_count=5)),"France","convoy",12,False)
    assert local["cached"]==0 and local["reported_eval"]==5
    verify([0],[dict(local,task=0)],chat=True)
    reject(lambda:verify([0],[dict(local,task=0,prefill=7)],chat=True))
    reject(lambda:verify([0],[dict(local,task=0)]))
    assert all(chat.length(q)==len(q.encode())+20 for q,_ in INPUTS)


def grid():
    counts={"convoy":20,"interleaved":4,"ollama":3,"llama-batch":4,"llama-server":8}
    args=SimpleNamespace(agents=[1,8],scopes=["engine","server"],modes=None,with_ollama=True,
                         range_tuning=True,chat=True,tasks=24,tuning=None,calibrate=True,repeats=2)
    seen=Counter()
    for scope,mode,n,key,repeat,order in plan(args):
        assert sorted(order)==list(range(24,32))
        seen[scope,mode,key,n,repeat]+=1
    assert sum(seen.values())==len(seen)==252
    for scope in args.scopes:
        for mode in variants(scope,True):
            commands=set()
            keys=candidates(mode,True,chat=True)
            for key in keys:
                cmd=args_for(mode,8,settings(mode,key),"cues",False,chat=True,scope=scope)
                assert all(seen[scope,mode,key,n,i]==1 for n in (1,8) for i in (0,1))
                assert ("--hex-prompts" in cmd)==(mode=="llama-batch")
                assert ("--cache-prompt" in cmd)==key.endswith("-reuse")
                if mode in ("convoy","interleaved"):
                    assert ("--chat-template" in cmd)==(scope=="server")
                    assert cmd[cmd.index("--batch")+1]==(64 if key.endswith("-b64") else 16)
                commands.add(tuple(cmd))
            assert len(keys)==len(commands)==counts[mode]


if __name__=="__main__":
    test_streams()
    grid()
    print("verified 252 chat calibration trials, cached and fresh streams, EOS and malformed replies")
