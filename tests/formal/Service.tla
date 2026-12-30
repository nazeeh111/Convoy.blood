------------------------------ MODULE Service -------------------------------
EXTENDS Integers, FiniteSets
CONSTANTS N, D, Budget, Guarded
ASSUME /\ Guarded \in BOOLEAN /\ (Guarded => D = 0)
       /\ N \in 1..16 /\ D \in 0..4096 /\ Budget \in 1..10000

Lanes == 1..N
Idle == -1
VARIABLES age, credit, paid, cursor, slow, waiting

Ready == {i \in Lanes : age[i] # Idle}
Limit == N + D
Distance(i) == (i + N - cursor) % N

\* With a layer sweep, any ready row may be nearest until urgency
\* takes over. Permit every tie, including adversarial tie breaking.
Due(h) == {i \in Ready : N - age[i] <= h}
Tight == {h \in 1..N : Cardinality(Due(h)) = h}
Fits == Guarded => \A h \in 1..N : Cardinality(Due(h)) <= h

\* Allow any warm/cold transition, any layer order and any tie.
\* The owner has to belong to every prefix with no spare turn.
Eligible ==
    IF Guarded THEN {i \in Ready : \A h \in Tight : i \in Due(h)}
    ELSE IF D = 0
    THEN {i \in Ready : \A j \in Ready : Distance(i) <= Distance(j)}
    ELSE IF \E j \in Ready : age[j] >= D
         THEN {i \in Ready : \A j \in Ready : age[i] >= age[j]}
         ELSE Ready

Init ==
    /\ age = [i \in Lanes |-> Idle]
    /\ credit = [i \in Lanes |-> 0]
    /\ paid = [i \in Lanes |-> 0]
    /\ cursor = 1
    /\ slow = FALSE
    /\ waiting = FALSE

\* Any free lane can become ready, even during a grace window.
Arrive ==
    \E i \in Lanes \ Ready :
        /\ age' = [age EXCEPT ![i] = 0]
        /\ credit' = [credit EXCEPT ![i] = Budget]
        /\ paid' = [paid EXCEPT ![i] = 0]
        /\ UNCHANGED <<cursor, slow, waiting>>

Cancel ==
    \E i \in Ready :
        /\ age' = [age EXCEPT ![i] = Idle]
        /\ credit' = [credit EXCEPT ![i] = 0]
        /\ paid' = [paid EXCEPT ![i] = 0]
        /\ UNCHANGED <<cursor, slow, waiting>>

\* One unit of intentional grace. A smaller grant, a cache hit or an
\* existing group can always take Turn instead. External elapsed time
\* can only shorten the permitted intentional wait.
Grace ==
    /\ slow
    /\ Ready # {}
    /\ Cardinality(Ready) < N
    /\ \A i \in Ready : credit[i] > 0
    /\ credit' = [i \in Lanes |-> IF i \in Ready THEN credit[i] - 1 ELSE 0]
    /\ paid' = [i \in Lanes |-> IF i \in Ready THEN paid[i] + 1 ELSE 0]
    /\ waiting' = TRUE
    /\ UNCHANGED <<age, cursor, slow>>

\* A single-key miss can discover a new row between owner selection
\* and incrementing the turn number. Even a row with no match can be
\* captured. It must then count this turn against its own service gap.
\* A grouped miss instead stamps new rows after the increment, covered
\* by Arrive following Turn. Either kind can assist any subset.
Turn ==
    \E owner \in Eligible, late \in SUBSET (Lanes \ Ready) :
        \E served \in SUBSET (Ready \cup late) :
            /\ owner \in served
            /\ \E done \in SUBSET served :
                /\ age' = [i \in Lanes |->
                              IF i \in done THEN Idle
                              ELSE IF i \in served THEN 0
                              ELSE IF i \in late THEN 1
                              ELSE IF i \in Ready THEN age[i] + 1 ELSE Idle]
                /\ credit' = [i \in Lanes |-> IF i \in served THEN 0
                                  ELSE IF i \in late THEN Budget ELSE credit[i]]
                /\ paid' = [i \in Lanes |-> IF i \in done THEN 0 ELSE paid[i]]
                /\ cursor' = (owner % N) + 1
                /\ slow' \in BOOLEAN
                /\ waiting' = FALSE

Next == Arrive \/ Cancel \/ Grace \/ Turn

ServiceBound == \A i \in Ready : age[i] \in 0..(Limit - 1)
NoRestart == \A i \in Lanes : /\ paid[i] \in 0..Budget
                               /\ credit[i] \in 0..(Budget-paid[i])
WarmSkipsWait == waiting => slow
CanServe == Ready # {} => Eligible # {}
IdleIsClean == \A i \in Lanes \ Ready : credit[i] = 0 /\ paid[i] = 0
=============================================================================
