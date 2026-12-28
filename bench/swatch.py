"""Deterministic, disjoint synthetic color values for a state isolation task."""
from __future__ import annotations

import random
from typing import NamedTuple

HEX="0123456789ABCDEF"
SEEDS={"train":18017,"dev":85213,"test":71308}
PAIRS=32


def split(value):
    """Each six-digit label belongs to exactly one split, regardless of seed."""
    if len(value)!=6 or any(c not in HEX for c in value):raise ValueError("bad color")
    residue=int(value,16)%31
    return "test" if residue==0 else "dev" if residue==1 else "train"


class Case(NamedTuple):
    a:str
    b:str
    key:str

    @property
    def answer(self):
        return self.a if self.key=="A" else self.b

    def messages(self):
        return [dict(role="user",content=f"A={self.a} B={self.b}"),
                dict(role="assistant",content="OK"),dict(role="user",content=self.key+"?")]

    def render(self):
        return "".join("<|im_start|>"+m["role"]+"\n"+m["content"]+"<|im_end|>\n"
                       for m in self.messages())+"<|im_start|>assistant\n"

    def input_ids(self):
        ids=[]
        for m in self.messages():
            ids.extend([256,*m["role"].encode(),10,*m["content"].encode(),257,10])
        return ids+[256,*b"assistant\n"]


def stream(name):
    rng=random.Random(SEEDS[name])
    used=set()
    while True:
        value=f"{rng.randrange(1<<24):06X}"
        if value not in used and split(value)==name:
            used.add(value)
            yield value


def examples(name):
    """Never reuse a color during training. Choose the query independently."""
    colors=stream(name)
    rng=random.Random(SEEDS[name]+1)
    while True:
        yield Case(next(colors),next(colors),rng.choice(("A","B")))


def suite():
    """Interleave independent conversations before a changed history returns."""
    colors=stream("test")
    pairs=[(next(colors),next(colors)) for _ in range(PAIRS)]
    result=[]
    # Reorder the same pairs at each pass. A and B always refer to
    # locations in the first message, never to a previous connection.
    for key,swap,shift in (("A",False,0),("A",True,7),("B",True,11),("B",False,19)):
        for a,b in pairs[shift:]+pairs[:shift]:
            result.append(Case(b,a,key) if swap else Case(a,b,key))
    return result
