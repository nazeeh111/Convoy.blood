"""Validate the metadata-only planner against a real file and live allocations."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BINARY = os.environ.get("CONVOY_TEST_BINARY", ROOT / "convoy")
MODEL = ROOT / "examples/cues.gguf"
SLOT = 3 * 64 * 64 * 4
PER_TOKEN = 3 * 2 * 2 * (32 + 32)


def invoke(mode, flags, code=0, path=MODEL, data=""):
    run = subprocess.run([BINARY, mode, "--model", path, *map(str, flags)],
                         input=data, capture_output=True, text=True, timeout=60)
    assert run.returncode == code, (mode, flags, run.returncode, run.stdout, run.stderr)
    return run


def check():
    opts = ["--lanes",4,"--ctx",128,"--slots",64,"--cache-mib",1,"--kv-mib",1,
            "--cache-layout","planes","--read-span",16]
    plan = json.loads(invoke("inspect", opts).stdout)
    assert plan["architecture"] == "qwen3moe"
    assert (plan["layers"],plan["experts"],plan["top_k"]) == (3,8,2)
    assert plan["file_bytes"] == MODEL.stat().st_size
    assert plan["expert_bytes"] == SLOT * 3 * 8
    assert plan["other_file_bytes"] + plan["expert_bytes"] == plan["file_bytes"]
    assert plan["slots"] == 21 and plan["slot_bytes"] == SLOT
    assert plan["cache_bytes"] == 21*SLOT <= plan["cache_limit_bytes"] < 22*SLOT
    assert plan["effective_span"] == 8 and plan["requested_span"] == 16
    assert plan["turn_gap_limit"] == 4
    assert json.loads(invoke("inspect",opts+["--sweep-turns",32]).stdout)["turn_gap_limit"] == 36
    assert plan["padded_context"] == 256 and plan["kv_bytes_per_token"] == PER_TOKEN
    assert plan["kv_known"] and plan["kv_estimate_bytes"] == 256 * 4 * PER_TOKEN
    assert plan["within_limits"] and not plan["problem"]
    request = dict(model="convoy", raw=True, prompt="France:", stream=False)
    live = invoke("engine", opts, data=json.dumps(request)+"\n")
    stats = json.loads(live.stderr.splitlines()[-1])
    assert stats["cache_bytes"] == plan["cache_bytes"] and stats["cache_bands"] == 3
    assert "Paris" in live.stdout and stats["completed"] == 1
    assert not plan["adaptive_reads"] and not stats["adaptive_reads"] and stats["adaptive_span"] == 0
    for flags, requested, effective in (([], 4, 4), (["--slots", 1], 4, 1),
                                          (["--read-span", 1], 1, 1), (["--read-span", 16], 16, 8)):
        adaptive = json.loads(invoke("inspect", ["--adaptive-reads", *flags]).stdout)
        assert adaptive["adaptive_reads"] and adaptive["requested_span"] == requested
        assert adaptive["effective_span"] == effective
    for mode in ("llama", "interleaved"):
        for what in ("inspect", "engine", "serve"):
            error = invoke(what, ["--mode", mode, "--adaptive-reads"], 2)
            assert not error.stdout and "adaptive reads require convoy mode" in error.stderr

    # Each additional lane charges a full padded private context. Only
    # complete expert groups may occupy the remainder of the shared cap.
    combined = ["--slots",64,"--ctx",128,"--payload-mib",1,"--lanes",2,"--read-span",16]
    smaller = json.loads(invoke("inspect",combined).stdout)
    base = plan["other_file_bytes"]+256*2*PER_TOKEN
    assert smaller["payload_limit_bytes"]==1048576
    assert smaller["minimum_payload_bytes"]==base+SLOT
    assert smaller["slots"]==smaller["effective_span"]==6
    assert smaller["max_lanes_at_context"]==3 and smaller["max_context_at_lanes"]==256
    assert smaller["estimated_payload_bytes"]==base+6*SLOT<=1048576<base+7*SLOT
    reply = invoke("engine",combined,data=json.dumps(request)+"\n")
    assert json.loads(reply.stderr.splitlines()[-1])["cache_bytes"]==6*SLOT and "Paris" in reply.stdout
    for flags in (["--ctx",128,"--lanes",4],["--mode","llama","--ctx",128,"--lanes",1]):
        rejected = json.loads(invoke("inspect",flags+["--payload-mib",1],3).stdout)
        assert not rejected["within_limits"] and rejected["minimum_payload_bytes"]>1048576
        for mode in ("engine","serve"):
            error=invoke(mode,flags+["--payload-mib",1],2)
            assert not error.stdout and "--payload-mib" in error.stderr and "listener" not in error.stderr
    over = ["--lanes",4,"--ctx",257,"--kv-mib",1]
    rejected = json.loads(invoke("inspect", over, 3).stdout)
    assert not rejected["within_limits"] and rejected["padded_context"] == 512
    assert rejected["kv_estimate_bytes"] == 4*512*PER_TOKEN > rejected["kv_limit_bytes"]
    for mode in ("engine", "serve"):
        error = invoke(mode, over, 2)
        assert not error.stdout and rejected["problem"] in error.stderr
        assert "listener" not in error.stderr
    ref = json.loads(invoke("inspect", ["--mode","llama"]).stdout)
    assert ref["slots"] == ref["cache_bytes"] == ref["effective_span"] == 0
    assert ref["within_limits"]
    # An absent head count is not permission to assume zero KV bytes.
    # Exercise the metadata parser on a disposable derivative, never the input.
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "unknown.gguf"
        key = b"qwen3moe.attention.head_count"
        raw = MODEL.read_bytes()
        assert raw.count(key) == 2
        bad.write_bytes(raw.replace(key,b"x"+key[1:]))
        unknown = json.loads(invoke("inspect", [], path=bad).stdout)
        assert not unknown["kv_known"] and unknown["within_limits"]
        assert unknown["estimated_payload_bytes"]==unknown["minimum_payload_bytes"]==0
        limit = ["--payload-mib",64]
        assert not json.loads(invoke("inspect",limit,3,bad).stdout)["within_limits"]
        assert "cannot verify" in invoke("engine",limit,2,bad).stderr
        cap = ["--kv-mib", 1]
        assert not json.loads(invoke("inspect",cap,3,bad).stdout)["within_limits"]
        assert "cannot verify" in invoke("engine",cap,2,bad).stderr
        bad.write_bytes(raw[:8192])
        assert not invoke("inspect", [], 2, bad).stdout
        # Cues ends with a dense projection. All expert banks are complete,
        # but even one missing dense byte must fail preflight.
        bad.write_bytes(raw[:-1])
        for mode in ("inspect","serve","engine"):
            error=invoke(mode,[],2,bad)
            assert not error.stdout and "truncated GGUF tensor output.weight" in error.stderr
        bad.write_bytes(raw+b"extra")
        extra=json.loads(invoke("inspect",[],path=bad).stdout)
        assert extra["expert_bytes"]==plan["expert_bytes"]
        assert extra["other_file_bytes"]==plan["other_file_bytes"]+5
    print("GGUF metadata, cache allocation, context padding, KV refusal and malformed input passed")


if __name__ == "__main__":
    check()
