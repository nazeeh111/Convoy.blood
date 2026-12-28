"""Regression tests for benchmark framing, tuning candidates and resource guards."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from measure import args_for, candidates, guard, settings, stream, run
from types import SimpleNamespace


class Reply(list):
    status = 200

    def start(self,*_):
        return self


def raises(error, operation):
    try:
        operation()
    except error:
        return
    raise AssertionError(f"expected {error}")


def framing():
    # llama.cpp can emit an empty SSE comment while waiting for a result.
    data = b'data: {"content":"Paris","stop":false}\n'
    end = b'data:{"content":"","stop":true,"stop_type":"eos","timings":{"cache_n":0,"prompt_n":7}}\n'
    def read(lines):
        return stream(Reply(lines),"France","llama-server")
    with patch("measure.time.perf_counter_ns",side_effect=[10,32,51]):
        s = read([b":\n",b"\n",data,b": ping\r\n",end,b"\n"])
    assert s == dict(text="Paris",tokens=5,prefill=7,first_ns=22,elapsed_ns=41)
    for bad in ([b":\n"],[data],[data,b"unexpected\n",end],[data,end,end],
                [data,b'data: {"error":"failed"}\n'],[data,end.replace(b'"cache_n":0',b'"cache_n":1')]):
        raises(ValueError,lambda:read(bad))
    raises(ValueError,lambda:stream(Reply([b":\n"]),"France","convoy"))


def calibration():
    for mode,n in (("convoy",10),("interleaved",2),("llama-server",4),("llama-batch",4),("ollama",3)):
        keys = candidates(mode,True)
        assert len(set(keys)) == len(keys) == n
        commands = set()
        for key in keys:
            cmd = args_for(mode,8,settings(mode,key),"examples/cues.gguf",False)
            commands.add(tuple(cmd))
            if mode in ("convoy","interleaved"):
                assert cmd[cmd.index("--slots")+1] == 4
                assert ("--sync" in cmd) == ("sync" in key)
                assert ("--drain-victims" in cmd) == key.endswith("drain")
                assert ("--read-span" in cmd) == key.endswith(("span","planes"))
                assert ("--cache-layout" in cmd) == key.endswith("planes")
        assert len(commands) == n
    raises(ValueError,lambda:settings("interleaved","4-0-sync-span"))
    raises(ValueError,lambda:settings("convoy","4-0-sync-unknown"))
    empty=SimpleNamespace(agents=[1],scopes=["engine"],modes=["ollama"],with_ollama=True,
                          range_tuning=True,tasks=1,tuning=None,calibrate=True,repeats=1)
    with patch("measure.Counters"):
        raises(ValueError,lambda:run(empty,None,"unused",None))


def limits():
    with TemporaryDirectory() as folder:
        with patch("measure.shutil.disk_usage") as disk, patch("measure.subprocess.check_output") as pressure:
            disk.return_value.free = (40<<30)-1
            raises(SystemExit,lambda:guard(folder,40,16))
            assert not pressure.called
            disk.return_value.free += 1
            for message in ("System-wide memory free percentage: 15%", "unknown"):
                pressure.return_value = message
                raises(SystemExit,lambda:guard(folder,40,16))
            pressure.return_value = "System-wide memory free percentage: 16%"
            guard(folder,40,16)


if __name__=="__main__":
    framing()
    calibration()
    limits()
    print("verified SSE heartbeats, invalid streams, distinct candidates and guard boundaries")
