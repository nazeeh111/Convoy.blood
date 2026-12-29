"""Exact small-cohort optima and per-wave relaxations for covered verification.

Masks encode all selected experts in one of three independent layers. Nothing
in this module participates in the online selection of a draft or its width.
"""
from __future__ import annotations
from array import array
from itertools import product
from math import prod
from typing import NamedTuple

from shakespeare import need
from verification import EXPERTS,LAYERS,TOP,prefix_count,ranges

EMPTY=(0,)*LAYERS
COST=[ranges({k for k in range(EXPERTS) if (m>>k)&1}) for m in range(1<<EXPERTS)]


class Cost(NamedTuple):
    loads:int
    ranges:int
    waves:int


class Position(NamedTuple):
    # Prefix[k] contains all keys needed to advance 1+k decisions.
    prefix:tuple[tuple[int,...],...]

    @property
    def base(self):return self.prefix[0]


def encode(routes,width):
    return tuple(sum(1<<e for e in set(layer[:TOP*width])) for layer in routes)


def extract(cohort):
    paths=[]
    for lane in cohort:
        line=[]
        for decision in lane["steps"]:
            widest=decision["passes"][0]
            n=prefix_count(decision["guess"],widest["choices"])
            options=[]
            for k in range(1,n+2):
                route=encode(widest["routes"],k)
                need(route==encode(decision["passes"][-k]["routes"],k),"prefix changed in shorter target")
                options.append(route)
            line.append(Position(tuple(options)))
        # The target must have selected exactly these masks on the greedy path.
        for j,point in enumerate(line):
            cumulative=list(EMPTY)
            for k,mask in enumerate(point.prefix):
                for l in range(LAYERS):cumulative[l]|=line[j+k].base[l]
                need(tuple(cumulative)==mask,"oracle saw a noncanonical retained route")
        paths.append(tuple(line))
    return tuple(paths)


def exact(paths):
    """Three separate scalar minima. No claim that one path attains all three."""
    need(0<len(paths)<=4 and all(0<len(p)<=31 for p in paths),"use up to four 31-step paths")
    end=tuple(map(len,paths))
    sizes=[v+1 for v in end]
    strides=[prod(sizes[:k]) for k in range(len(paths))]
    # 32^4 entries at six bytes each, instead of a table of Python objects.
    infinity=65535
    table=array("H",[infinity])*((prod(sizes)-1)*3)
    explored=0

    def solve(state):
        nonlocal explored
        if state==end:return (0,0,0)
        slot=3*sum(j*stride for j,stride in zip(state,strides,strict=True))
        if table[slot]!=infinity:return table[slot],table[slot+1],table[slot+2]
        explored+=1
        mandatory=list(EMPTY)
        points=[]
        for i,j in enumerate(state):
            if j==end[i]:
                points.append(None)
                continue
            entry=paths[i][j]
            for l,mask in enumerate(entry.base):mandatory[l]|=mask
            points.append(entry)
        choices=[]
        for j,entry in zip(state,points,strict=True):
            if entry is None:
                choices.append((j,))
                continue
            k=1
            for mask in entry.prefix[1:]:
                if any(m&~u for m,u in zip(mask,mandatory,strict=True)):break
                k+=1
            choices.append(range(j+1,j+k+1))
        least=blocks=waves=infinity
        for child in product(*choices):
            a,b,c=solve(child)
            least=min(least,a)
            blocks=min(blocks,b)
            waves=min(waves,c)
        table[slot]=least+sum(m.bit_count() for m in mandatory)
        table[slot+1]=blocks+sum(COST[m] for m in mandatory)
        table[slot+2]=waves+1
        return table[slot],table[slot+1],table[slot+2]

    minimum=Cost(*solve((0,)*len(paths)))
    return minimum,explored


def envelopes(possible):
    """For each lane return possible unions supplied by all other lanes."""
    left=[{0}]
    for own in possible:left.append({a|b for a in left[-1] for b in own})
    tail={0}
    others=[]
    for i in range(len(possible)-1,-1,-1):
        others.append({a|b for a in left[i] for b in tail})
        tail={a|b for a in tail for b in possible[i]}
    return left[-1],others[::-1]


def relaxed(paths,visit=None):
    """Every real schedule is represented. Independent choices can be infeasible."""
    end=tuple(map(len,paths))
    indices=[{0} for _ in paths]
    loads=blocks=required=0
    for wave in range(max(end)):
        if any(stop not in indices[i] for i,stop in enumerate(end)):required+=1
        possible=[{j:(p[j].base if j<end[i] else EMPTY) for j in indices[i]} for i,p in enumerate(paths)]
        layers=[]
        for l in range(LAYERS):
            sets=[{key[l] for key in m.values()} for m in possible]
            whole,others=envelopes(sets)
            loads+=min(m.bit_count() for m in whole)
            blocks+=min(COST[m] for m in whole)
            layers.append(others)
        following=[set() for _ in paths]
        for i,path in enumerate(paths):
            peers=[layers[l][i] for l in range(LAYERS)]
            for j,root in possible[i].items():
                if j==end[i]:
                    following[i].add(j)
                    continue
                following[i].add(j+1)
                for k,keys in enumerate(path[j].prefix[1:],2):
                    missing=[mask&~root[l] for l,mask in enumerate(keys)]
                    if any(mask and not any(mask&~p==0 for p in peers[l])
                           for l,mask in enumerate(missing)):break
                    following[i].add(j+k)
        if visit is not None:visit(wave,indices,following)
        indices=following
    need(all(choices=={j} for j,choices in zip(end,indices,strict=True)),"relaxation did not terminate")
    return Cost(loads,blocks,required)


def dominance(lower,upper):
    return all(a<=b for a,b in zip(lower,upper,strict=True))
