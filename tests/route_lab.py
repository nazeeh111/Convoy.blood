"""Exercise bundled, private and unequal workloads and verify the robust fixed choice."""
from __future__ import annotations

import argparse
from copy import deepcopy
from fractions import Fraction
from itertools import combinations, product
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import route_lab as lab
from extents import anchored
from policy_model import segment, simulate


def reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("missed a malformed replay")


def costs():
    # Single decoder row, one wide read, no idle or wait. One cohort
    # cannot enter an expensive band before its first dispatch.
    seq = [[(1, 0, 3, 2)], []]
    for name in lab.PROFILES:
        for adaptive, width in product((True, False), (1, 3, 4)):
            arm = dict(adaptive=adaptive, width=width, window=0)
            log, m, t = simulate(seq, 1, name, arm, 4)
            assert not log and m["rank_outputs"] == 4 and not t["completion"][1]
            assert m["max_turn_gap"] == 1 and t["wait_ns"] == t["idle_ns"] == 0
            assert t["completion"][0] == m["elapsed_ns"] == 20_000+m["read_ns"]
            if not adaptive and width == 4:
                assert m["read_batches"] == 1 and m["read_ns"] == 2000
    # No bitmap allocation based on a large expert ID. A cold hole
    # or a resident key always breaks a run.
    for count in range(1, 8):
        for positions in combinations(range(7), count):
            for key, width in product(positions, range(1, 6)):
                mask = anchored(sum(1 << k for k in positions), key, width)
                first, size = segment({k+10**9 for k in positions}, key+10**9, width)
                assert first-10**9 == (mask & -mask).bit_length()-1 and size == mask.bit_count()
    bad = dict(width=1, window=0, adaptive=True)
    for wave in ([], [[]], [[(1, 2)]], [[(1, 2), (1, 1)]], [[(1, 2), (3,)]]):
        reject(lambda:simulate(wave, 2, "startup", bad, 1))


def scores():
    rng = random.Random(20583)
    for size in range(2, 18):
        names = ["fixed-"+str(i)+"-0" for i in range(1, size)]+["adaptive"]
        arms = dict.fromkeys(names)
        for _ in range(16):
            grid = {p:{name:dict(elapsed_ns=rng.randrange(40, 100), slowest_ns=rng.randrange(1, 41))
                       for name in names} for p in lab.PROFILES}
            actual = lab.score(grid, arms)
            expected = {}
            for name in names:
                ratios = []
                for cell in grid.values():
                    for k in ("elapsed_ns","slowest_ns"):
                        fastest = min(cell[c][k] for c in names[:-1])
                        ratios.append(Fraction(cell[name][k]-fastest, fastest))
                expected[name] = max(ratios)
                assert actual["worst_extra_pct"][name] == float(100*expected[name])
            assert actual["fixed"] == min(names[:-1], key=expected.get)
            for name, point in actual["limiting_case"].items():
                cell, metric = grid[point["profile"]], point["metric"]
                base = cell[point["fixed"]][metric]
                assert point["fixed"] != "adaptive" and base == min(cell[k][metric] for k in names[:-1])
                assert Fraction(cell[name][metric]-base, base) == expected[name]
            del grid["warm"]["adaptive"]
            reject(lambda:lab.score(grid, arms))
    print("256 exact comparisons across all profiles, including 16 fixed candidates.")


