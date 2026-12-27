"""Drive the unmodified Node client via socket pairs or a local TCP server."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from wire import convoy_cmd,server


def run(host,fds=()):
    if urlparse(host).hostname not in ("127.0.0.1","localhost","::1"):
        raise ValueError("use a local Convoy server")
    cmd=["node","tests/client.mjs",host,*map(str,fds)]
    reply=subprocess.run(cmd,env={"PATH":os.environ["PATH"]},cwd=ROOT,
                         pass_fds=fds,timeout=240,stdout=subprocess.PIPE,check=True)
    return json.loads(reply.stdout)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--host")
    args=ap.parse_args()
    if args.host:
        data=run(args.host)
    else:
        with server(convoy_cmd(lanes=4),4) as (clients,control,_):
            data=run("http://127.0.0.1:11435",[c.sock.fileno() for c in clients])
            metrics=control.json("/metrics")
            if metrics["completed"]!=6 or metrics["rejected"]!=1:
                raise ValueError("unexpected server totals")
            data["metrics"]=metrics
    print(json.dumps(data,indent=2))


if __name__=="__main__":
    main()
