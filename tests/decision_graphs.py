"""Use all archived GGUF graph layouts to stress the loss explanation without weights."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
import decision
import route_lab as lab


def main():
    root = ROOT/"results/graphs"
    data = json.loads((root/"cases.json").read_text())
    records = (root/"cases.routes.jsonl").read_bytes()
    assert hashlib.sha256(records).hexdigest() == data["routes"]
    tests = branches = regressions = flat = ranks = 0
    ranks_per_token, families = set(), set()
    for i,(case,ref) in enumerate(zip(data["cases"], map(json.loads,records.splitlines()), strict=True)):
        shape = case["shape"]
        depth, top = shape["layers"], shape["top"]
        assert case["sha256"] == ref["model"]
        ranks_per_token.add(top)
        families.add(shape["arch"])
        rows = [dict(row, prompt_eval_count=len(row["routes"][0])//top) for row in ref["rows"]]
        # Deliberately vary the number of lanes and available expert slots.
        n = (3,5,8,11,16)[i%5]
        slots = min((4,3,5)[i%3],shape["experts"])
        plan = dict(layers=depth,experts=shape["experts"],top_k=top,slots=slots,effective_span=slots,
                    lanes=n,ready_groups=bool(i%2))
        result = lab.analyze(rows,plan,64,100,explain=True)
        assert result["ranks"] == top*sum(len(row["routes"])-depth for row in rows)
        ranks += result["ranks"]
        arms = lab.settings(plan,100,0)
        offsets = []
        groups = lab.decode_waves(rows,plan,64,offsets=offsets)
        for metric, finding in result["explanation"].items():
            tests += 1
            if finding["status"] == "no_loss":
                continue
            branches += 1
            price, name = finding["profile"], finding["control"]
            adaptive = arms["adaptive"]
            old, new = [], []
            for offset, wave in zip(offsets,groups,strict=True):
                original = decision.run(wave, plan, price, adaptive, 0)
                if offset//n+1 == finding["wave"]:
                    step = finding["decision"]-1
                    change = decision.Intervention(arms[name],step,once=True)
                    trial = decision.run(wave, plan, price, adaptive, 0,change)
                    assert trial["gap"] <= n
                else:
                    trial = original
                old += [(1+offset+j,t) for j,t in enumerate(original["completion"]) if t]
                new += [(1+offset+j,t) for j,t in enumerate(trial["completion"]) if t]
            delta = {j:t-dict(new)[j] for j,t in old}
            assert set(delta) == set(dict(new))
            after = finding["impact"]
            assert after["delayed"] == sum(t < 0 for t in delta.values())
            assert after["improved"] == sum(t > 0 for t in delta.values())
            assert after["largest_delay_ns"] == max(0, -min(delta.values()))
            assert after["slowest_ns"] == max(t for _,t in new)
            if finding["task"] is None:
                assert metric == "elapsed_ns"
                assert result["costs"][price]["adaptive"][metric]-after["elapsed_ns"] == finding["isolated_saving_ns"]
            else:
                assert delta[finding["task"]] == finding["isolated_saving_ns"]
            regressions += finding["isolated_saving_ns"] < 0
            flat += finding["isolated_saving_ns"] == 0
        print(i+1, shape["arch"], shape["precision"], result["ranks"], "ranks", flush=True)
    assert tests == 45 and branches > 0
    assert ranks_per_token == {1,2,4,8,16} and families == {"qwen3moe","olmoe","llama"}
    print(f"{ranks:,} decoder ranks, {tests} checks, {branches} contributing choices. "
          f"In isolation {regressions} made the target slower and {flat} left it unchanged.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    main()
