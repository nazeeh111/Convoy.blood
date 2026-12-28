"""Validate the metadata-only planner against a real file and live allocations."""
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "examples/cues.gguf"
SLOT = 3 * 64 * 64 * 4
PER_TOKEN = 3 * 2 * 2 * (32 + 32)


def invoke(mode, flags, code=0, path=MODEL, data=""):
    run = subprocess.run([ROOT/"convoy", mode, "--model", path, *map(str, flags)],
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
