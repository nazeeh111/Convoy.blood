"""A small, independently checkable obstruction to a zero-reload schedule.

At a boundary after finishing one graph callback, every key already used
and required in a still unavailable row must occupy a slot. Deliberately
ignore transient uses. Failure of this relaxed test proves impossibility.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import audit_log
from cache_bound import require, routes
from lifetime import replay

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT/"results/trace/limits"


def states(lane):
    # Plain sets and unions keep this independent of the bit-mask solver.
    out = []
    for i in range(len(lane)+1):
        before = set().union(*lane[:i])
        current = set(lane[i]) if i<len(lane) else set()
        after = set().union(*lane[i+1:])
        out.append((before,current,after))
    return out


def certificate():
    info = json.loads((FOLDER/"capacity.json").read_text())
    raw,s,_ = audit_log.capacity(ROOT)
    lanes = routes(raw,s["experts"])
    left,right = map(states,lanes)
    m,n = len(left)-1,len(right)-1
    word = info["path"]
    slots = replay(*lanes,word)
    require(slots==info["lower"]==info["upper"],"wrong slot count")
    # Minimum peak mandatory occupancy along any path from the start
    # through each vertex. Allow one advance at a time in either order.
    distance = [[-1]*(m+1) for _ in range(n+1)]
    a,b = [],[]
    for j,(done_b,head_b,later_b) in enumerate(right):
        ax,by = [],[]
        for i,(done_a,head_a,later_a) in enumerate(left):
            past = done_a|done_b
            future = later_a|later_b
            ax.append(len((past|head_a)&future) if i<m else -1)
            by.append(len((past|head_b)&future) if j<n else -1)
            incoming = []
            if i:
                incoming.append(max(distance[j][i-1],ax[i-1]))
            if j:
                incoming.append(max(distance[j-1][i],b[j-1][i]))
            distance[j][i] = min(incoming,default=0)
        a.append(ax)
        b.append(by)
    require(distance[n][m]==slots,"the relaxed obstruction did not reach the actual path")
    path = [[0,0]]
    i=j=0
    for move in word.lower():
        if move=="a":
            require(a[j][i]<=slots,"first request needs more slots")
            i+=1
        else:
            require(b[j][i]<=slots,"second request needs more slots")
            j+=1
        path.append([i,j])
    require((i,j)==(m,n),"schedule is incomplete")
    cut=[]
    for j,row in enumerate(distance):
        for i,d in enumerate(row):
            if d>=slots:
                continue
            if i<m and row[i+1]>=slots:
                cut.append([i,j,"a",a[j][i]])
            if j<n and distance[j+1][i]>=slots:
                cut.append([i,j,"b",b[j][i]])
    require(min(e[-1] for e in cut)==slots,"incorrect cut")
    return dict(slots=slots,stride=info["slot_bytes"],distance=distance,path=path,cut=cut)


def counts(doc,limit):
    grid=doc["distance"]
    active=[(i,j) for j,row in enumerate(grid) for i,cost in enumerate(row) if cost<=limit]
    return len(active),max(i+j for i,j in active)


def figure(view):
    # The shading uses the exact forward search. The cut on the left was
    # checked with the simpler, relaxed test, which can admit more states.
    from slot_view import build
    raw,shape,_=audit_log.capacity(ROOT)
    doc=build(routes(raw,shape["experts"]),slot_bytes=view["stride"])
    grid=doc["grid"]
    size=doc["width"]
    require(size==doc["height"]==85 and doc["minimum"]==83, "different graphic geometry")
    require(all((q<83)==(view["distance"][j][i]<83) for k,q in enumerate(grid)
                for j,i in [divmod(k,size)]), "unexpected reachable set")
    require(counts(view,82)==(552,53) and len(view["cut"])==57,"different obstruction")
    width=900
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="558" viewBox="0 0 {width} 558" '
           'role="img" aria-labelledby="title desc" font-family="system-ui, sans-serif">',
           '<title id="title">One extra slot lets both requests finish without reloading</title>',
           '<desc id="desc">Two requests have 84 graph rows each. With 82 slots, every path out of '
           '552 reachable states requires more memory. With 83 slots there is a verified route from '
           'zero to 84 on both axes. Other model memory is excluded.</desc>',
           '<rect width="900" height="558" fill="#f8f9f6"/>']
    def label(x,y,s,size=15,color="#183642",weight=500,anchor="start"):
        parts.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" font-size="{size}" '
                     f'font-weight="{weight}">{s}</text>')
    label(38,37,"Can both requests finish without a reload?",25,weight=680)
    label(38,62,"Each step closes one graph row. Right advances request 1. Up advances request 2.",16,"#435e65")
    y=133
    for x,s in ((66,82),(496,83)):
        label(x,105,str(s)+" slots",23,"#963907" if s==82 else "#016457",680)
        label(x+340,104,"Blocked" if s==82 else "Fits",18,
              "#963907" if s==82 else "#016457",650,"end")
        parts.append(f'<rect x="{x}" y="{y}" width="340" height="340" fill="#e2e8e8"/>')
        path=[]
        for j in range(85):
            begin=None
            for i in range(86):
                on=i<85 and grid[j*85+i]<=s
                if on and begin is None:
                    begin=i
                if not on and begin is not None:
                    n=4*(i-begin)
                    path.append(f"M{x+4*begin} {y+4*(84-j)}h{n}v4h-{n}Z")
                    begin=None
        parts.append('<path fill="#8dd2c1" d="'+"".join(path)+'"/>')
        for tick in (0,28,56,84):
            px=x+2+tick*4
            py=y+338-tick*4
            if tick in (28,56):
                parts.append(f'<path stroke="#f8f9f6" stroke-width="1" d="M{px} {y}v340M{x} {py}h340"/>')
            label(px,y+361,tick,14,"#37545c",500,"middle")
            label(x-9,py+5,tick,14,"#37545c",500,"end")
        if s==82:
            wall=[]
            for i,j,move,cost in view["cut"]:
                wall.append(f"M{x+4*i+4} {y+4*(84-j)}v4" if move=="a" else f"M{x+4*i} {y+4*(84-j)}h4")
            parts.append('<path fill="none" stroke="#a74013" stroke-linecap="square" stroke-width="3" d="'+"".join(wall)+'"/>')
            label(x+76,y+130,"57 exits from this region",17,weight=630)
            label(x+76,y+155,"Each needs at least 83 slots",16)
            parts.append(f'<path d="M{x+110} {y+216}l32 -44" stroke="#a74013" fill="none" stroke-width="1.8"/>')
        else:
            points=" ".join(f"{x+2+4*i},{y+338-4*j}" for i,j in view["path"])
            for color,thick in (("#ffffff",7),("#163c51",3.7)):
                parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="{thick}" '
                             f'stroke-linejoin="round" points="{points}"/>')
            label(x+170,y+286,"Verified path",17,weight=630)
            label(x+170,y+310,"All 168 rows",16)
        for xx,yy in ((x+2,y+338),(x+338,y+2)):
            parts.append(f'<circle cx="{xx}" cy="{yy}" r="5" stroke="#fff" stroke-width="2" fill="#163c51"/>')
    parts.append('<rect x="38" y="522" width="18" height="13" fill="#8dd2c1"/>')
    label(63,534,"Reachable without discarding a needed key",15)
    label(860,534,"Offline capacity test · 318 keys across layers",15,"#435e65",500,"end")
    return "\n".join(parts+["</svg>",""])


def verify(folder,write=False):
    view=certificate()
    paths={"threshold.svg":figure(view).encode(),
           "frontier.json":(json.dumps(dict(slots=82,reachable=552,max_rows=53,cut=view["cut"]),
                                     separators=(",",":"))+"\n").encode()}
    for name,data in paths.items():
        path=folder/name
        if write:
            with path.open("xb") as f:
                f.write(data)
        require(path.read_bytes()==data,"different capacity certificate")
    print("Checked all 57 exits from 552 states. At most 53 of 168 rows with 82 slots.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write",action="store_true",help="create new files, refusing existing paths")
    p.add_argument("--folder",type=Path,default=FOLDER)
    o=p.parse_args()
    verify(o.folder,o.write)
