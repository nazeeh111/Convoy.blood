"""Validate the published capacity receipts without generating or loading weights."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]/"results/capacity"


def read(name):
    return json.loads((ROOT/name).read_text())


def rows(name):
    return [json.loads(line) for line in (ROOT/name).read_text().splitlines()]


def check():
    receipt=read("model.json")
    assert receipt["allocated_bytes"]>=receipt["bytes"]>receipt["expert_bytes"]>receipt["physical_ram"]
    assert receipt["layers"]==28 and receipt["experts"]==224 and receipt["used"]==2
    metrics=read("first-metrics.json")
    oracle=read("independent.json")
    reference=read("reference.json")
    prompts=rows("requests.jsonl")
    outputs=sorted(rows("first.jsonl"),key=lambda r:r["id"])
    assert [r["id"] for r in outputs]==[1,2]
    assert [q["prompt"] for q in prompts]==oracle["prompts"]==reference["prompts"][:2]
    assert receipt["model"]==reference["model"]
    assert len(set(reference["prompts"]))==len(reference["samples"])==16
    assert [s["task"] for s in reference["samples"]]==list(range(16))
    assert all(len(s["ids"])==s["tokens"]==reference["limit"] for s in reference["samples"])
    assert reference["metrics"]["accepted_tokens"]==48
    ranks=0
    for i,(out,ref) in enumerate(zip(outputs,oracle["reference"],strict=True)):
        b=out["body"]
        assert out["status"]==200 and b["done"] and b["done_reason"]=="length"
        assert b["layers"]==ref["layers"]==list(range(28))*3
        assert b["token_ids"]==ref["token_ids"]==reference["samples"][i]["ids"]
        assert b["response"]==reference["samples"][i]["text"]
        assert b["routes"]==ref["routes"]
        assert list(map(len,b["routes"]))==[2*b["prompt_eval_count"]]*27+[2]*57
        for row in b["routes"]:
            assert all(0<=e<receipt["experts"] for e in row)
            assert all(a!=b for a,b in zip(row[::2],row[1::2]))
            ranks+=len(row)
    assert metrics["accepted_tokens"]==oracle["metrics"]["accepted_tokens"]==6
    assert ranks==metrics["rank_outputs"]==714
    assert metrics["completed"]==2 and metrics["failures"]==metrics["cancelled"]==0
    assert 0<metrics["decode_shared_reads"]<=metrics["decode_misses"]<=metrics["fetches"]
    assert metrics["pread_calls"]==3*metrics["fetches"]
    assert metrics["peak_rss_bytes"]<receipt["physical_ram"]
    print("verified 714 rank positions, six greedy tokens, 16 reference suffixes and file allocation")


if __name__=="__main__":
    check()
