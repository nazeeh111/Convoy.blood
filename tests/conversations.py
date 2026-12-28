"""Check unrelated raw inputs and multi-turn histories outside the Cues examples.

This is a behavioral equivalence test. The fixture's answers to unseen prompts
are deliberately not scored as natural-language answers.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse
import scheduling
import json
from pathlib import Path
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from measure import digest,INPUTS
from parity import fingerprint,invoke,oracle,trial
from prompt_reference import independent,required,shape
from wire import server,convoy_cmd

MODEL="examples/cues.gguf"
LIMIT=8
CASES=[
    ("geometry","Sides of a triangle?","three","Count the corners"),
    ("forestry","Name a conifer","pine","Which climate?"),
    ("music","A wind instrument?","oboe","What reed?"),
    ("art","Name a pigment","umber","Mix it with blue"),
    ("travel","A port in Spain?","Bilbao","Name the river"),
    ("poetry","A word for day?","dawn","A rhyme, please"),
    ("physics","What is c?","light speed","Give its units"),
    ("software","A stable sort?","merge","Memory cost?"),
    ("astronomy","A Jovian moon?","Io","Volcanoes?"),
    ("language","Chat in French","bonjour","Réponds en français"),
    ("food","A bean dish?","chili","Leave out salt"),
    ("math","Approximate π","3.14","Two more digits"),
    ("biology","A cell organelle?","nucleus","What's inside?"),
    ("sport","A court sport?","tennis","Doubles rules"),
    ("maps","Capital of Japan?","東京","Transit advice"),
    ("data","Return a label","left","Escape the word \"right\""),
]


def messages(case):
    return [dict(role=role,content=text) for role,text in
            zip(("system","user","assistant","user"),case,strict=True)]


def render(case):
    turns=messages(case)
    return "".join("<|im_start|>"+t["role"]+"\n"+t["content"]+"<|im_end|>\n"
                   for t in turns)+"<|im_start|>assistant\n"


def signatures(rows):
    observations=[]
    for i,r in enumerate(rows):
        assert r["id"]==i+1 and r["status"]==200
        body=r["body"]
        assert body["done"] and body["eval_count"]==len(body["token_ids"])
        observations.append({k:body[k] for k in ("response","token_ids","prompt_eval_count","done_reason")})
    return observations


def run(span=1,layout="slots",sweep=0):
    n=len(CASES)
    prompts=[case[1]+" "+case[3] for case in CASES]
    assert len(set(prompts))==n and not set(prompts)&{cue+":" for cue,_ in INPUTS}
    assert max(len(p.encode()) for p in prompts)<64
    targets,_=oracle(MODEL,prompts,LIMIT,64)
    raw=trial(MODEL,prompts,targets,"convoy",n,64,LIMIT,1,False,1,sweep=sweep)
    assert raw["match"]==fingerprint(targets)
    assert len({tuple(t["token_ids"]) for t in targets})>1
    options=dict(temperature=0,num_predict=LIMIT)
    rendered=[json.dumps(dict(model="convoy",raw=True,stream=False,prompt=render(c),
                              options=options)) for c in CASES]
    args=["build/convoy","engine","--model",MODEL,"--audit","--ctx",256,"--batch",16,
          "--timeout-ms",300000]
    ref,refs=invoke([*args,"--mode","llama","--lanes",1],rendered)
    expected=signatures(ref)
    assert refs["completed"]==n and len({tuple(r["token_ids"]) for r in expected})>1
    truth=independent(MODEL,[render(c) for c in CASES],16,LIMIT)
    for case,row,answer in zip(CASES,truth,expected,strict=True):
        shape(render(case),row,16,LIMIT)
        assert answer["token_ids"]==row["token_ids"]
        assert answer["prompt_eval_count"]==row["prompt_eval_count"]
    opts=["--read-span",str(span),"--cache-layout",layout,*scheduling.flags(sweep)]
    batch,actual=invoke([*args,"--mode","convoy","--lanes",n,"--slots",span,*opts],rendered)
    assert signatures(batch)==expected
    chat=[json.dumps(dict(model="convoy",messages=messages(c),options=options,stream=False)) for c in CASES]
    structured,metrics=invoke([*args,"--mode","convoy","--lanes",n,"--slots",span,*opts,
                               "--chat","--chat-template","model"],chat)
    assert metrics["completed"]==n and metrics["rank_outputs"]==actual["rank_outputs"]
    for row,rendered_reply,reply in zip(truth,batch,structured,strict=True):
        assert reply["status"]==200 and reply["body"]["done"]
        assert reply["body"]["message"]["content"]==rendered_reply["body"]["response"]
        for entry in (rendered_reply,reply):
            assert required(row)=={k:entry["body"][k] for k in row}
    assert actual["decode_shared_reads"]>0
    scheduling.verify(actual,n,sweep)
    cmd=convoy_cmd("convoy",n)
    cmd[cmd.index("--ctx")+1]="256"
    if span>1:cmd[cmd.index("--slots")+1]=str(span)
    cmd.extend(["--timeout-ms","300000",*opts])
    with server(cmd,n,startup=360) as (clients,ctrl,_):
        barrier=threading.Barrier(n)
        def work(i):
            for turn in range(2):
                index=(i+7*turn)%n
                target=expected[index]
                streaming=(i+turn)%2==0
                body=dict(model="convoy",messages=messages(CASES[index]),options=options,stream=streaming)
                barrier.wait(timeout=360)
                if streaming:
                    response=clients[i].start("/api/chat",body)
                    assert response.status==200
                    parts=[json.loads(line) for line in response if line.strip()]
                else:
                    parts=[clients[i].json("/api/chat",body)]
                assert parts and parts[-1]["done"] and sum(x["done"] for x in parts)==1
                assert all(x["message"]["role"]=="assistant" for x in parts)
                assert "".join(x["message"]["content"] for x in parts)==target["response"]
                assert parts[-1]["prompt_eval_count"]==target["prompt_eval_count"]
                assert parts[-1]["eval_count"]==len(target["token_ids"])
                assert parts[-1]["done_reason"]==target["done_reason"]
        with ThreadPoolExecutor(max_workers=n) as pool:
            list(pool.map(work,range(n)))
        live=ctrl.json("/metrics")
        assert live["completed"]==2*n and live["failures"]==live["cancelled"]==live["rejected"]==0
        scheduling.verify(live,n,sweep)
    if span>1:assert actual["merged_fetches"]>0 and live["merged_fetches"]>0
    if span>1 and layout=="planes":assert live["contiguous_reads"]>0
    return dict(span=span,layout=layout,sweep_turns=sweep,model=digest(MODEL),input_source="tests/conversations.py",cases=n,
                raw=dict(reference="unmodified llama.cpp one sequence",match=raw["match"],
                         ordered_ranks=raw["metrics"]["rank_outputs"],
                         accepted=raw["metrics"]["accepted_tokens"],
                         decode_shared_reads=raw["metrics"]["decode_shared_reads"]),
                chat=dict(reference="independent llama.cpp and one-lane mmap with separately rendered ChatML",
                          match=fingerprint(expected),rank_reference=fingerprint(truth),
                          ordered_ranks=actual["rank_outputs"],turns_per_history=4,
                          distinct_outputs=len({tuple(x["token_ids"]) for x in expected}),
                          accepted=actual["accepted_tokens"],decode_shared_reads=actual["decode_shared_reads"],
                          streamed=n,nonstreamed=n,completed=live["completed"],
                          max_turn_gap=live["max_turn_gap"],http_shared_decode_reads=live["decode_shared_reads"]))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache-layout",choices=["slots","planes"],default="slots")
    parser.add_argument("--read-span",type=int,default=1,choices=range(1,17))
    scheduling.options(parser)
    args=parser.parse_args()
    print(json.dumps(run(args.read_span,args.cache_layout,args.sweep_turns),indent=2))