def ragged():
    rows = json.loads((ROOT/"results/graphs/deadline-feedback.json").read_text())["references"]["language"]
    plan = dict(layers=3, experts=8, top_k=2, slots=3, effective_span=3, lanes=3)
    selected = deepcopy(rows[:5])
    for row, steps in zip(selected, [1, 0, 2, 7, 4], strict=True):
        trim = 3*(7-steps)
        row["token_ids"] = row["token_ids"][:steps+1]
        if trim:
            row["routes"] = row["routes"][:-trim]
            row["layers"] = row["layers"][:-trim]
    groups = lab.decode_waves(selected, plan, 32)
    assert [[len(seq) for seq in g] for g in groups] == [[3, 0, 6], [21, 12, 0]]
    result = lab.analyze(selected, plan, 32, 0)
    assert result["active"] == 4 and result["tasks"] == 5 and result["ranks"] == 84
    assert result["decoder_steps"] == 14 and result["waves"] == 2 and result["clock"] == "synthetic"
    for group in result["costs"].values():
        assert len(group) == 7
        for outcome in group.values():
            assert outcome["wait_ns"] == 0 and outcome["elapsed_ns"] >= outcome["slowest_ns"] > 0
            assert outcome["read_ns"]+outcome["idle_ns"]+84*5000 == outcome["elapsed_ns"]
            assert 0 < outcome["gap"] <= 3
    assert lab.analyze(selected[1:2], plan, 32, 100)["status"] == "empty"
    for field in ("token_ids","layers","routes"):
        broken = deepcopy(selected)
        broken[-1][field] = []
        reject(lambda:lab.decode_waves(broken, plan, 32))
    again = deepcopy(selected)
    for i, row in enumerate(again):
        row["response"] = "NEVER IN OUTPUT "+str(i)
        row["token_ids"] = [12]*len(row["token_ids"])
    assert result == lab.analyze(again, plan, 32, 0)
    print("Empty and ragged decode tails retained their real lane positions. Private text and IDs excluded.")


def cli(live):
    exe = ROOT/"convoy"
    with tempfile.TemporaryDirectory() as tmp:
        def read(*args):
            return json.loads(subprocess.check_output([exe,*map(str,args),"--json"],cwd=tmp,timeout=600))
        for name in ("language", "cues"):
            result = read("replay", "--example", name, "--lanes", 7, "--slots", 2)
            assert result == lab.example(name, 7, 2, 4, 100) and result["width"] == 2
        immediate = read("replay", "--example", "cues", "--lanes", 4, "--ready-groups")
        assert immediate["ready_groups"] and immediate["fixed"] not in ("adaptive", "stall-only")
        assert all(len(r) == 18 for r in immediate["costs"].values())
        assert all(k not in ("stall-only", "adaptive") for m in immediate["winners"].values() for k in m.values())
        assert not list(Path(tmp).iterdir())
        if live:
            args = ["--model", ROOT/"examples/cues.gguf", "--lanes", 2, "--prompts", ROOT/"examples/workload.json",
                    "--batch", 32, "--tokens", 4, "--slots", 4]
            plan = read("replay", *args, "--plan", "--explain")
            assert plan["work"]["trials"] == 0 and plan["work"]["replay"]["comparisons"] == 85
            assert "replay" not in plan and "audit" not in plan
            assert plan["work"]["replay"]["explain"] is True
            run = read("doctor", "--explain", *args)
            r = run["replay"]
            assert set(r["explanation"]) == {"elapsed_ns", "slowest_ns", "paired_ns"}
            assert r["ranks"] == run["audit"]["aligned"]["decode_ranks"]
            assert r["tasks"] == run["http"]["streams"] == 5 and r["lanes"] == 2
            full = read("replay", *args, "--include-prefill", "--ready-groups", "--explain")
            all_rows = full["replay"]
            assert full["work"]["replay"]["include_prefill"]
            assert all_rows["decode_ranks"] == r["ranks"]
            assert all_rows["ranks"] == full["audit"]["observed_ranks"]
            assert all_rows["active"] == full["http"]["streams"] == 5
            assert all_rows["prefill_ranks"] > 0 and "slowest_prefill_ns" in all_rows["explanation"]
            assert run["work"] == plan["work"]
            assert not ({"routes", "token_ids", "prompt", "response"} & set(r))
            assert not list(Path(tmp).iterdir())
    print("Replayed both public examples from another directory"+(" and a local GGUF" if live else "")+".")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("keep assertions enabled")
    scores()
    costs()
    ragged()
    cli(args.live)
