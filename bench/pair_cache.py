"""Offline bounds on compulsory expert loads with two ordered requests.

A row is the set of distinct (layer, expert) keys required at one callback.
The live scheduler never sees these future rows. No timing assumptions.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations

from cache_bound import require


def masks(rows, names):
    """Compress observed labels only. A large model ID never indexes an array."""
    result = []
    last = {}
    separation = len(rows)+1
    for i, row in enumerate(rows):
        keys = set(row)
        require(keys and all(type(k) is int and k >= 0 for k in keys), "invalid expert row")
        bits = 0
        for k in keys:
            if k in last:
                separation = min(separation, i-last[k])
            last[k] = i
            bits |= 1 << names.setdefault(k, len(names))
        result.append(bits)
    return result, separation if len(last) < sum(q.bit_count() for q in result) else None


def horizon(left, right, maximum):
    """A distance of d permits d consecutive rows without repeated keys."""
    require(type(maximum) is int and 1 <= maximum <= 64, "choose a horizon from 1 to 64")
    return min(maximum, left or maximum, right or maximum)


def profiles(lane, h):
    """For each position retain unions over the next zero through h rows."""
    result = []
    for start in range(len(lane)+1):
        spans = [0]
        for row in lane[start:start+h]:
            spans.append(spans[-1] | row)
        result.append(spans)
    return result


def charge(full, required, partial, previous, credit, lower, priced):
    """Verify a phase cost plus the lower bound for its continuation.

    Every key in full is charged. One of required must also occur when
    required is nonempty. At the exit some keys in partial may be served.
    The continuation costs at least lower and at least priced less the
    number already served in that row. At most |partial|-1 can be served.
    """
    extra = bool(required and not full & required)
    n = full.bit_count()+extra
    shared = (full & partial).bit_count()+int(extra and bool(required & partial))
    covered = min(shared, max(0, partial.bit_count()-1))
    # Immediately after the last row completed, one known slot held
    # a key from that row. If none can contribute, discount one less.
    if previous and not previous & (full | required | partial):
        credit -= 1
    return max(lower, n-credit+max(lower, priced-covered))


def lower_bound(a, b, slots, h):
    """Reverse the grid of completed rows. Both first rows start untouched.

    At each cut the lane triggering it is clean. For the other lane
    compute two lower bounds, one on future loads and one on future loads
    plus the number of its current keys served before this cut.
    """
    require(a and b and 1 <= h <= 64 and slots > 0, "empty request or invalid budget")
    if len(b) > len(a):
        a,b = b,a
    m,n = len(a),len(b)
    x,y = profiles(a,h),profiles(b,h)
    a,b = [*a,0],[*b,0]
    # Layer heights are h at most, even if one chain finishes much earlier.
    left = [[None]*(n+1) for _ in range(h+1)]
    right = [[None]*(n+1) for _ in range(h+1)]
    inf = 1+sum(k.bit_count() for k in a+b)
    for i in range(m,-1,-1):
        row = i%(h+1)
        for j in range(n,-1,-1):
            if m-i <= h and n-j <= h:
                moves = [(m-i,n-j,0,0,0)]
            else:
                # Linearize simultaneous completions. One lane reaches h
                # first and the other has advanced strictly fewer rows.
                moves = []
                if m-i >= h:
                    after = left[(i+h)%(h+1)]
                    for r in range(min(h,n-j+1)):
                        moves.append((h,r,b[j+r],*after[j+r]))
                if n-j >= h:
                    for r in range(min(h,m-i+1)):
                        moves.append((r,h,a[i+r],*right[(i+r)%(h+1)][j+h]))
            plain_a = paid_a = plain_b = paid_b = cold = inf
            for u,v,tail,lo,paid in moves:
                whole = x[i][u] | y[j][v]
                if i == j == 0:
                    cold = min(cold,charge(whole,0,tail,0,0,lo,paid))
                    continue
                # If the other lane completed no row, some of its exit
                # keys might have been served even before this phase.
                if v:
                    base = x[i][u] | y[j+1][v-1]
                    value = charge(base,b[j],tail,a[i-1],slots,lo,paid)
                else:
                    value = charge(whole,0,tail,a[i-1],slots,lo,lo)
                plain_a = min(plain_a,value)
                paid_a = min(paid_a,charge(whole,0,tail,a[i-1],slots,lo,paid))
                if u:
                    base = x[i+1][u-1] | y[j][v]
                    value = charge(base,a[i],tail,b[j-1],slots,lo,paid)
                else:
                    value = charge(whole,0,tail,b[j-1],slots,lo,lo)
                plain_b = min(plain_b,value)
                paid_b = min(paid_b,charge(whole,0,tail,b[j-1],slots,lo,paid))
            if i == j == 0:
                return cold
            left[row][j] = plain_a, max(plain_a,paid_a)
            right[row][j] = plain_b, max(plain_b,paid_b)
    raise ValueError("missing entry state")


def pair(a,b,slots,maximum):
    require(type(slots) is int and slots >= 1, "missing expert slots")
    names = {}
    left,ga = masks(a,names)
    right,gb = masks(b,names)
    h = horizon(ga,gb,maximum)
    return lower_bound(left,right,slots,h)


def project(sequences, bounds):
    """Invert the largest possible sum of all pair charges for L loads.

    A cached copy used by r distinct requests can count at most once in
    each pair touching those requests. Each row assigns one use per key.
    Placing copies as evenly as possible maximizes this concave credit.
    """
    n = len(sequences)
    require(2 <= n <= 16 and len(bounds)==n*(n-1)//2, "missing pair floors")
    counts = defaultdict(Counter)
    for i,rows in enumerate(sequences):
        for row in rows:
            for k in set(row):
                counts[k][i] += 1
    # The first copy of every key is mandatory. Subsequent copies
    # have nonincreasing marginal credit. Pool their gains by value.
    debt = sum(bounds)
    increments = Counter()
    for uses in counts.values():
        freqs = sorted(uses.values())
        full = 0
        left = 0
        before = 0
        last = n*(n-1)//2
        for copies in range(1,sum(freqs)+1):
            while left < len(freqs) and freqs[left] <= copies:
                full += freqs[left]
                left += 1
            total = full + copies*(len(freqs)-left)
            q, r = divmod(total, copies)
            # g(t) = (n-1)t - t(t-1)/2 for one copy used by t requests.
            now = (n-1)*total - copies*q*(q-1)//2 - r*q
            gain = now-before
            require(0 <= gain <= last, "invalid marginal pair credit")
            if copies == 1:
                debt -= gain
            elif gain:
                increments[gain] += 1
            else:
                break
            before,last = now,gain
    result = len(counts)
    for gain in sorted(increments,reverse=True):
        if debt<=0:
            break
        use = min(increments[gain],(debt+gain-1)//gain)
        result += use
        debt -= use*gain
    require(debt<=0, "pair floors contradict the total available work")
    # Even a single pair can force extra reloads. Its floor cannot
    # already include keys that neither member uses.
    sets = [set(k for row in lane for k in row) for lane in sequences]
    separate = max(cost + len(counts) - len(x | y)
                   for cost,(x,y) in zip(bounds,combinations(sets,2),strict=True))
    return max(result,separate)
