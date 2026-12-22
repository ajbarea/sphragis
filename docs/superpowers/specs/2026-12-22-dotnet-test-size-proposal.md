# .NET's planned test size from its development window

**Status: adopted on 2026-12-22**, after registration and before any test data was requested. It is
recorded in [Registered decisions](../../registered-decisions.md), goes into the OSF update filed
before the fetch, and the paper reports it as a deviation. The text below is the proposal as it was
decided on.

## What the plan says, and where it stops

Each replication member's number of runs (K) and smallest detectable effect are fixed before its
test window is fetched, both from simulations at a planned test size. That size is projected from the
training window's monthly rate, and the projection is refused when the same rate over-predicts the
development window by more than 15% (research log, 2026-10-01), because it could then overstate
the test window and so the study's power.

.NET is refused. The training rate, 290.5 changes a month once late merges are allowed for,
predicts 453 development changes, and 385 were found: 17.8% over
(`project-windows-dotnet-v3.json`). The plan gives no other way to size a member, so .NET has
no planned size, and without one neither its K nor its bound can be fixed.

## The proposal

.NET's planned test size is projected from its development window's own rate, by the same capture
model:

| | changes | captured | months | a month | twelve test months, 98.8% captured, rounded down |
|---|---|---|---|---|---|
| Training rate (refused) | 2,847 | 98.0% | 10 | 290.5 | 3,445 |
| Development rate (proposed) | 385 | 78.1% | 2 | 246.6 | **2,925** |

Its bound is simulated at that size. Its K, the number of runs, is simulated at both sizes, 2,925
and 3,445, and the larger K is taken, because the two err in opposite directions (below).

The 15% tolerance stays as it is, and the rule applies only to a member whose projection it
refuses. Apache's projection holds (1.3% over) and is unchanged, as are the three Gerrit
organizations'. The hypothesis, metric, interval, coverage rule for K and δ do not change.

## Why this size

- It is the smaller of the two, and a smaller planned window widens the simulated bounds
  (research log, 2026-10-01), so the bound cannot make .NET look better powered than the plan would.
- It comes from development data already frozen, and nothing about the test window is known.
- It is the most recent rate the study holds, and the lower count is the reason for the refusal.

## What is weak about it

- For K the smaller size is the lenient one. The coverage rule takes the smallest K whose simulated
  null reads false positives no more often than nominal. With more changes in the window the
  differences between runs weigh more, and too few runs then read false positives too often. So a K
  that passes at 2,925 changes can fail at 3,445, which is why K is simulated at both.
- It rests on two months and 385 changes. Counting error alone has a standard error of about 5%, a
  95% range of roughly 2,600 to 3,200 around 2,925, and the second month is corrected the most: the
  model puts 66% of October's changes in the corpus.
- Two months do not show a trend. With each month's changes divided by the share the capture model
  puts in the corpus, June to October 2025 run 301, 287, 233, 253 and 239, but December 2024 was as
  low (233) and January 2025 was 321. Slower merging than the model assumes would look the same as
  fewer changes.
- It was chosen after the refusal was seen. It cannot be checked against the development window,
  which it is fitted to.

## If arrivals keep falling, or recover

The registered small-window rule already covers a fall. At the fetch the realised count is compared
with the planned size. Below it, `power_at_size.py` reports the power and the smallest detectable
effect at the realised size, and if that effect is above δ the member is read as exploratory and
leaves the family's conjunction (`decomposition.small_window`, applied to members by
`replication_gate`). That case needs no other rule.

If arrivals recover, the window is larger than planned. The bound is then conservative, and K is
sized for a window up to 3,445 changes. Past that, more false positives than nominal are possible,
the exposure every member and organization has when its window exceeds its projection. No registered
rule reads it unless the per-run spread also exceeds its sizing bound (the spread rule, which
simulates at the realised size).

## What waits for it

.NET's simulation, its K under the coverage rule and its registered bound. Its 22 development runs
and its ten runs for outcome-neutral check 5 need no planned size.
