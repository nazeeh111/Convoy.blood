"""HTTP/1.1 client and an inherited-socket test harness. No network required."""
from __future__ import annotations
import contextlib
import http.client
import json
import os
import socket
import subprocess
import signal
import sys
import tempfile
import time
from pathlib import Path


class Channel(http.client.HTTPConnection):
    def __init__(self, sock, timeout=120):
        super().__init__("localhost", timeout=timeout)
        self.sock = sock
        self.sock.settimeout(timeout)

    def connect(self):
        raise RuntimeError("the local connection has already closed")

    def start(self, path, body=None):
        data = json.dumps(body, ensure_ascii=False).encode() if isinstance(body, dict) else body
        self.request("POST" if data is not None else "GET", path, data,
                     {"Content-Type": "application/json", "Host":"localhost"})
        return self.getresponse()

    def json(self, path, body=None, status=200):
        r = self.start(path, body)
        data = r.read()
        if r.status != status:
            raise AssertionError((path, r.status, data[:512]))
        return json.loads(data)


@contextlib.contextmanager
def server(command, count, *, startup=180, env=None, service=False):
    """Keep one extra control channel. Yield only after a real readiness check."""
    pairs = [socket.socketpair() for _ in range(count+1)]
    inherited = tuple(b.fileno() for a,b in pairs)
    args = list(map(str,command))
    descriptors = ",".join(map(str,inherited))
    opts = dict(os.environ if env is None else env)
    if service:
        opts["CONVOY_BENCH_FDS"] = descriptors
    else:
        args.extend(["--socket", "fd:"+descriptors])
    channels = [Channel(a, startup) for a,b in pairs]
    with tempfile.TemporaryFile() as f:
        p = subprocess.Popen(args, pass_fds=inherited, stdin=subprocess.DEVNULL,
                             stdout=f, stderr=f, env=opts)
        for a,b in pairs:
            b.close()
        try:
            control = channels[-1]
            p.server_log=lambda:os.pread(f.fileno(),1<<20,0)
            if service and service!="ollama":
                deadline = time.monotonic()+startup
                # A pre-ready 503 can close this persistent connection.
                # Wait for the pinned server's own loaded marker, then verify HTTP.
                while b"model loaded" not in os.pread(f.fileno(),1<<20,0):
                    if p.poll() is not None or time.monotonic() >= deadline:
                        raise TimeoutError("llama-server did not become ready")
                    time.sleep(.1)
                assert control.json("/health")["status"] == "ok"
            else:
                assert "version" in control.json("/api/version")
            yield channels[:-1], control, p
        except BaseException:
            f.seek(0)
            print(f.read()[-24000:].decode(errors="replace"),file=sys.stderr)
            raise
        finally:
            for c in channels:
                c.close()
            if service and p.returncode is None:
                try: os.kill(p.pid,signal.SIGTERM)
                except ProcessLookupError: pass
            deadline=time.monotonic()+30
            p.peak_rss_bytes=None
            while p.returncode is None:
                pid,status,usage=os.wait4(p.pid,os.WNOHANG)
                if pid:
                    p.returncode=os.waitstatus_to_exitcode(status)
                    p.peak_rss_bytes=usage.ru_maxrss*(1 if sys.platform=="darwin" else 1024)
                    break
                if time.monotonic()>deadline:
                    p.kill()
                    p.wait()
                    raise TimeoutError("server failed to stop")
                time.sleep(.01)
            if p.returncode!=0 and not (service and p.returncode==-signal.SIGTERM):
                f.seek(0)
                raise RuntimeError(f.read()[-3000:].decode(errors="replace"))


def convoy_cmd(mode="convoy", lanes=4, model="examples/cues.gguf", binary="build/convoy"):
    return [binary,"serve","--model",model,"--lanes",str(lanes),"--ctx","128","--slots","2","--mode",mode]
