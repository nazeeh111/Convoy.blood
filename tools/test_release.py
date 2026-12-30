"""Run Blood's native test cohort with the real host library in private scratch.

On macOS Blood launches temporary executables outside build/. Give the
private copy of the library a local install name, leaving the package,
installed library and relocatable production executable untouched.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"bench"))
from measure import guard


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--blood", type=Path, default=ROOT/".local/toolchain/blood")
    p.add_argument("--lib-dir", type=Path, default=ROOT/"build/lib")
    p.add_argument("--reserve-gib", type=int, default=2)
    p.add_argument("--min-free-percent", type=int, default=16 if sys.platform == "darwin" else 0)
    o = p.parse_args()
    if o.reserve_gib < 1 or not 0 <= o.min_free_percent <= 100 or (o.min_free_percent and sys.platform != "darwin"):
        p.error("invalid disk or memory guard")
    lib = o.lib_dir.resolve(strict=True)
    compiler = o.blood.resolve(strict=True)
    suffix = "dylib" if sys.platform == "darwin" else "so"
    if not (lib/("libconvoy_native."+suffix)).is_file():
        p.error("build the native library first")
    guard(Path(tempfile.gettempdir()), o.reserve_gib, o.min_free_percent)
    with tempfile.TemporaryDirectory(prefix="convoy-release-") as tmp:
        folder = Path(tmp).resolve(strict=True)
        check = folder/"source"
        check.mkdir()
        libraries = check/"lib"
        libraries.mkdir()
        source = lib/("libconvoy_native."+suffix)
        local = libraries/source.name
        shutil.copyfile(source, local)
        if local.samefile(source) or local.read_bytes() != source.read_bytes():
            raise ValueError("failed to isolate the test library")
        for item in (ROOT/"src").glob("*.blood"):
            shutil.copyfile(item, check/item.name)
        env = dict(os.environ, HOME=str(folder), BLOOD_DB=str(folder/"db"), TMPDIR=str(folder))
        env.pop("DYLD_LIBRARY_PATH", None)
        if sys.platform == "darwin":
            subprocess.run(["/usr/bin/install_name_tool", "-id", local, local], check=True)
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", local], check=True)
            subprocess.run(["/usr/bin/codesign", "--verify", local], check=True)
            names = subprocess.check_output(["/usr/bin/otool", "-D", local], text=True).splitlines()
            if str(local) not in names:
                raise ValueError("test cohort would use a different library")
        else:
            env["LD_LIBRARY_PATH"] = str(libraries)+os.pathsep+env.get("LD_LIBRARY_PATH", "")
        subprocess.run([compiler, "test", "--engine", "native", "--release", "--fail-fast",
                        "--format=compact"], cwd=check, env=env, check=True)


if __name__ == "__main__":
    main()
