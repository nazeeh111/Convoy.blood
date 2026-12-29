# Can a waiting decoder lose its turn?

The [Blood scheduler](../src/schedule.blood) and [adaptive grace calculation](../src/adaptive.blood) have two separate obligations. Service opportunities must remain bounded in turns. An arrival cannot grant a fresh waiting budget to an older parked row. Neither bound controls the duration of a disk operation or OS preemption.

The [TLA+ model](../tests/formal/Service.tla) tracks each lane's age, remaining grace and cumulative intentional wait. It also tracks the next cyclic owner, whether read stalls permit grace and whether the last scheduler decision waited. A turn serves at least the owner. Other pending requests can share that turn, complete or remain parked. A new row can arrive during the read even when it has no matching key. It can also cancel. A partial dispatch, cancellation, hit or assistance gives no new budget to an older row.

The model deliberately allows a wider range of schedules than the runtime. Every ready row can be the nearest layer before urgency and any oldest row can win a tie. It permits arbitrary assistance and either stall band following each turn. A warm dispatch or a ready hit can proceed immediately. The model does not represent tensor data, individual ranks, transfer durations, tokenizer state, measured stall classification or numerical results. The [compiled tests](adaptive.md#regression-checks) check several of those separately.

## What the model checks

* A ready lane can be served within N cyclic owner turns or N + D turns with an urgency threshold D. Turn counting assumes owner turns continue. Idle and running graphs are outside that guarantee.
* The amount spent plus the remaining credit never exceeds the original budget. A late arrival comes with its own budget.
* A warm state cannot deliberately wait. A nonempty ready set has an eligible owner. Empty lanes have neither spent nor available grace.
* No reachable state lacks a legal next step. This is a safety check. It does not prove progress if the environment stops scheduling turns or an I/O operation never returns.

At three lanes with two ticks of grace, TLC 2.19 completed both full state spaces. The [receipt](../tests/formal/checked.json) pins the exact spec, configs and state counts. Neither run used a state constraint. Both exceeded the chart generator's 500-state display budget and had no counterexample, so neither produced a chart.

| Configuration | Generated | Distinct | Search depth including initial state | Largest gap in independent traversal | Public bound |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Cyclic](../tests/formal/Cyclic.cfg) | 188,371 | 4,236 | 11 | 3 | 3 |
| [Sweep with D = 2](../tests/formal/Sweep.cfg) | 575,605 | 8,694 | 11 | 4 | 5 |

The observed sweep bound is one turn tighter. The immediately preceding owner is younger or has already left when a different row first reaches urgency. It cannot count among older competitors. The runtime keeps its conservative advertised bound.

A [separate Python traversal](../tests/service_model.py) enumerates arrivals, cancellations, grace and owner turns using a tuple per lane. It checks generated transitions, distinct states and depth against TLC. Two deliberately faulty variants must fail. Ignoring the urgency threshold allows a row to starve. Renewing an existing lane's grace when another client arrives breaks the waiting bound.

## Reproduce

No model, network, Java or build is necessary to rerun the independent traversal.

```sh
python3 -B -E -S tests/service_model.py
```

To regenerate the model check, use a local TLC installation. Set `TLA2TOOLS` to the jar and run from the project directory. Each run uses a new private scratch folder. Keep or remove that folder according to your local evidence policy.

```sh
for rule in Cyclic Sweep; do
  scratch=$(mktemp -d)
  cp tests/formal/Service.tla "tests/formal/$rule.cfg" "$scratch/"
  (cd "$scratch" && java -Xmx192m -cp "$TLA2TOOLS" tlc2.TLC -workers 1 -config "$rule.cfg" Service)
done
```

The recorded run used the Stack+ statechart wrapper, which verifies its local Java and TLC dependencies. For a new report, copy the spec, config and [view](../tests/formal/view.mjs) into fresh scratch, switch into that directory and run `stack+ extra statechart Service.tla --config Sweep.cfg --view view.mjs --out report`. Use a new output folder for the cyclic config.
