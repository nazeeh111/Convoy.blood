# Can a waiting decoder lose its turn?

The [Blood scheduler](../src/schedule.blood) and [adaptive grace calculation](../src/adaptive.blood) have two separate obligations. Service opportunities must remain bounded in turns. An arrival cannot grant a fresh waiting budget to an older parked row. Neither bound controls the duration of a disk operation or OS preemption.

The [TLA+ model](../tests/formal/Service.tla) tracks each lane's age, remaining grace and cumulative intentional wait. It also tracks the next cyclic owner, whether read stalls permit grace and whether the last scheduler decision waited. A turn serves at least the owner. Other pending requests can share that turn, complete or remain parked. A new row can arrive during the read even when it has no matching key. It can also cancel. A partial dispatch, cancellation, hit or assistance gives no new budget to an older row.

The model deliberately allows a wider range of schedules than the runtime. Every ready row can be the nearest layer before urgency and any oldest row can win a tie. It permits arbitrary assistance and either stall band following each turn. A warm dispatch or a ready hit can proceed immediately. The model does not represent tensor data, individual ranks, transfer durations, tokenizer state, measured stall classification or numerical results. The [compiled tests](adaptive.md#regression-checks) check several of those separately.

## Use the turns freed by sharing

Suppose four lanes are active. Two have already waited two turns and neither has made progress. Both must receive service within the next two turns. Giving a third lane the next turn can break the promise even though no lane is on its last chance yet. Checking only for a single overdue row is too late.

The default stays cyclic. With `--deadline-order`, Convoy prefers a layer close to the last owner while honoring the same limit. With `--adaptive-reads` and no explicit sweep, it uses that preference while the width exceeds one. When warm it prefers the cyclic cursor again. **Both choices first pass the same deadline check.** Otherwise a cursor left behind by the layer order can skip a row on its last turn. The ordering adds no wait. The separate grace rule can still wait within its configured budget.

For N lanes, each parked row has a remaining deadline in owner turns. Subtract its age since capture or last actual service from N. The scheduler takes three steps.

1. Count how many rows are due by each horizon from one to N. A horizon is full when that many rows are due within it. Two rows due within two turns are one example.
2. If a full horizon exists, restrict the next owner to the rows due by the earliest full horizon. Otherwise any pending row is eligible.
3. In layer order, start at the previous owner's layer and search forward, wrapping at the last layer. Ties use cyclic lane order. In warm intervals use the first eligible lane from the cursor. Within a chosen lane the existing hit preference and original rank order are unchanged.

The [implementation](../src/schedule.blood) uses one fixed array of 17 counters including the unused zero position and two scans over at most 16 lanes. The rule reads no future routes or graph completion times. Multiple consumers of a transfer get independent service stamps. A service stamp means that a real rank was dispatched. It grants no new intentional wait.

### Why the limit holds

Maintain the following condition for every horizon h. At most h pending rows have a deadline at most h. It holds initially. Sorting rows by increasing deadline and assigning one slot per row gives a feasible schedule exactly when this condition holds. The guarantee assumes each row might need a turn of its own. No future overlap is required.

After a turn, each surviving unserved row has one less turn left. For a horizon h shorter than N − 1, consider the rows previously due by h + 1. If at most h were due, they still fit. If h + 1 were due, the chosen owner belonged to that set because it belonged to the earliest full horizon. Its new deadline is N or it has left. At most h remain. Service for peers, completed rows and cancellations only reduce the count. At h = N − 1, the just-served lane has age zero or is empty, leaving at most N − 1 other lanes. At h = N the lane limit itself suffices.

A capture before the turn counter advances has at least N − 1 turns left afterward, even if it did not share the transfer. A later capture has all N. The last two horizons already cover those arrivals. In the one-lane case a late competitor cannot exist. Deliberate waiting advances no turn counter. Thus a continuously parked lane must see progress by its Nth turn, through its own dispatch or a peer's. This concerns service of at least one outstanding rank. It is neither a promise to finish a full layer in N turns nor a bound in milliseconds.

The eligible set is also exact for the guarantee of **one distinct turn per row**. Choosing outside the earliest full horizon leaves too many rows for its remaining slots. Actual sharing can sometimes cover several of them. Convoy spends that flexibility after seeing shared work complete.

### Trace comparison

The [compiled replay](../results/trace/DEADLINE.md) compares the fixed layer preference with cyclic service on the same routes, clocks and storage settings. The largest staggered groups used 55,564 versus 102,833 logical expert loads across two 16-lane OLMoE cohorts and 8,404 versus 19,783 in one 12-lane Granite cohort. The two- and three-lane OLMoE totals increased. Some smaller cohorts also regressed even where the pooled result improved. At four Granite lanes, the first cohort rose from 8,182 to 8,516 while all three combined fell from 25,832 to 24,307. The detailed [per-cohort file](../results/trace/deadline.json) retains these losses.

The [original controller records](../results/trace/controller.json) pin each comparison. Fixed width four, eight slots and zero grace apply to both sides. The independent scheduling model checks every transfer, rank and dispatch in the compiled run. The tested [host](../bench/trace_host.cpp) used the BRT1 protocol from revision `1ff20fc`. The later rotating-delay extension does not affect those events. The [pretrained route sets](research.md) contain routing choices only. Granite here is a trace source. The replay does not add a Granite GGUF runtime.

## What the model checks

* A ready lane can be served within N owner turns in cyclic and deadline order, or N + D with an explicit sweep threshold D. In deadline order all pending rows still fit by their deadlines. Turn counting assumes owner turns continue. Idle and running graphs are outside that guarantee.
* The amount spent plus the remaining credit never exceeds the original budget. A late arrival comes with its own budget.
* A warm state cannot deliberately wait. A nonempty ready set has an eligible owner. Empty lanes have neither spent nor available grace.
* No reachable state lacks a legal next step. This is a safety check. It does not prove progress if the environment stops scheduling turns or an I/O operation never returns.

At three lanes with two ticks of grace, TLC 2.19 traversed all three state spaces. The [receipt](../tests/formal/checked.json) pins the exact spec, configs and counts. All runs exceeded the chart generator's 500-state display budget, used no state constraint and produced no counterexample.

| Configuration | Generated | Distinct | Search depth including initial state | Largest gap in independent traversal | Public bound |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Cyclic](../tests/formal/Cyclic.cfg) | 188,371 | 4,236 | 11 | 3 | 3 |
| [Deadline](../tests/formal/Deadline.cfg) | 402,148 | 5,556 | 10 | 3 | 3 |
| [Sweep with D = 2](../tests/formal/Sweep.cfg) | 575,605 | 8,694 | 11 | 4 | 5 |

