"""Download and verify the compiler and matching std-store in this checkout."""
import argparse
import hashlib
import platform
from pathlib import Path
import subprocess
import tempfile

VERSION="0.0.25"
DIGESTS={
    "macos-arm64":"d480f13c805a11a829297fd5dcc9cb0cef71fbcbbacae87725dd3edaabdbe566",
    "linux-x86_64":"0c5e90877eda2a174500dbe02f37b35b0c5e771a7e60919b3eb42cb517fd7e84",
    "linux-arm64":"68a0dd09f4386ee8a39c4120857e015fc94afa1830ca98341bb7a0fb294b2249",
}
ROOT=Path(__file__).resolve().parents[1]


def check(binary):
    version=subprocess.check_output([binary,"version"],text=True)
    if not version.startswith("blood "+VERSION+" "):
        raise RuntimeError(f"expected Blood {VERSION}, found {version}")
    print(version.strip())


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--check")
    args=p.parse_args()
    if args.check:
        check(args.check)
        return
    machine=platform.machine().replace("aarch64","arm64")
    system={"Darwin":"macos","Linux":"linux"}.get(platform.system(),"unsupported")
    arch=f"{system}-{machine}"
    if arch not in DIGESTS:raise SystemExit(f"no pinned Blood compiler for {arch}")
    home=ROOT/".local"
    destination=home/"toolchain"
    if destination.exists():
        check(destination/"blood")
        return
    home.mkdir(exist_ok=True)
    base=f"https://github.com/anomalyco/blood/releases/download/v{VERSION}"
    # Preserve any pre-existing archive. New downloads are temporary so
    # successful setup leaves a single copy of the compiler and standard store.
    with tempfile.TemporaryDirectory() as work:
        tar=home/"blood.tgz"
        if not tar.exists():
            tar=Path(work)/"blood.tgz"
            subprocess.run(["curl","-fLsS","--retry","2","--max-filesize","402653184",
                            f"{base}/blood-{VERSION}-{arch}.tar.gz","-o",tar],check=True)
        with tar.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=DIGESTS[arch]:
                raise ValueError("compiler digest mismatch")
        destination.mkdir()
        subprocess.run(["tar","-xzf",tar,"-C",destination],check=True)
        check(destination/"blood")


if __name__=="__main__":
    main()
