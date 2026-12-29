"""Run and verify the optional Apple Silicon F32 kernel study."""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
from statistics import geometric_mean,median
import subprocess
import tempfile

from measure import guard

ROOT=Path(__file__).resolve().parents[1]
SOURCES=("native/f32_neon.hpp","bench/neon.cpp")
LIB="build/lib/libconvoy_native.dylib"
WIDTHS=(64,256,1024,4096)
COUNTS=tuple(range(2,9))
EXPECTED={"checks":8568,"outputs":299880,"fallbacks":49}


def need(ok,reason):
    if not ok:raise ValueError(reason)


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def put(path,data):
    if path.is_symlink():raise ValueError("refuse linked output")
    with path.open("x") as f:f.write(data)


def measure(folder,options):
    need(platform.system()=="Darwin" and platform.machine()=="arm64","requires Apple Silicon")
    folder.mkdir(parents=True,exist_ok=True)
    need(not folder.is_symlink() and not any(folder.iterdir()),"use a fresh directory")
    guard(folder,options.reserve_gib,options.min_free_percent)
    guard(Path(tempfile.gettempdir()),options.reserve_gib,options.min_free_percent)
    args=["c++","-std=c++17","-O3","-DNDEBUG","-mmacosx-version-min=15.0","-Wall","-Wextra","-Werror",
          "-I.local/llama.cpp/ggml/include","bench/neon.cpp","-Lbuild/lib","-lconvoy_native"]
    info=dict(cpu=platform.machine(),system=platform.system(),version=platform.release(),
              compiler=subprocess.check_output(["c++","--version"],text=True).splitlines()[0],
              compile=args,sha256={k:sha(ROOT/k) for k in (*SOURCES,LIB)})
    with tempfile.TemporaryDirectory(prefix="convoy-neon-") as tmp:
        binary=Path(tmp)/"neon"
        subprocess.run([*args,"-o",binary],check=True,cwd=ROOT,timeout=600)
        guard(folder,options.reserve_gib,options.min_free_percent)
        env=dict(os.environ,DYLD_LIBRARY_PATH=str(ROOT/"build/lib"))
        proc=subprocess.run([binary,"--measure"],text=True,capture_output=True,env=env,timeout=1800)
        need(proc.returncode==0,proc.stderr[-600:])
        check=re.fullmatch(r"(\d+) cases, (\d+) bitwise F32 results, (\d+) fallback checks",proc.stderr.strip())
        need(check is not None,"unexpected check output")
        info.update(zip(EXPECTED,map(int,check.groups()),strict=True))
        info["binary"]=sha(binary)
    need(not Path(tmp).exists(),"temporary output remains")
    need(all(sha(ROOT/k)==v for k,v in info["sha256"].items()),"inputs changed")
    info["timings"]=hashlib.sha256(proc.stdout.encode()).hexdigest()
    outputs(info,proc.stdout)
    put(folder/"trials.csv",proc.stdout)
    put(folder/"manifest.json",json.dumps(info,indent=2)+"\n")


def outputs(info,raw):
    need(all(info[k]==v for k,v in EXPECTED.items()),"numerical check incomplete")
    need(info["cpu"]=="arm64" and info["system"]=="Darwin","unexpected platform")
    need(all(sha(ROOT/k)==info["sha256"][k] for k in SOURCES),"kernel or test source changed")
    need(info["timings"]==hashlib.sha256(raw.encode()).hexdigest(),"different measurement")
    need(all(len(bytes.fromhex(info[k]))==32 for k in ("timings","binary")),"invalid identity")
    observed={}
    for r in csv.DictReader(io.StringIO(raw)):
        x={k:int(v) for k,v in r.items()}
        n,width,i=x["inputs"],x["cols"],x["pair"]
        key=(n,width,i)
        need(n in COUNTS and width in WIDTHS and 0<=i<12 and key not in observed,"unplanned cell")
        need(x["tile_first"]==(n+i)%2 and x["rows"]==64 and
             x["iterations"]==(1<<24)//(64*width*n),"unmatched work or order")
        need(all(x[k]>0 for k in x if k.endswith("_ns")),"invalid duration")
        observed[key]=x
    need(len(observed)==336,"missing pair")
    lines=["# Reusing weights in NEON registers","",
           f"All {info['outputs']:,} test outputs matched the pinned GGML dot product bit for bit. "
           f"The check covered {info['checks']:,} cases and {info['fallbacks']} fallback conditions. "
           f"Measurements used {info['compiler']} on {info['cpu']} {info['system']} {info['version']}.","",
           "The table reports median ratios of GGML time to tile time for 12 matched pairs per cell. "
           "A value above one favors the tile. CPU counts scheduled time on the calling thread. "
           "Wall time includes interruptions. The model, router, disk and HTTP stack are outside these measurements.","",
           "[Protocol](../../docs/neon.md) · [Every pair](trials.csv) · [Build record](manifest.json)","",
           "## CPU time","",
           "| Inputs | 64 cols | 256 | 1,024 | 4,096 | Geometric mean | Faster pairs | Qualifies |",
           "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    def ratios(n,width,timer):
        return [observed[n,width,i]["ggml_"+timer+"_ns"]/observed[n,width,i]["tile_"+timer+"_ns"]
                for i in range(12)]
    approved=[]
    for n in COUNTS:
        cells=[ratios(n,w,"cpu") for w in WIDTHS]
        values=[median(v) for v in cells]
        score=geometric_mean(values)
        wins=sum(v>1 for row in cells for v in row)
        passed=score>=1.10 and min(values)>=.98 and wins>24
        if passed:approved.append(n)
        lines.append(f"| {n} | "+" | ".join(f"{v:.3f}" for v in values)+
                     f" | {score:.3f} | {wins}/48 | "+("yes" if passed else "no")+" |")
    lines.extend(["","## Elapsed time","",
                  "| Inputs | 64 cols | 256 | 1,024 | 4,096 | Faster pairs |",
                  "| ---: | ---: | ---: | ---: | ---: | ---: |"])
    for n in COUNTS:
        cells=[ratios(n,w,"wall") for w in WIDTHS]
        wins=sum(v>1 for row in cells for v in row)
        lines.append(f"| {n} | "+" | ".join(f"{median(row):.3f}" for row in cells)+f" | {wins}/48 |")
    lines.extend(["","The input counts meeting the CPU criteria were **"+
                  (", ".join(map(str,approved)) or "none")+"**. "
                  "These ratios apply to full-precision matrix projections with resident input buffers. "
                  "They cannot establish an end-to-end throughput benefit.",""])
    return {"REPORT.md":"\n".join(lines)}


def stored(folder):
    return outputs(json.loads((folder/"manifest.json").read_text()),(folder/"trials.csv").read_text())


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--measure",action="store_true")
    p.add_argument("--reserve-gib",type=int,default=40)
    p.add_argument("--min-free-percent",type=int,default=16)
    a=p.parse_args()
    if a.reserve_gib<1 or not 0<=a.min_free_percent<=100:p.error("invalid resource guard")
    if a.measure:measure(a.folder,a)
    for key,doc in stored(a.folder).items():
        dest=a.folder/key
        if a.measure:put(dest,doc)
        need(dest.read_text()==doc,"different report")
        print(doc)
