"""Independent one-lane references for exact, multiline Cues prompts."""
from __future__ import annotations

from parity import invoke


def independent(model,prompts,batch,limit,ctx=256):
    # Hex is a line protocol for the benchmark executable only. The
    # untouched llama.cpp library receives the original prompt bytes.
    cmd=["build/llama-batch",model,1,1,batch,ctx,limit,1,"--hex-prompts"]
    rows,stats=invoke(cmd,[s.encode().hex() for s in prompts],trace=True)
    assert stats["completed"]==len(prompts)
    return [{k:r[k] for k in ("prompt_eval_count","layers","routes","token_ids")} for r in rows]


def shape(prompt,ref,batch,limit):
    # Cues is a byte vocabulary with exactly one two-byte merge and
    # two ChatML marker tokens. These test inputs contain no other specials.
    text=prompt.replace("<|im_start|>","X").replace("<|im_end|>","X").replace("zz","X")
    count=ref["prompt_eval_count"]
    assert count==len(text.encode())
    ids=ref["token_ids"]
    assert 0<=len(ids)<=limit and all(0<=x<260 for x in ids)
    sizes=[min(batch,count-i) for i in range(0,count,batch)]
    decode=len(ids)-int(len(ids)==limit)
    widths=[(m,m,int(i==len(sizes)-1)) for i,m in enumerate(sizes)]+[(1,1,1)]*decode
    assert ref["layers"]==[0,1,2]*len(widths)
    for n,row in zip((s for group in widths for s in group),ref["routes"],strict=True):
        assert len(row)==2*n and all(0<=e<8 for e in row)
        assert all(a!=b for a,b in zip(row[::2],row[1::2],strict=True))
    return len(sizes)-1


def required(record):
    """Independent callbacks can report zero-row tensors. They carry no work."""
    rows=[(i,r) for i,r in zip(record["layers"],record["routes"],strict=True) if r]
    return dict(layers=[i for i,r in rows],routes=[r for i,r in rows],
                token_ids=record["token_ids"],prompt_eval_count=record["prompt_eval_count"])