The observed sweep bound is one turn tighter. The immediately preceding owner is younger or has already left when a different row first reaches urgency. It cannot count among older competitors. The runtime keeps its conservative advertised bound.

A [separate Python traversal](../tests/service_model.py) enumerates arrivals, cancellations, grace and owner turns using a tuple per lane. It checks generated transitions, distinct states and depth against TLC. The Python check reserves the first turn separately for each candidate and tries to fit the remaining deadlines. Four deliberately faulty variants must fail. Ignoring urgency allows starvation. Renewing grace on a new arrival breaks the wait budget. Waiting for one lane's last slot can overbook an earlier horizon. Resuming an unrestricted cyclic cursor when warm can break a previous promise. A [separate enumeration](../tests/deadline.py) tries the possible assignments for every multiset of deadlines and vacancies through eight lanes.

## Reproduce

No model, network, Java or build is necessary to rerun the independent traversal.

```sh
python3 -B -E -S tests/service_model.py
python3 -B -E -S tests/deadline.py
```

With the release binary, NumPy and the [pinned route files](controller-replay.md), rerun the full comparison in a new location. Resource pauses can resume from a verified prefix.

```sh
python3 -Bu bench/deadline_replay.py --routes .local/traces --out build/new-deadlines
python3 -B -E -S bench/deadline_replay.py --check build/new-deadlines
```

To regenerate the model check, use a local TLC installation. Set `TLA2TOOLS` to the jar and run from the project directory. Each run uses a new private scratch folder. Keep or remove that folder according to your local evidence policy.

```sh
for rule in Cyclic Sweep Deadline; do
  scratch=$(mktemp -d)
  cp tests/formal/Service.tla "tests/formal/$rule.cfg" "$scratch/"
  (cd "$scratch" && java -Xmx192m -cp "$TLA2TOOLS" tlc2.TLC -workers 1 -config "$rule.cfg" Service)
done
```

The recorded run used the Stack+ statechart wrapper, which verifies its local Java and TLC dependencies. For a new report, copy the spec, config and [view](../tests/formal/view.mjs) into fresh scratch, switch into that directory and run `stack+ extra statechart Service.tla --config Sweep.cfg --view view.mjs --out report`. Use a fresh output folder for each configuration.
