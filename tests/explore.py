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


def check(page,language_folder=None):
    parser=Page()
    parser.feed(page)
    parser.close()
    assert parser.controls==["study","scope","baseline","metric","agents"]
    assert "default-src 'none'" in parser.policy
    assert not any(s in page for s in ("fetch(","XMLHttpRequest","localStorage","sessionStorage","WebSocket("))
    data=json.loads(parser.data)
    assert set(data)==set(explore.PROFILES) | (set(explore.CONTINUATIONS) if language_folder else set())
    assert ("open-ended continuations" in page) == bool(language_folder)
    total=0
    for name,group in data.items():
        is_swatch=name in ("swatch","grouped","neon")
        language=name in ("language","language-single")
        assert group["history"]==is_swatch and group["language"]==language
        folder="runtime" if name=="neon" else "swatch/performance" if is_swatch else name
        if language:
            folder=language_folder.resolve()
            with (ROOT/"results"/folder/"consumers.csv").open() as f:
                bounds=list(csv.DictReader(f))
        for scope in ("engine","server"):
            seen=set()
            with (ROOT/"results"/folder/(scope+".csv")).open() as f:
                for row in csv.DictReader(f):
                    if name=="swatch" and row["mode"]=="span4":continue
                    key=row["mode"]
                    if name=="grouped":key={"span4":"convoy","convoy":"single"}.get(key,key)
                    if name=="language" and key=="grouped":key="convoy"
                    if name=="language-single":
                        if key=="grouped":continue
                        if key=="single":key="convoy"
                    if name=="neon":
                        if key in ("interleaved","single"):continue
                        key={"grouped-neon":"convoy","grouped":"ggml","single-neon":"single",
                             "interleaved-neon":"interleaved"}.get(key,key)
                    seen.add((key,int(row["agents"])))
                    m=group[scope][key][int(row["agents"])-1]
                    for k in ("peak_mib","p95_ms","p95_first_ms","tasks_per_hour",
                              "device_read_ops_per_token","process_disk_bytes_per_token"):
                        field="successful_per_hour" if language and k=="tasks_per_hour" else k
                        assert m[k]==float(row[field])
                    if language:
                        assert m["matches"]==int(row["matches"])
                        assert m["completed_per_hour"]==float(row["tasks_per_hour"])
                        if key in ("convoy","single","interleaved"):
                            expected,=[int(q["diverged_loads_min"]) for q in bounds
                                       if q["scope"]==scope and q["arm"]==row["mode"] and q["agents"]==row["agents"]]
                            assert m["diverged"]==expected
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
    assert total==(1024 if language_folder else 768)
    print(total,"offline comparison cells verified from measurement and sensitivity CSVs")


if __name__=="__main__":
    language_folder=Path(sys.argv[2]) if len(sys.argv)>2 else None
    page=explore.render(language_folder=language_folder)
    check(page,language_folder)
    if len(sys.argv)>1:assert Path(sys.argv[1]).read_text()==page
