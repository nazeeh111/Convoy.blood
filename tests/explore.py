"""Verify all displayed numeric fields from independent, pooled CSVs."""
import csv
from html.parser import HTMLParser
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
import explore


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=set()
        self.capture=False
        self.data=""
        self.controls=[]
        self.policy=None

    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        assert not ({"src","href","srcset","action","formaction","poster"}&set(a))
        assert tag not in ("iframe","object","embed","link","base")
        if "id" in a:
            assert a["id"] not in self.ids
            self.ids.add(a["id"])
        if tag in ("select","input"):
            self.controls.append(a["id"])
        if tag=="script" and a.get("type")=="application/json":
            self.capture=True
        if tag=="meta" and a.get("http-equiv")=="Content-Security-Policy":
            self.policy=a["content"]

    def handle_endtag(self,tag):
        if tag=="script":self.capture=False

    def handle_data(self,data):
        if self.capture:self.data+=data


def check(page):
    parser=Page()
    parser.feed(page)
    parser.close()
    assert parser.controls==["study","scope","baseline","metric","agents"]
    assert "default-src 'none'" in parser.policy
    assert not any(s in page for s in ("fetch(","XMLHttpRequest","localStorage","sessionStorage","WebSocket("))
    data=json.loads(parser.data)
    assert set(data)==set(explore.PROFILES)
    total=0
    for name,group in data.items():
        is_swatch=name in ("swatch","grouped","neon")
        assert group["history"]==is_swatch
        folder="runtime" if name=="neon" else "swatch/performance" if is_swatch else name
        for scope in ("engine","server"):
            seen=set()
            with (ROOT/"results"/folder/(scope+".csv")).open() as f:
                for row in csv.DictReader(f):
                    if name=="swatch" and row["mode"]=="span4":continue
                    key=row["mode"]
                    if name=="grouped":key={"span4":"convoy","convoy":"single"}.get(key,key)
                    if name=="neon":
                        if key in ("interleaved","single"):continue
                        key={"grouped-neon":"convoy","grouped":"ggml","single-neon":"single",
                             "interleaved-neon":"interleaved"}.get(key,key)
                    seen.add((key,int(row["agents"])))
                    m=group[scope][key][int(row["agents"])-1]
                    for k in ("peak_mib","p95_ms","p95_first_ms","tasks_per_hour",
                              "device_read_ops_per_token","process_disk_bytes_per_token"):
                        assert m[k]==float(row[k])
                    assert m["tuning"]==row["tuning"]
                    if key in ("convoy","interleaved","single","ggml"):
                        assert m["shared"]==int(row["shared_decode_reads"])
                        assert m["decode"]==int(row["decode_misses"])
                        assert m["loads"]==int(row["fetches"])/int(row["accepted_tokens"])
                    else:assert "loads" not in m
                    if row.get("tile_fraction"):
                        assert m["tile_percent"]==100*float(row["tile_fraction"])
                    if row.get("cached_prompt_tokens"):
                        assert m["cached"]==int(row["cached_prompt_tokens"])
                        assert m["prompts"]==int(row["prompt_tokens"])
                    total+=1
            assert seen=={(m,n) for m in group[scope] for n in range(1,17)}
    assert total==768
    print(total,"offline comparison cells verified from measurement and sensitivity CSVs")


if __name__=="__main__":
    page=explore.render()
    check(page)
    if len(sys.argv)>1:assert Path(sys.argv[1]).read_text()==page
