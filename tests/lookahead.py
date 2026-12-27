"""Match one-step verification costs to the separately recorded replay."""
from collections import Counter
import csv
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bench"))
from lookahead import blocks


def table(file):
    with (ROOT/"results"/"trace"/file).open() as f:
        return [{k:(v if k=="model" else int(v)) for k,v in row.items()}
                for row in csv.DictReader(f)]


def main():
    sample=[[[[2,1],[3,2]],[[1,0],[1,2]]],
            [[[0,1],[0,3]],[[1,3],[2,1]]]]
    wide=list(blocks(sample,4,2,2,2))
    assert wide==[[2,1,0,1,1,0,1,3],[7,6,4,7,5,6,6,5]]
    narrow=list(blocks(sample,4,2,2,1))
    assert Counter(sum(wide,[]))==Counter(sum(narrow,[]))
    base=Counter()
    for row in table("waves.csv"):
        if not row["skew"]:
            base[row["model"],row["agents"],row["slots"]]+=row["fanout"]
    observed=set()
    for row in table("lookahead.csv"):
        key=row["model"],row["agents"],row["slots"]
        assert row["single_reads"]==base[key]
        assert 0<row["block_reads"]<=row["single_reads"]
        assert row["positions"]%row["block"]==0
        entry=key+(row["block"],)
        assert entry not in observed
        observed.add(entry)
    assert len(observed)==(16+12)*3*2
    print(f"verified {len(observed)} verification-cost comparisons against original wave counts")


if __name__=="__main__":
    main()
