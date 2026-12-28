"""Report the isolated change in owner selection, retaining every matched run."""
import csv
import io
import statistics


def render(meta,cells,groups):
    high=[n for n in meta["agents"] if n>=8]

    def fmt(value,digits=1):
        return "—" if value is None else f"{value:,.{digits}f}"

    def change(scope,k):
        pairs=[(cells[scope,n,"cyclic"][k],cells[scope,n,"sweep"][k]) for n in high]
        if not pairs or any(not x or y is None for x,y in pairs):return "—"
        return f"{statistics.median(y/x-1 for x,y in pairs):+.1%}"

    lines=["# Which pending request should run next?","",
           "Only the choice of owner changes. Both arms serve the same Cues prompts with "
           "four tensor-plane slots, four-key reads, synchronous compute, eviction assistance "
           "and zero intentional wait. Sweep makes a row urgent after "
           f"{meta['sweep_turns']} turns. "+
           ("The model descriptor requested F_NOCACHE." if meta["uncached"] else "File caching was ordinary."),"",
           f"All {len(cells)*96:,} responses matched the targets. Each cell pools four matched permutations. "
           "Device operations cover the whole SSD. A dash means an unavailable observation or a comparison "
           "with a zero denominator. See [the policy and protocol](../../../docs/sweep.md).","",
           "## Sweep relative to cyclic order","",
           "Median relative change over the tested counts of at least eight agents. "
           "Faster pairs use matching task order and concurrency.","",
           "| Scope | Expert loads | Calls/token | Process B/token | Tasks/h | p95 | Faster pairs |",
           "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    files={}
    for scope in ("engine","server"):
        wins=sum(s["stats"]["elapsed_ns"]<c["stats"]["elapsed_ns"] for n in high
                 for s,c in zip(groups[scope,n,"sweep"],groups[scope,n,"cyclic"],strict=True))
        effects=[change(scope,k) for k in ("fetches","calls_per_token","process_bytes_per_token",
                                          "tasks_per_hour","p95_ms")]
        lines.append("| "+" | ".join([scope,*effects,f"{wins}/{len(high)*4}"])+" |")
    for scope in ("engine","server"):
        values=[cells[scope,n,k] for n in meta["agents"] for k in ("cyclic","sweep")]
        buf=io.StringIO()
        writer=csv.DictWriter(buf,list(values[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(values)
        files[scope+".csv"]=buf.getvalue()
        lines+=["",f"## {scope.title()}","",f"[All observations by concurrency]({scope}.csv)","",
                "| Agents | Order | Tasks/h | p95 ms | Peak MiB | SSD ops/token | Process B/token | Loads | Max gap |",
                "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for r in values:
            if r["agents"] in (1,4,8,12,16):
                lines.append("| "+" | ".join([str(r["agents"]),r["owner"],fmt(r["tasks_per_hour"],0),
                    fmt(r["p95_ms"]),fmt(r["peak_mib"]),fmt(r["device_ops_per_token"],2),
                    fmt(r["process_bytes_per_token"],0),fmt(r["fetches"],0),str(r["max_turn_gap"])])+" |")
        for field,label,sign in (("tasks_per_hour","Throughput fell",-1),("p95_ms","p95 rose",1),
                                  ("fetches","The number of expert loads rose",1)):
            worse=[n for n in meta["agents"] if sign*(cells[scope,n,"sweep"][field]-
                                                       cells[scope,n,"cyclic"][field])>0]
            lines.extend(["",f"{label} at {len(worse)} of {len(meta['agents'])} concurrency levels"+
                          (" ("+", ".join(map(str,worse))+")." if worse else ".")])
    files["REPORT.md"]="\n".join(lines)+"\n"
    return files
