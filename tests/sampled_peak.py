"""Exercise the first, live and final RSS measurements deterministically."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"bench"))
import sampling


class Event:
    def __init__(self):self.calls=0
    def wait(self,delay):
        assert delay==.005
        self.calls+=1
        return self.calls>2
    def set(self):assert self.calls==3


class Worker:
    def __init__(self,target,daemon):
        assert daemon
        self.target=target
    def start(self):self.target()
    def join(self):pass


def check(observations,runner,expected):
    reads=iter([(50,20,0),(70,23,0)])
    disks=iter([6,7,10,14] if runner else [6,10])
    memory=iter(observations)
    seen=[]
    def sample(pid):
        seen.append(pid)
        return next(memory)
    p=SimpleNamespace(pid=1,runner_info={"runner":"llamacpp","context_length":256},
                      server_log=lambda:b"convoy_runner_pid=2\n")
    counters=SimpleNamespace(lib=SimpleNamespace(storage_bytes=lambda pid:next(disks),memory_bytes=sample),
                             read=lambda pid:next(reads))
    with patch.object(sampling,"threading",SimpleNamespace(Event=Event,Thread=Worker)):
        with sampling.measure_http(p,counters,runner) as metrics:assert not metrics
    assert list(memory)==list(disks)==list(reads)==[]
    assert metrics["sampled_rss_bytes"]==expected and metrics["rss_samples"]==4
    assert metrics["device_read_ops"]==3 and metrics["device_read_bytes"]==20
    assert metrics["process_disk_read_bytes"]==(11 if runner else 4)
    assert metrics["rss_processes"]==1+runner
    assert seen==([1,2] if runner else [1])*4
    if runner:assert metrics["peak_rss_bytes"]==expected


if __name__=="__main__":
    for i in range(4):
        values=[1,1,1,1]
        values[i]=9
        check(values,False,9)
        values[i]=0
        check(values,False,None)
    check([10,90,80,80,1,100,110,2],True,160)
    for i in range(8):
        values=[8]*8
        values[i]=-1
        check(values,True,None)
    print("17 process and summed runner peak checks including unavailable samples")
