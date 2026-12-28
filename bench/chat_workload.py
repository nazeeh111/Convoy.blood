"""One-turn Cues chat, with matched framing and explicit cache accounting."""
from __future__ import annotations

import json
import time


def messages(cue):
    return [{"role":"user","content":cue+":"}]


def render(cue):
    return "<|im_start|>user\n"+cue+":<|im_end|>\n<|im_start|>assistant\n"


def length(cue):
    # The three ChatML marker strings each encode to one Cues token.
    text=render(cue).replace("<|im_start|>","X").replace("<|im_end|>","X")
    return len(text.replace("zz","X").encode())


def probe(ctrl,mode):
    # Check an input from the tuning partition, outside the measured period.
    if mode=="llama-server":
        actual=ctrl.json("/apply-template",dict(messages=messages("king")))
        if actual.get("prompt")!=render("king"):
            raise ValueError("unexpected llama.cpp chat framing")
    elif mode=="ollama":
        info=ctrl.json("/api/show",dict(model="convoy"))
        expected=("{{- range .Messages }}<|im_start|>{{ .Role }}\n{{ .Content }}<|im_end|>\n"
                  "{{ end }}<|im_start|>assistant\n")
        if info.get("template")!=expected or info.get("system"):
            raise ValueError("unexpected Ollama chat framing")


def response_sse(response):
    first=finish=usage=timing=None
    pieces=[]
    end=False
    for line in response:
        if not line.strip() or line.startswith(b":"):continue
        if end or not line.startswith(b"data:"):raise ValueError("bad SSE framing")
        event=line[5:].strip()
        if event==b"[DONE]":
            end=True
            continue
        obj=json.loads(event)
        if "error" in obj or usage is not None:raise ValueError("error or duplicate usage")
        choices=obj["choices"]
        if choices:
            if len(choices)!=1 or finish is not None:raise ValueError("unexpected choice")
            item=choices[0]
            delta=item["delta"]
            if item["index"]!=0 or delta.get("role","assistant")!="assistant" or delta.get("reasoning_content"):
                raise ValueError("unexpected participant or reasoning")
            content=delta.get("content") or ""
            if content and first is None:first=time.perf_counter_ns()
            pieces.append(content)
            finish=item["finish_reason"]
        if obj.get("usage") is not None:
            usage=obj["usage"]
            timing=obj["timings"]
            if finish!="stop":raise ValueError("usage before stop")
    if not end or first is None or finish!="stop" or usage is None:
        raise ValueError("incomplete chat stream")
    prompt=usage["prompt_tokens"]
    cached=usage["prompt_tokens_details"]["cached_tokens"]
    if timing["cache_n"]!=cached or timing["prompt_n"]+cached!=prompt:
        raise ValueError("llama.cpp prompt accounting changed")
    return "".join(pieces),first,prompt,cached,usage["completion_tokens"]


def response_ndjson(response,mode):
    first=final=None
    pieces=[]
    for line in response:
        if not line.strip():continue
        obj=json.loads(line)
        if final is not None or "error" in obj:raise ValueError("error or data after completion")
        message=obj["message"]
        if message["role"]!="assistant" or message.get("thinking"):
            raise ValueError("unexpected participant or thinking")
        content=message["content"]
        if content and first is None:first=time.perf_counter_ns()
        pieces.append(content)
        if obj["done"]:final=obj
    if first is None or final is None or final["done_reason"]!="stop":
        raise ValueError("incomplete chat stream")
    # Convoy clears private KV on every admission. Ollama reports cached
    # prompt tokens separately, included in its full prompt count.
    cached=final["prompt_eval_cached_count"] if mode=="ollama" else 0
    return "".join(pieces),first,final["prompt_eval_count"],cached,final["eval_count"]


def stream(c,cue,mode,limit,reuse):
    start=time.perf_counter_ns()
    if mode=="llama-server":
        body=dict(model="convoy",messages=messages(cue),stream=True,temperature=0,
                  max_tokens=limit,repeat_penalty=1,cache_prompt=reuse,
                  stream_options=dict(include_usage=True))
        r=c.start("/v1/chat/completions",body)
    else:
        body=dict(model="convoy",messages=messages(cue),stream=True,
                  options=dict(temperature=0,repeat_penalty=1.0,num_predict=limit))
        r=c.start("/api/chat",body)
    if r.status!=200:raise ValueError((mode,r.status,r.read()[:512]))
    text,first,prompt,cached,reported=(response_sse(r) if mode=="llama-server" else response_ndjson(r,mode))
    elapsed=time.perf_counter_ns()-start
    n=len(text.encode())
    if mode=="llama-server" and not reuse and cached:raise ValueError("unexpected llama.cpp prefix reuse")
    if reported!=n+int(mode in ("llama-server","ollama")):
        raise ValueError(("unexpected EOS accounting",mode,reported,n))
    return dict(text=text,tokens=n,prefill=prompt,cached=cached,reported_eval=reported,
                first_ns=first-start,elapsed_ns=elapsed)


def verify_stats(scope,mode,agents,stats,samples,cmd):
    """Separate token counts from reader-side work, for fresh and cached runs."""
    for sample in samples:
        count=sample["cached"]
        if type(count) is not int or not 0<=count<sample["prefill"]:
            raise ValueError("bad prefix-cache counter")
        can_reuse=scope=="server" and (mode=="ollama" or
                    (mode=="llama-server" and "--cache-prompt" in cmd))
        if count and not can_reuse:raise ValueError("unrequested cache reuse")
        delta=int(scope=="server" and mode in ("llama-server","ollama"))
        if sample["reported_eval"]!=sample["tokens"]+delta:raise ValueError("inconsistent completion size")
    if mode not in ("convoy","interleaved"):return
    # For these short, EOS-terminated answers every content token is
    # evaluated once again to obtain the next token or the final EOS.
    ranks=sum(4*t["prefill"]+2+6*t["tokens"] for t in samples)
    if not (stats["rank_outputs"]==ranks and stats["completed"]==stats["admitted"]==len(samples)
            and stats["active_requests"]==stats["parked_requests"]==stats["pending_ranks"]==0
            and 0<stats["peak_active_requests"]<=agents
            and stats["max_decoders_on_miss"]<=stats["max_lanes_on_miss"]<=stats["peak_active_requests"]
            and stats["max_turn_gap"]<=stats["turn_gap_limit"]==agents
            and stats["failures"]==stats["cancelled"]==stats["rejected"]==0):
        raise ValueError("chat work, concurrency or routing metrics disagree")
    if (stats["max_decoders_on_miss"]>1)!=bool(stats["decode_shared_reads"]):
        raise ValueError("inconsistent shared decoder counters")
    if mode=="interleaved" and stats["max_lanes_on_miss"]>1:
        raise ValueError("control grouped a read")
