"""Lower bounds for fresh post-divergence service during natural-text timing."""
from collections import Counter,defaultdict

from consumer_bounds import ambiguous,bound
from shakespeare import LIMIT,decode,need,sha
from swatch_report import csv_table


def charge(answer_ids,sample):
    """Only certify a byte-per-token spelling when the bytes force this."""
    text=decode(answer_ids).encode("ascii")
    if len(text)!=LIMIT or b"zz" in text or sample["text_sha256"]!=sha(text):
        return None
    # A length stop emits the final ID but does not decode that ID again.
    return text[:-1]


def estimate(row,answers):
    costs=[charge(answers[s["task"]],s) for s in row["samples"]]
    known=[c for c in costs if c is not None]
    unknown=len(costs)-len(known)
    need(row["stats"]["decode_rank_outputs"]==6*(LIMIT-1)*len(costs),"different decode geometry")
    # Treat every destination in an uncertain reply as ambiguous. The
    # proof needs two certain, incompatible prefixes on the same load.
    q=unknown*6*(LIMIT-1)+ambiguous(known,6)
    return dict(uncertain_replies=unknown,**bound(row["stats"],row["agents"],q))


def outputs(raw,ref):
    answers=[r["token_ids"] for r in ref["test"]["routes"]]
    cells=defaultdict(Counter)
    arms=("interleaved","single","grouped")
    for row in raw:
        if row["arm"] in arms:
            key=row["scope"],row["arm"],row["agents"]
            cells[key].update(estimate(row,answers))
    records=[]
    for scope in ("engine","server"):
        for n in range(1,17):
            for arm in arms:
                c=cells[scope,arm,n]
                need(c["decoder_uses"]==11904,"incomplete decoder work")
                if arm=="interleaved" or n==1:
                    need(c["shared_loads"]==c["joint_uses_max"]==0,"unexpected sharing")
                records.append(dict(scope=scope,arm=arm,agents=n,**c))
    lines=["# Which timed loads must have served diverged requests?","",
           "A request supplies six decoder ranks per position, three layers with two choices each. "
           "The generation cap stops immediately after the 32nd token, so only 31 generated prefixes "
           "are processed. There are 11,904 decoder destinations per row across four separate trials. "
           "The estimates use the timing counters without routing callbacks.","",
           "[Bounds for every setting](consumers.csv) · [Throughput](REPORT.md) · "
           "[Counting argument](../../../docs/consumer-bounds.md)","",
           "The table counts fresh loads shared by at least two decoders. The lower bounds count loads "
           "with a diverged pair, decoder destinations with a differing peer on the same fresh load, "
           "and pairs of differing consumers. One pair can meet at more than one load. "
           "The last column also includes cache hits, irrespective of divergence.","",
           "| Scope | Policy at 16 agents | Shared | Diverged loads ≥ | Diverged uses ≥ | Differing pairs ≥ | All joint uses ≥ |",
           "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in records:
        if r["agents"]!=16:continue
        values=[r["scope"],r["arm"]]+[f"{r[key]:,}" for key in (
            "shared_loads","diverged_loads_min","diverged_uses_min","diverged_pairs_min","joint_uses_min")]
        lines.append("| "+" | ".join(values)+" |")
    lines.extend(["","## Which prefixes are certain?","",
        "A timed answer supplies a certified sequence if the returned bytes match the independent output "
        "by SHA-256, the answer is exactly 32 ASCII bytes in 32 tokens and there is no adjacent lowercase "
        "z pair. The vocabulary has just one double-byte spelling, zz. Control tokens printing no bytes "
        "would leave the output short. This test conservatively excludes every other spelling.","",
        "All destinations of excluded replies are charged as ambiguous. Among the remaining replies, a "
        "prefix is ambiguous if it also starts another certified reply within the same 16-task trial. "
        "Only a pair of unambiguous destinations is used to prove divergence. A difference at a position "
        "after the last decoder step never counts.","",
        f"Across {64*len(records):,} local timed replies, {sum(r['uncertain_replies'] for r in records):,} "
        "were excluded from prefix certification. That exclusion does not change timing or success counts. "
        "The proof assumes accurate counters. The [separate audits](../QUALITY.md) identify actual readers.",
        ""])
    return {"consumers.csv":csv_table(records),"CONSUMERS.md":"\n".join(lines)}
