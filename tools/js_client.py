"""Prepare the exact Ollama JavaScript client used by the socket tests.

Optional developer step, only the SDK's existing TypeScript is transpiled.
No package manager hooks are executed. Output lives in the ignored build tree.
"""
import hashlib
from pathlib import Path
import subprocess
import tarfile
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SDK = "a667d4d651db01489ab6dfcd9537ef34c940cfd1"
FETCH = "a0aea1004830a1976c0c70d2f23c42a71da21cc7"
INPUTS = {
    "ollama-js.tgz": (
        f"https://codeload.github.com/ollama/ollama-js/tar.gz/{SDK}",
        "e5ae1eca24a48678dcb090d6f6a444d35e305b9e6d9c9c47a50510dc54434ec9"),
    "whatwg-fetch.js": (
        f"https://raw.githubusercontent.com/JakeChampion/fetch/{FETCH}/fetch.js",
        "5edbcbfbde9540d067d6bbbc9f2747afc4e6323b2a5d38eeaf394bc7261c5447"),
}


def source(name, scratch):
    url, digest = INPUTS[name]
    f = ROOT/".local"/name
    if not f.exists():
        f=scratch/name
        subprocess.run(["curl","-fsSL","--max-time","90","--max-filesize","1048576",
                        url,"-o",f],check=True)
    if f.stat().st_size>1048576 or hashlib.sha256(f.read_bytes()).hexdigest()!=digest:
        raise ValueError(f"unexpected {name}")
    return f


def main():
    build=ROOT/"build"
    build.mkdir(exist_ok=True)
    destination=build/"ollama-js"
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        modules=root/"src"
        modules.mkdir()
        with tarfile.open(source("ollama-js.tgz",root)) as tar:
            for stem in ("index","browser","utils","constant","version","interfaces"):
                name=stem+".ts"
                data=tar.extractfile(f"ollama-js-{SDK}/src/{name}").read()
                (modules/name).write_bytes(data)
        target=root/"compiled"
        subprocess.run(["tsc","--noCheck","--target","es2022","--module","commonjs",
                        "--esModuleInterop","--outDir",target,modules/"index.ts"],
                       cwd=root,check=True)
        polyfill=target/"node_modules/whatwg-fetch"
        polyfill.mkdir(parents=True)
        (polyfill/"index.js").write_bytes(source("whatwg-fetch.js",root).read_bytes())
        (polyfill/"package.json").write_text('{"type":"module","main":"index.js"}\n')
        if destination.exists():
            for f in target.rglob("*"):
                if f.is_file() and (destination/f.relative_to(target)).read_bytes()!=f.read_bytes():
                    raise ValueError("existing JavaScript client is different")
        else:
            shutil.copytree(target,destination)
    print("verified Ollama JS v0.6.3",SDK)


if __name__=="__main__":
    main()
