"""Read process counters for the HTTP backends, including Ollama's child."""
from __future__ import annotations
import contextlib
import re
import threading


def pids_for(process, runner):
    pids = [process.pid]
    if runner:
        children = re.findall(rb"convoy_runner_pid=(\d+)", process.server_log())
        if len(children) != 1:
            raise ValueError(f"expected one stable Ollama runner, saw {len(children)}")
        pids.append(int(children[0]))
    return pids


def increase(start, finish):
    if 0 <= start <= finish:
        return finish-start
    return None


@contextlib.contextmanager
def measure_http(process, counters, runner=False):
    """Use the same live polling interval for each server.

    The device counts include every application on the disk. RSS includes
    shared pages in each process mapping. A sampled peak can miss spikes.
    """
    pids = pids_for(process, runner)

    def total(counter):
        observations = [counter(pid) for pid in pids]
        return sum(observations) if min(observations) >= 0 else -1

    stopping = threading.Event()
    readings = []

    def watch():
        while not stopping.wait(.005):
            readings.append(total(counters.lib.memory_bytes))

    readings.append(total(counters.lib.memory_bytes))
    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    result = {}
    try:
        first = total(counters.lib.storage_bytes)
        before = counters.read(process.pid)
        yield result
        after = counters.read(process.pid)
        last = total(counters.lib.storage_bytes)
    finally:
        stopping.set()
        thread.join()
    readings.append(total(counters.lib.memory_bytes))
    if pids_for(process, runner) != pids:
        raise RuntimeError("server runner changed during measurement")
    result.update(process_disk_read_bytes=increase(first,last),
                  device_read_bytes=increase(before[0],after[0]),
                  device_read_ops=increase(before[1],after[1]),
                  sampled_rss_bytes=max(readings) if min(readings)>0 else None,
                  rss_samples=len(readings),rss_processes=len(pids))
    if runner:
        result.update(version="0.40.22",runner=process.runner_info.get("runner"),
                      context=process.runner_info.get("context_length"),
                      peak_rss_bytes=result["sampled_rss_bytes"])
