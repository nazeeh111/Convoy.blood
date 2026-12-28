"""Acceptance checks using the unmodified ollama-python Client and HTTPX.

Pass --host http://127.0.0.1:11435 to check normal TCP against a running
Cues server. By default only the socket dialer is replaced with a pre-opened
descriptor, so no TCP permissions, daemon or port reservation are required.
"""
from __future__ import annotations
import argparse
import scheduling
import concurrent.futures
import contextlib
import json
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import httpcore
import httpx
import ollama
from bench.wire import convoy_cmd, server


class Connected(httpcore.SyncBackend):
    def __init__(self, sock):
        self.sock = sock

    def connect_tcp(self, *args, **kwargs):
        from httpcore._backends.sync import SyncStream
        if not self.sock:
            raise RuntimeError("no inherited connection remaining")
        sock, self.sock = self.sock, None
        return SyncStream(sock)


def from_socket(channel):
    transport = httpx.HTTPTransport(trust_env=False, limits=httpx.Limits(keepalive_expiry=None))
    transport._pool._network_backend = Connected(channel.sock)
    return ollama.Client(host="http://localhost", transport=transport, trust_env=False, timeout=180)


def check(clients, cases, errors):
    client = clients[0]
    models = client.list().models
    assert models[0].model == "convoy"
    assert client.show("convoy").details.family == "qwen3moe"
    loaded, = client.ps().models
    assert loaded.model == "convoy" and loaded.size == models[0].size and loaded.size_vram == 0
    barrier = threading.Barrier(len(clients))

    def generate(args):
        i, c = args
        cue, expected = cases[i]
        barrier.wait(timeout=60)
        opts = {"num_predict": 12, "temperature": 0}
        chat = i % 2 != 0
        if chat:
            response = c.chat(model="convoy", messages=[{"role":"user","content":cue+":"}],
                              stream=True, options=opts)
        else:
            response = c.generate(model="convoy", prompt=cue+":", raw=True, stream=True, options=opts)
        chunks = list(response)
        assert len(chunks) > 1 and sum(x.done for x in chunks)==1
        assert chunks[-1].done and chunks[-1].done_reason=="stop"
        assert chunks[-1].eval_count == len(expected.encode())
        if chat:
            assert all(x.message.role=="assistant" for x in chunks)
        content = "".join((x.message.content if chat else x.response) or "" for x in chunks)
        assert content == expected, (i, content, expected)
        assert all(x.created_at and x.model=="convoy" for x in chunks)
        return content

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as pool:
        outputs=list(pool.map(generate, enumerate(clients)))
    assert client.generate(model="convoy", prompt="France:", raw=True, stream=False,
                           options={"stop":["ris"]}).response=="Pa"
    assert client.generate(model="convoy", prompt="ocean:", stream=False).response=="blue"
    assert client.chat(model="convoy", messages=[{"role":"user","content":"river:"}],
                       options={"num_predict": 2}, stream=False).message.content=="fl"
    for c, (bad, code) in zip(errors, [({"model":"unknown"},404), ({"model":"convoy","options":{"temperature":.5}},400)], strict=True):
        try:
            c.generate(**bad, prompt="test")
        except ollama.ResponseError as ex:
            assert ex.status_code == code, ex
        else:
            raise AssertionError("expected ResponseError")
    return outputs


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--host")
    p.add_argument("--cache-layout",choices=["slots","planes"],default="slots")
    p.add_argument("--read-span",type=int,choices=range(1,17),default=1)
    p.add_argument("--lanes",type=int,default=16)
    scheduling.options(p)
    a=p.parse_args()
    cases=json.loads((ROOT/"examples/cues.json").read_text())
    with contextlib.ExitStack() as stack:
        if a.host:
            clients=[ollama.Client(host=a.host,timeout=180,trust_env=False) for _ in range(a.lanes+2)]
        else:
            cmd=convoy_cmd("convoy",a.lanes)
            cmd.extend(["--cache-layout",a.cache_layout,*scheduling.flags(a.sweep_turns)])
            if a.read_span>1:
                cmd[cmd.index("--slots")+1]=str(a.read_span)
                cmd.extend(["--read-span",str(a.read_span)])
            channels, control, _=stack.enter_context(server(cmd,a.lanes+2))
            clients=[from_socket(c) for c in channels]
        for client in clients:
            stack.callback(client.close)
        output=check(clients[:a.lanes], cases, clients[a.lanes:])
        result={"client":"ollama-python","api":["generate","chat","list","show","ps"],"transport":"tcp" if a.host else "inherited",
                "streams":len(output),"answers":output,"error_codes":[400,404]}
        if not a.host:
            result["metrics"]=control.json("/metrics")
            scheduling.verify(result["metrics"],a.lanes,a.sweep_turns)
            if a.read_span>1:assert result["metrics"]["merged_fetches"]>0
        print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
