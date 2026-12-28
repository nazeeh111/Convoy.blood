"""Shared checks for the optional layer-ordered runtime in live audit drivers."""
import argparse


def options(parser):
    def turns(value):
        n=int(value)
        if not 0<=n<=4096:
            raise argparse.ArgumentTypeError("expected 0 to 4096 turns")
        return n
    parser.add_argument("--sweep-turns",type=turns,default=0)


def flags(turns):
    return ["--sweep-turns",str(turns)] if turns else []


def verify(metrics,lanes,turns):
    if (metrics["sweep_turns"]!=turns or metrics["turn_gap_limit"]!=lanes+turns or
        not 0<=metrics["max_turn_gap"]<=lanes+turns or
        not 0<=metrics["urgent_turns"]<=metrics["owner_turns"] or
        (not turns and metrics["urgent_turns"])):
        raise ValueError("incorrect policy, urgency counter or service bound")


def check_live():
    import json
    from pathlib import Path
    import subprocess
    root=Path(__file__).resolve().parents[1]
    cases=json.loads((root/"examples/cues.json").read_text())
    rows=[json.dumps(dict(model="convoy",raw=True,stream=False,prompt=q+":")) for q,_ in cases]
    cmd=[root/"convoy","engine","--model",root/"examples/cues.gguf","--lanes","16",
         "--ctx","128","--batch","1","--slots","2","--sync","--window-us","0",
         "--timeout-ms","300000",*flags(1)]
    run=subprocess.run(cmd,input="\n".join(rows)+"\n",text=True,capture_output=True,timeout=360)
    assert run.returncode==0,run.stderr[-1024:]
    metrics=json.loads(run.stderr.splitlines()[-1])
    verify(metrics,16,1)
    assert metrics["urgent_turns"]>0 and metrics["completed"]==len(cases)
    actual=sorted(map(json.loads,run.stdout.splitlines()),key=lambda r:r["id"])
    for i,(item,(_,target)) in enumerate(zip(actual,cases,strict=True)):
        assert item["id"]==i+1 and item["status"]==200 and item["body"]["response"]==target
        assert "shared_reads" not in item["body"]
    for mode in ("interleaved","llama"):
        error=subprocess.run([*cmd,"--mode",mode],input="",text=True,capture_output=True,timeout=30)
        assert error.returncode==2 and "requires convoy mode" in error.stderr
    print("forced oldest-first service",metrics["urgent_turns"],"turns, maximum gap",
          metrics["max_turn_gap"],"of",metrics["turn_gap_limit"])


if __name__=="__main__":
    check_live()
