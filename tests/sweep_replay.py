"""Check every destination and an independent oldest-first scheduling rule."""
from itertools import product, permutations
import random
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from sweep_replay import COSTS, Cost, Lane, owner, simulate


def pick_checks():
    count = 0
    # States include dormant, newly parked, one turn from urgent and past due.
    for states in product((None,0,1,2,3),repeat=3):
        for levels in product(range(3),repeat=3):
            rows = [Lane(layer=l,last=6-(age or 0),mask=int(age is not None))
                    for age,l in zip(states,levels,strict=True)]
            for cur in range(3):
                active = [i for i,x in enumerate(states) if x is not None]
                urgent = [i for i in active if states[i]>=2]
                def rank(i):
                    return (-states[i] if urgent else (levels[i]-1)%3, (i-cur)%3)
                expected = min(urgent or active,key=rank,default=None)
                assert owner(rows,cur,1,3,6,2) == (expected,bool(urgent))
                rr = min(active,key=lambda i:(i-cur)%3,default=None)
                assert owner(rows,cur,1,3,6,0) == (rr,False)
                count += 2
    print(count,"owner checks")


def exact_delivery():
    count = 0
    rng = random.Random(38012)
    for _ in range(120):
        n = rng.randint(1,16)
        layers = rng.randint(1,7)
        experts = rng.randint(2,12)
        top = rng.randint(1,min(experts,8))
        seq = [[tuple(rng.sample(range(experts),top)) for _ in range(layers*rng.randint(1,4))]
               for _ in range(n)]
        expected = sorted((i,pos,rank,pos%layers,e) for i,stream in enumerate(seq)
                          for pos,row in enumerate(stream) for rank,e in enumerate(row))
        cost = rng.choice(list(COSTS.values()))
        for share,slots,width,d in ((False,1,1,0),(True,3,1,0),(True,4,4,1),
                                    (True,8,4,8),(True,5,5,32)):
            events = []
            rec = simulate(seq,layers,cost,slots=slots,width=width,slack=d,share=share,audit=events)
            assert sorted(events)==expected
            assert rec["max_turn_gap"]<=n+d
            assert 0<rec["ranges"]<=rec["fetches"]<=width*rec["ranges"]
            assert rec["fetches"]+rec["hits"]<=len(events)
            assert rec["elapsed_units"]>=len(events)+cost.payload*rec["fetches"]+cost.startup*rec["ranges"]
            if not share:
                assert rec["turns"]==len(expected) and rec["shared_misses"]==0
            count += 1
    print(count,"simulations, including different sequence lengths")


def hand_checks():
    # Two rows with reversed IDs and two more from another token. One cold
    # stripe, then hits. Distinct layers must never alias, even at the same ID.
    cost = Cost(7,3,0,False)
    for orders in permutations([0,1,2]):
        seq = [[tuple(orders),tuple(orders)],[(2,1,0),(2,1,0)]]
        for depth in (0,2,32):
            a = simulate(seq,1,cost,slots=3,width=3,slack=depth)
            b = simulate(seq,2,cost,slots=3,width=3,slack=depth)
            assert (a["ranks"],a["fetches"],a["hits"],a["ranges"]) == (12,3,3,1)
            assert (b["ranks"],b["fetches"],b["hits"],b["ranges"]) == (12,6,0,2)
            assert a["elapsed_units"] == 28 and b["elapsed_units"] == 44
    print("hand-counted hit, refill and transfer costs passed")


if __name__ == "__main__":
    hand_checks()
    pick_checks()
    exact_delivery()
