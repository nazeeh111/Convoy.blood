"""Audit import against archived capacity results, live streams and broken traces."""
from __future__ import annotations

import argparse
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import audit_log
import route_lab as lab


def encoded(docs):
    return b"".join((json.dumps(doc, separators=(",",":"))+"\n").encode() for doc in docs)


def reject(content, experts=224):
    try:
        audit_log.read(io.BytesIO(content), experts)
    except ValueError as exc:
        assert "PRIVATE" not in str(exc)
        return
    raise AssertionError("invalid local audit accepted")


def offline():
    rows, shape, batch = audit_log.capacity(ROOT)
    assert shape == dict(layers=28, top_k=2, experts=224)
    original = json.loads((ROOT/"results/capacity/independent.json").read_text())["reference"]
    for index, row in enumerate(rows):
        assert row["routes"] == original[index]["routes"] and row["layers"] == original[index]["layers"]
        assert set(row) == {"token_ids", "prompt_eval_count", "layers", "routes"}
        assert row["token_ids"] == range(3)
    assert batch == 5
    docs = [json.loads(line) for line in (ROOT/"results/capacity/first.jsonl").read_bytes().splitlines()]
    for r in docs:
        r["body"].update(response="PRIVATE", model="PRIVATE", token_ids=[99999111]*3)
    docs.reverse()
    chunks = [dict(id=r["id"], status=200, body=dict(done=False, model="PRIVATE", response="PRIVATE")) for r in docs]
    content = encoded(chunks+docs)
    assert audit_log.read(io.BytesIO(content), 224) == (rows, shape, batch)
    for bad in [b"", b"\n", b"PRIVATE", b'{"a":"PRIVATE","a":3}', bytes([255]), b"["*2000,
                content[:-2], content+content, encoded(docs*2), encoded(chunks), encoded(chunks+docs[:1]),
                encoded([next(r for r in docs if r["id"]==2)]), b" "*audit_log.MAX_BYTES+b"\n"]:
        reject(bad)
    for field, value in [("layers",[0]), ("layers",[False]*84), ("prompt_eval_count",3),
                         ("done",False), ("eval_count",False), ("token_ids",[1,2]), ("token_ids",[True]*3),
                         ("eval_count",1), ("done_reason","PRIVATE"), ("model","other"), ("error","PRIVATE")]:
        bad = deepcopy(docs)
        bad[0]["body"][field] = value
        reject(encoded(bad))
    for field, value in (("status",503),("id",True),("id",17),("body",[])):
        bad = deepcopy(docs)
        bad[0][field] = value
        reject(encoded(bad))
    for entry in ([], None, [5,5], [0,-1], [0,224], [1,True], [1,2.0], [1,2,3]):
        bad = deepcopy(docs)
        bad[0]["body"]["routes"][-2] = entry
        reject(encoded(bad))
    reject(content, 1)
    result = lab.archived((rows,shape,batch), 2, 4, 4, 100, ready=True, explain=True)
    assert result["ranks"] == 224 and result["decoder_steps"] == 4
    assert result["geometry"] == shape
    assert result["explanation"]["slowest_ns"]["isolated_saving_ns"] == 38000
    with tempfile.TemporaryDirectory() as tmp:
        def replay(*args, raw=content):
            return subprocess.run([ROOT/"convoy", "replay", *args, "--json", "--ready-groups", "--explain"],
                                  input=raw, capture_output=True, cwd=tmp, timeout=600)
        for argv in (("--example", "capacity"), ("--audit-log","-","--experts","224"),
                     ("--audit-log",ROOT/"results/capacity/first.jsonl","--experts","224")):
            run = replay(*argv)
            assert run.returncode == 0 and json.loads(run.stdout) == result, run.stderr
            assert all(x not in run.stdout for x in (b"PRIVATE", b"99999111", b"token_ids", b"routes", b"/capacity/"))
        args = ("--audit-log", "-", "--experts", "224")
        for argv in (args[:2], args[2:], (*args,"--example","language"), args):
            run = replay(*argv, raw=b"PRIVATE")
            assert run.returncode and not run.stdout and b"PRIVATE" not in run.stderr and b"Traceback" not in run.stderr
        assert not list(Path(tmp).iterdir())
    print("Replayed 224 capacity ranks via sample, file and stdin. Malformed records rejected.")


def live():
    cmd = [ROOT/"convoy","engine","--model",ROOT/"examples/cues.gguf","--lanes","2","--ctx","128",
           "--audit","--slots","4","--batch","3","--ready-groups"]
    requests = [dict(model="convoy",raw=True,prompt=p,stream=stream,options=dict(temperature=0, num_predict=5))
                for p,stream in (("France:",False), ("Translate star.",True), ("A",False))]
    run = subprocess.run(cmd,input=encoded(requests),capture_output=True,check=True,timeout=120)
    rows, shape, batch = audit_log.read(io.BytesIO(run.stdout),8)
    assert batch == 3 and len(rows) == 3 and shape == dict(layers=3, top_k=2, experts=8)
    assert [row["prompt_eval_count"] for row in rows] == [7, 15, 1]
    assert sum(len(r) for q in rows for r in q["routes"]) == json.loads(run.stderr.splitlines()[-1])["rank_outputs"]
    result = lab.archived((rows, shape, batch), 2, 4, 4, 100, ready=True, explain=True)
    process = subprocess.run([ROOT/"convoy","replay","--audit-log","-","--experts","8","--lanes","2",
                              "--explain","--ready-groups","--json"],input=run.stdout,capture_output=True,
                             check=True,timeout=180)
    assert json.loads(process.stdout) == result
    print("Replayed three live inputs with split prefill, interleaved stream fragments and an incomplete final wave.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    offline()
    if args.live:
        live()
