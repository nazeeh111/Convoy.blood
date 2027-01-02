"""Recompute model payload sizes, independent oracle fingerprints and route shapes."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from architectures import CASES, KINDS, prompts

# Independent block accounting. Each value is (elements, bytes) per GGML block.
BLOCKS={"F32":(1,4),"F16":(1,2),"BF16":(1,2),"Q4_0":(32,18),"Q4_1":(32,20),
        "Q5_0":(32,22),"Q5_1":(32,24),"Q8_0":(32,34),"Q2_K":(256,84),
        "Q3_K":(256,110),"Q4_K":(256,144),"Q5_K":(256,176),"Q6_K":(256,210)}


def fingerprint(value):
    payload=json.dumps(value,sort_keys=True,separators=(",",":")).encode()
    return hashlib.sha256(payload).hexdigest()


def check(folder,neon_file=None,*,adaptive=False,progress=False):
    records=folder/"cases.routes.jsonl"
    source="progress.json" if progress else ("adaptive.json" if adaptive else "cases.json")
    doc=json.loads((neon_file or folder/source).read_text())
    assert doc.get("progress_order",False) is progress
    assert bool(doc.get("adaptive_reads"))==adaptive
    assert bool(doc.get("f32_neon"))==(neon_file is not None)
    assert doc["routes"]==hashlib.sha256(records.read_bytes()).hexdigest()
    cases=doc["cases"]
    assert len(cases)==len(CASES)==15
    assert set(BLOCKS)==set(KINDS)=={row["shape"]["precision"] for row in cases}
    assert {row["shape"]["arch"] for row in cases}=={"qwen3moe","olmoe","llama"}
    assert {row["shape"]["top"] for row in cases}=={1,2,4,8,16}
    assert len({row["sha256"] for row in cases})==len(cases)
    questions=prompts()
    assert len(set(questions))==doc["prompts"]==16 and doc["limit"]==6
    assert doc["input_sha256"]==fingerprint(questions)
    counts=Counter()
    for model,case,truth in zip(CASES,cases,map(json.loads,records.read_text().splitlines()),strict=True):
        assert case["shape"]==model._asdict() and case["sha256"]==truth["model"]
        block,size=BLOCKS[model.precision]
        assert model.width%block==model.hidden%block==0
        stride=3*model.width*model.hidden//block*size
        assert case["expert_bytes"]==stride*model.experts*model.layers
        assert case["expert_bytes"]<case["file_bytes"]<=4*2**20
        assert case["kv_per_token"]==128*model.layers*model.kv
        k=model.top
        ref=truth["rows"]
        assert case["reference"]==fingerprint(ref)
        ranks=tokens=0
        for prompt,r in zip(questions,ref,strict=True):
            ids=r["token_ids"]
            assert len(ids)<=6 and all(0<=t<260 for t in ids)
            tokens+=len(ids)
            # One prefill graph is followed by one graph per accepted input.
            # A hard length cap skips the last decode graph.
            steps=min(6,len(ids)+1)
            assert r["layers"]==list(range(model.layers))*steps
            for j,(layer,row) in enumerate(zip(r["layers"],r["routes"],strict=True)):
                positions=len(prompt.encode()) if j<model.layers-1 else 1
                assert len(row)==k*positions,(model,prompt,layer,len(row),positions)
                ranks+=len(row)
                for off in range(0,len(row),k):
                    selected=row[off:off+k]
                    assert len(set(selected))==k and all(0<=e<model.experts for e in selected)
        assert ranks==case["ranks"] and tokens==case["accepted"]
        def private_vectors(items):
            # One GGML fallback for the last singleton of each 8-wide tile.
            return 3*sum(c-int(c%8==1) for row in items for route in row["routes"]
                         for c in Counter(route).values())
        enabled=bool(neon_file and model.precision=="F32")
        expected_http=private_vectors([ref[0],ref[8]]) if enabled else 0
        assert case.get("http_neon_vectors",0)==expected_http
        assert case["http"]==2
        counts.update(tokens=tokens,ranks=ranks,http=case["http"])
        for run,layout in zip(case["trials"],((1,1,1,0),(16,4,4,0 if progress else 32)),strict=True):
            assert tuple(run[key] for key in ("lanes","slots","span","sweep_turns"))==layout
            assert run["fingerprint"]==case["reference"]
            assert run["cache_bytes"]==run["slots"]*stride
            assert 0<run["gap"]<=run["lanes"]+run["sweep_turns"]
            assert 0<=run["shared"]<=run["fetches"]<=ranks
            assert 0<=run["merged"]<run["fetches"]
            vectors=run.get("neon_vectors",0)
            assert bool(vectors)==enabled and vectors<=3*ranks and vectors%3==0
            if run["lanes"]==1:
                assert run["merged"]==run["shared"]==0
                assert vectors==(private_vectors(ref) if enabled else 0)
            elif not adaptive:assert run["merged"]>0 and run["shared"]>0
            if progress:
                assert run["progress_order"] and run["ready_groups"] and run["deadline_order"]
                assert not run["layer_turns"] and 0<=run["tight_turns"]<=run["owner_turns"]
            if adaptive:
                assert run["adaptive_reads"] and 1<=run["adaptive_span"]<=run["adaptive_peak_span"]<=run["span"]
                assert run["adaptive_grace_ns"]<=100000 and run["adaptive_stall_permille"]<=1000
                assert 0<=run["adaptive_stall_ns"]<=run["adaptive_active_ns"]
                assert run["read_ns"]==run["adaptive_stall_ns"]+run["overlapped_read_ns"]
                assert 0<=run["adaptive_overlapped_groups"]<=run["adaptive_grouped_reads"]<=run["merged"]
                assert run["adaptive_fast_windows"]+run["adaptive_slow_windows"]<=run["owner_turns"]//4
                assert run["adaptive_increases"]<=run["adaptive_slow_windows"]
                assert run["adaptive_decreases"]<=run["adaptive_fast_windows"]
                if run["lanes"]==1:
                    assert not (run["adaptive_increases"] or run["adaptive_wait_calls"] or run["adaptive_decreases"])
    assert counts==Counter(ranks=40325,tokens=644,http=30)
    print(len(cases),"GGUF fixtures, 30 engine trials, 30 streams, 40,325 ranks and 644 IDs per policy")


if __name__=="__main__":
    check(ROOT/"results/graphs",Path(sys.argv[1]) if len(sys.argv)>1 else None)
    if len(sys.argv)==1:check(ROOT/"results/graphs",adaptive=True)
