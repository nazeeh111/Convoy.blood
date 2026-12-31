"""Test deadline order under prefill and mid-generation cancellation on real streams."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tests"), str(ROOT/"bench")]
import churn
import decode_churn as decode
from fixtures import F32, digest
from language_audit import identity, oracle, runtime
from measure import guard
from pressure import private_model
from shakespeare import corpus, fingerprint


@contextmanager
def source(model, directory, uncached):
    if uncached:
        with private_model(model, directory) as (clone, _):
            yield clone
    else:
        yield model


def order(marks, ready):
    for m in marks.values():
        assert m["deadline_order"] is m["adaptive_reads"] is True
        assert m["max_turn_gap"] <= m["turn_gap_limit"] == 16
        assert 1 <= m["adaptive_peak_span"] <= 4
        assert 0 <= m["layer_turns"] <= m["owner_turns"]
        assert 0 <= m["tight_turns"] <= m["owner_turns"]
        assert m["adaptive_wait_calls"] >= 0
        assert m.get("ready_groups", False) is ready
        if ready:
            assert m["layer_turns"] == m["owner_turns"]
            assert 0 <= m["adaptive_ready_groups"] <= m["adaptive_ready_keys"] <= m["fetches"]


def check(doc, ref, build):
    assert doc["schema"] == 1 and doc["reference"] == fingerprint(ref["test"]["routes"])
    assert set(build) in ({"build/convoy","build/lib/libconvoy_native.dylib","build/llama-batch"},
                          {"build/convoy","build/lib/libconvoy_native.so","build/llama-batch"})
    assert all(len(bytes.fromhex(v)) == 32 for v in build.values())
    pre, mid = doc["prefill"], doc["decode"]
    assert pre["engine"] == build["build/convoy"] and mid["neon"] is False
    churn.check(pre, adaptive=True)
    decode.check(mid, ref, adaptive_build=build)
    ready = doc.get("ready_groups", False)
    order(pre["runs"][0]["marks"], ready)
    order(mid["runs"][0]["metrics"], ready)
    if doc.get("uncached", False):
        for marks, point in ((pre["runs"][0]["marks"], "full"), (mid["runs"][0]["metrics"], "reclaimed")):
            assert marks[point]["widest_read"] > 1 and marks[point]["layer_turns"] > 0
            if not ready:
                assert marks[point]["adaptive_peak_span"] >= marks[point]["widest_read"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--check", type=Path)
    p.add_argument("--language", type=Path)
    p.add_argument("--uncached", action="store_true", help="require wide reads on fresh private Darwin clones")
    p.add_argument("--ready-groups", action="store_true", help="also allow immediate grouping on ready layers")
    p.add_argument("--corpus", type=Path)
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    o = p.parse_args()
    if not __debug__ or o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (o.min_free_percent and sys.platform != "darwin"):
        p.error("enable assertions and select valid guards")
    ref = json.loads((ROOT/"results/language/reference.json").read_text())
    if o.check:
        doc = json.loads(o.check.read_text())
        build = doc["decode"]["binaries"]
        if o.check.resolve().parent == ROOT/"results/graphs":
            immediate = doc.get("ready_groups", False)
            prefix = "ready-" if immediate else ""
            assert o.check.name == prefix+("uncached-churn.json" if doc.get("uncached") else "adaptive-churn.json")
            audit = json.loads((ROOT/"results/graphs"/("ready-feedback.json" if immediate else "deadline-feedback.json")).read_text())
            assert build["build/convoy"] == audit["binary"] and build["build/llama-batch"] == audit["oracle"]
            assert build["build/lib/libconvoy_native.dylib"] == audit["native"]
        check(doc, ref, build)
        return
    if not o.language or not o.corpus or o.out.exists() or o.out.is_symlink() or not o.out.parent.is_dir():
        p.error("use the two pinned inputs and a new output path")
    if o.uncached and sys.platform != "darwin":
        p.error("--uncached requires Darwin")
    scratch = Path(tempfile.gettempdir())
    guard(scratch, o.reserve_gib, o.min_free_percent)
    guard(o.out.parent, o.reserve_gib, o.min_free_percent)
    model, parts = identity(o.language, corpus(o.corpus))
    binaries = runtime()
    cues = ROOT/F32.label
    assert model["model"] == ref["model"] and cues.stat().st_size == F32.size and digest(cues) == F32.sha
    # Toolchain hashes vary across hosts. Verify the outputs of this build.
    expected = oracle(o.language, parts["test"])
    assert expected == ref["test"]["routes"]
    print("All 64 independent greedy continuations and routes checked", flush=True)
    guard(o.out.parent, o.reserve_gib, o.min_free_percent)
    flags = ["--adaptive-reads","--cache-layout","planes"]
    if o.uncached:
        flags.append("--uncached")
    if o.ready_groups:
        flags.append("--ready-groups")
    with source(cues, scratch, o.uncached) as active:
        pre = churn.run("adaptive", flags, active)
    guard(o.out.parent, o.reserve_gib, o.min_free_percent)
    with source(o.language, scratch, o.uncached) as active:
        mid = decode.exercise(active, parts["test"], False, False, adaptive=True, uncached=o.uncached, ready=o.ready_groups)
    assert runtime() == binaries and digest(o.language) == ref["model"] and digest(cues) == F32.sha
    doc = dict(schema=1, reference=fingerprint(expected), uncached=o.uncached, ready_groups=o.ready_groups,
               prefill=dict(transport="inherited", model=F32.sha, engine=binaries["build/convoy"], runs=[pre]),
               decode=dict(transport="inherited", model=ref["model"], binaries=binaries, neon=False, runs=[mid]))
    check(doc, ref, binaries)
    with o.out.open("x") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
    assert json.loads(o.out.read_text()) == doc


if __name__ == "__main__":
    main()
