"""How many equal expert slots suffice to serve the selected keys only once?

A row is an unordered set of immutable keys. No bypass, speculative reads,
deadlines, sequence predictions or partial weights. All inputs start cold.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict

from cache_bound import peak_live, require


def index(rows, labels):
    """Give each observed key one bit. Never allocate an array by maximum model ID."""
    result = []
    for row in rows:
        keys = set(row)
        require(keys and all(type(k) is int and k>=0 for k in keys), "invalid key row")
        result.append(sum(1<<labels.setdefault(k,len(labels)) for k in keys))
    require(result, "empty request")
    return result


def stages(rows):
    """Before each row record completed, unavailable and single-row keys."""
    after = [0]*(len(rows)+1)
    for j in range(len(rows)-1,-1,-1):
        after[j] = after[j+1] | rows[j]
    before = 0
    out = []
    for j,keys in enumerate(rows):
        future = after[j+1]
        out.append((before,future,keys,keys & ~(before|future)))
        before |= keys
    return out+[(before,0,0,0)]


def two(left,right, *, max_lead=None, slot_cap=None):
    """Minimum resident slots with no reloads and an executable row order.

    At each grid state either finish the left or the right row. A key whose
    occurrences all lie in the current rows can use a transient slot between
    closures. Track whether either lane has already used that opportunity
    since its current row became available.
    """
    ids = {}
    a,b = stages(index(left,ids)),stages(index(right,ids))
    m,n = len(left),len(right)
    all_a,all_b = a[-1][0],b[-1][0]
    # One pass minimizes memory under an optional lead bound. With a
    # fixed slot cap, another pass instead minimizes the maximum lead.
    require(max_lead is None or (type(max_lead) is int and max_lead>0), "invalid lead limit")
    require(slot_cap is None or (type(slot_cap) is int and slot_cap>0), "invalid slot limit")
    limit = len(ids)+1 if slot_cap is None else max(m,n)+1
    # A byte holds three two-bit decisions for neither row previously
    # served, the left served, or the right served. Only the older of the
    # two active rows can have used a transient slot on an earlier visit.
    path = bytearray((m+1)*(n+1))
    below = [(limit,)*3]*(n+1)
    for i in range(m,-1,-1):
        p,f,x,once_a = a[i]
        single_a = bool(once_a & ~all_b)
        current = [(limit,)*3]*(n+1)
        for j in range(n,-1,-1):
            if i==m and j==n:
                current[j] = (0,0,0)
                continue
            q,g,y,once_b = b[j]
            single_b = bool(once_b & ~all_a)
            hold = (p|q) & (f|g)
            # Count both the old and new live sets at the precise row
            # boundary. A newly unlocked key cannot be freed sooner.
            tx = (hold|(x & (f|g))).bit_count()
            ty = (hold|(y & (f|g))).bit_count()
            temp = hold.bit_count()+1
            # Count the advance retiring the first request, then let the
            # sole remaining request finish without a fictitious peer.
            gap_x = abs(i+1-j) if j<n else 0
            gap_y = abs(j+1-i) if i<m else 0
            if slot_cap is not None:
                tx = gap_x if tx<=slot_cap else limit
                ty = gap_y if ty<=slot_cap else limit
                temp = 0 if temp<=slot_cap else limit
            if i==m or (max_lead is not None and gap_x>max_lead):
                tx = limit
            if j==n or (max_lead is not None and gap_y>max_lead):
                ty = limit
            down = below[j]
            across = current[j+1] if j<n else (limit,)*3
            serve_x = max(temp,tx,down[2])
            serve_y = max(temp,ty,across[1])
            serve = min(serve_x,serve_y)
            action = 2+int(serve_y<serve_x)
            if once_a & once_b:
                # A key unique to these two rows has just this one
                # simultaneous opportunity. Both local sets may use it.
                costs = (serve,)*3
                code = action*21
            else:
                # A skipped transient slot cannot retire a row with
                # outstanding local one-use keys.
                dx,dy = max(tx,down[0]),max(ty,across[0])
                x0 = limit if single_a else dx
                y0 = limit if single_b else dy
                options = ((x0,y0), (dx, limit if single_b else max(ty,across[1])),
                           (limit if single_a else max(tx,down[2]),dy))
                costs = []
                code = 0
                for state,(go_x,go_y) in enumerate(options):
                    value = min(go_x,go_y,serve)
                    move = 0 if value==go_x else 1 if value==go_y else action
                    code |= move << (2*state)
                    costs.append(value)
            path[i*(n+1)+j] = code
            current[j] = costs
        below = current
    optimum = below[0][0]
    require(1<=optimum<limit,"no feasible zero-reload walk")
    word = []
    i = j = state = 0
    while i<m or j<n:
        move = (path[i*(n+1)+j] >> (2*state)) & 3
        word.append("abAB"[move])
        if move & 1:
            j += 1
            state = int(bool(move & 2 or state==1))
        else:
            i += 1
            state = 2 if move & 2 or state==2 else 0
        require(i<=m and j<=n,"invalid row advance")
    return optimum,"".join(word)


def lead(word):
    """Largest difference in closed rows while both requests still compete."""
    m,n = word.lower().count("a"),word.lower().count("b")
    i=j=peak=0
    for k in word.lower():
        if i==m or j==n:
            break
        i += k=="a"
        j += k=="b"
        peak = max(peak,abs(i-j))
    return peak


def balanced(left,right,maximum=None):
    """Minimize slots first, then minimize row lead without spending another slot."""
    slots,_ = two(left,right,max_lead=maximum)
    gap,word = two(left,right,slot_cap=slots)
    require(lead(word)==gap and (maximum is None or gap<=maximum) and replay(left,right,word)==slots,
            "balanced walk failed verification")
    return slots,gap,word


def execute(lanes,schedule):
    """Replay individual accesses and allocate concrete slots until the final use."""
    pos = [0]*len(lanes)
    pending = [set(lane[0]) for lane in lanes]
    uses = Counter(k for lane in lanes for row in lane for k in set(row))
    resident = {}
    free = []
    count = loads = 0
    for i,k in schedule:
        require(0<=i<len(lanes) and k in pending[i],"unselected key or premature row advance")
        if k not in resident:
            if not free:
                free.append(count)
                count += 1
            resident[k] = free.pop()
            loads += 1
        pending[i].remove(k)
        uses[k] -= 1
        if not uses[k]:
            free.append(resident.pop(k))
        if not pending[i]:
            pos[i] += 1
            if pos[i]<len(lanes[i]):
                pending[i] = set(lanes[i][pos[i]])
    require(not resident and loads==len(uses) and not any(uses.values()) and
            pos==list(map(len,lanes)), "missing, repeated or reloaded key")
    return count


def replay(left,right,word):
    """Build one access per required row key, independently of the grid solver."""
    lanes = left,right
    require(len(word)==len(left)+len(right),"wrong path length")
    openings = [0,0]
    positions = [0,0]
    active = defaultdict(list)
    spare = []
    for t,symbol in enumerate(word):
        require(symbol in "aAbB","invalid action")
        i = int(symbol in "bB")
        require(positions[i]<len(lanes[i]),"retired an absent row")
        if symbol in "AB":
            spare.append(t)
        for k in set(lanes[i][positions[i]]):
            active[k].append((i,openings[i],t))
        positions[i] += 1
        openings[i] = t+1
    # Use slots that are about to die first. Then process all one-off
    # accesses sequentially, followed by new loads spanning the next cut.
    events = []
    for k,jobs in active.items():
        first = min(end for _,_,end in jobs)
        last = max(start for _,start,_ in jobs)
        if first<last:
            for lane,start,end in jobs:
                t = max(first,start)
                require(t<=end,"invalid lifetime placement")
                events.append((t,2 if t==first else 0,k,lane))
        else:
            ix = bisect_left(spare,last)
            require(ix<len(spare) and spare[ix]<=first,"missing single-use slot")
            for lane,_,_ in jobs:
                events.append((spare[ix],1,k,lane))
    return execute(lanes,((lane,k) for _,_,k,lane in sorted(events)))


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length()-1
        mask ^= bit


def dependencies(lanes):
    """An edge u -> v means some request needs u in a strictly earlier row."""
    labels = {}
    encoded = [index(lane,labels) for lane in lanes]
    outgoing = [0]*len(labels)
    incoming = [0]*len(labels)
    for lane in encoded:
        for prior,after,keys,_ in stages(lane):
            for k in bits(keys):
                outgoing[k] |= after
                incoming[k] |= prior
    for i in range(len(labels)):
        outgoing[i] &= ~(1<<i)
        incoming[i] &= ~(1<<i)
    return labels,outgoing,incoming


def core(edges):
    """Find and directly verify an induced minimum out-degree witness."""
    keep = (1<<len(edges))-1
    floor = witness = 0
    while keep.bit_count()>floor:
        degree,i = min(((edges[k]&keep).bit_count(),k) for k in bits(keep))
        if degree+1>floor:
            floor,witness = degree+1,keep
        keep ^= 1<<i
    require(witness and all((edges[k]&witness).bit_count()>=floor-1 for k in bits(witness)),
            "invalid resident-set lower bound")
    return floor,witness


def opening_order(edges,back):
    """Place keys from last to first, preferring the smallest exposed set."""
    unplaced = (1<<len(edges))-1
    pending = 0
    order = []
    while unplaced:
        # At the new cut, every earlier key with an incoming edge from
        # a later key remains live. Break ties by predecessor count.
        def score(k):
            next_set = (pending|edges[k]) & unplaced
            return next_set.bit_count()-((next_set>>k)&1), -(back[k]&unplaced).bit_count(),k
        k = min(bits(unplaced),key=score)
        order.append(k)
        pending |= edges[k]
        unplaced ^= 1<<k
    return list(reversed(order))


def by_order(lanes,labels,order,backwards):
    """Produce actual row accesses. Delay any premature load until its first use."""
    priority = {k:i for i,k in enumerate(order)}
    events = []
    for i,lane in enumerate(lanes):
        ready = 0
        for j,row in enumerate(reversed(lane) if backwards else lane):
            end = ready
            for k in set(row):
                step = max(ready,priority[labels[k]])
                events.append((step,i,j,k))
                end = max(end,step)
            ready = end
    events.sort(reverse=backwards)
    return execute(lanes,((i,k) for _,i,_,k in events))


def opening_test(edges,slots,budget):
    """Find an opening order or certify that none fits. A budget exit is unknown.

    Work backwards from an empty suffix of keys. The outside successors of
    this suffix have already been opened and must still be resident when the
    next key first appears. A suffix is represented by its complement.
    """
    all_keys = (1<<len(edges))-1
    failed = {}
    used = 0

    def visit(before,boundary):
        nonlocal used
        if before in failed:
            return False
        if used>=budget:
            return None
        used += 1
        if before.bit_count()<slots:
            return list(bits(before))
        choices = []
        forced = None
        for k in bits(before):
            rest = before^(1<<k)
            exposed = (boundary|edges[k]) & rest
            if exposed.bit_count()>=slots:
                continue
            if not exposed & ~boundary:
                # Moving k to the front of the reverse search cannot add
                # any exposed earlier keys at this or a subsequent cut.
                choices = [(0,k,rest,exposed)]
                forced = k
                break
            choices.append((exposed.bit_count(),k,rest,exposed))
        for _,k,rest,exposed in sorted(choices):
            prefix = visit(rest,exposed)
            if prefix is None:
                return None
            if prefix is not False:
                return prefix+[k]
        failed[before] = forced
        return False

    order = visit(all_keys,0)
    if order is False:
        check_failure(edges,slots,failed)
    return order,used


def check_failure(edges,slots,failed):
    """Check the losing states without relying on their discovery order."""
    all_keys = (1<<len(edges))-1
    require(all_keys in failed and 0 not in failed, "missing root or dead terminal")
    for before,forced in failed.items():
        suffix = all_keys ^ before
        boundary = 0
        for k in bits(suffix):
            boundary |= edges[k] & before
        if forced is not None:
            require(before & (1<<forced) and not edges[forced] & before & ~boundary,
                    "unjustified forced move")
        choices = (forced,) if forced is not None else bits(before)
        for k in choices:
            rest = before^(1<<k)
            crossing = (boundary|edges[k]) & rest
            require(crossing.bit_count()>=slots or rest in failed, "unaccounted suffix extension")


def limits(lanes, *, cells=250000, max_keys=1024, aligned=None, budget=20000):
    """A certified interval for the least cache that can eliminate all reloads."""
    require(1<=len(lanes)<=16 and all(lanes), "expected nonempty request chains")
    lower = max(map(peak_live,lanes))
    if aligned is None:
        from cache_bound import aligned as waves
        aligned = peak_live(waves(lanes,len(lanes)))
    upper = aligned
    distinct = len({k for lane in lanes for row in lane for k in row})
    initial = lower
    visited = 0
    method = "one chain" if len(lanes)==1 else "aligned"
    if lower<upper and len(lanes)==2 and (len(lanes[0])+1)*(len(lanes[1])+1)<=cells and (
            (sum(map(len,lanes))+4)*(48+distinct//7)<32<<20):
        optimum,word = two(*lanes)
        require(lower<=optimum<=upper and replay(*lanes,word)==optimum, "pair walk and slot trace disagree")
        lower = upper = optimum
        method = "two chains"
    elif lower<upper and distinct<=max_keys:
        labels,fwd,rev = dependencies(lanes)
        lower = max(lower, core(fwd)[0], core(rev)[0])
        method = "precedence"
        for out,inc,backwards in ((fwd,rev,False),(rev,fwd,True)):
            if lower>=upper:
                break
            proposal = opening_order(out,inc)
            upper = min(upper,by_order(lanes,labels,proposal,backwards))
        while lower<upper and distinct<=64 and visited<budget:
            threshold = (lower+upper)//2
            order,count = opening_test(fwd,threshold,budget-visited)
            visited += count
            if order is None:
                break
            if order is False:
                lower = threshold+1
            else:
                width = by_order(lanes,labels,order,False)
                require(width<=threshold,"opening order did not admit a slot assignment")
                upper = width
    require(1<=lower<=upper<=aligned<=distinct, "inconsistent zero-reload capacity")
    return dict(lower=lower,upper=upper,exact=lower==upper,aligned=aligned,
                distinct=distinct,individual=initial,method=method,states=visited)
