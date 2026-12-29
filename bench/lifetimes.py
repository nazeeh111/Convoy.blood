"""Offline lower bound for one fixed sequence of control references."""
from bisect import bisect_left
from collections import defaultdict


def windows(events,layers,capacity,stagger):
    """Map each use to its legal interval of tag lifetimes, in deadline order.

    Tick 2t-1 is the last opportunity to consume a victim on turn t.
    Tick 2t is the deadline of the private reference. No numeric scheduling
    or joint work information is used when reconstructing these intervals.
    """
    stack=[]
    ends=defaultdict(list)
    requests=defaultdict(list)
    last_visit={}
    current={}
    admitted={}
    previous=0
    for t,lane,j,k,cold in events:
        if not previous<t or cold!=(k not in stack):
            raise ValueError("invalid order or private hit")
        previous=t
        if current.get(lane)!=j:
            if j!=current.get(lane,-1)+1:raise ValueError("invalid row sequence")
            current[lane]=j
            if j==0:ready=8*(5*lane%layers) if stagger else 0
            else:ready=last_visit[lane]+((3*lane+7*(j-1)+1)%5 if stagger else 0)
            admitted[lane]=2*ready+1
        last_visit[lane]=t
        if admitted[lane]>=2*t:raise ValueError("private use before admission")
        if cold:
            if len(stack)==capacity:
                old=stack.pop()
                ends[old][-1]=2*t-1
            ends[k].append(None)
        else:stack.remove(k)
        stack.insert(0,k)
        requests[k].append((admitted[lane],len(ends[k])-1))
    for key in stack:ends[key][-1]=2*previous
    for key,uses in requests.items():
        intervals=[]
        for release,right in uses:
            left=bisect_left(ends[key],release)
            if left>right:raise ValueError("unservable request")
            intervals.append((left,right))
        yield key,len(ends[key]),intervals


def disjoint(intervals):
    """The earliest remaining right endpoint gives the next disjoint witness."""
    last=-1
    count=0
    for start,end in intervals:
        if start>last:
            last=end
            count+=1
    return count


def lower_bound(events,layers,capacity,stagger):
    return sum(disjoint(intervals) for _,_,intervals in windows(events,layers,capacity,stagger))
