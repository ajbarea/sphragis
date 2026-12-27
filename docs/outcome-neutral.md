---
title: Outcome-neutral tests
description: What has to hold for the study to be interpretable, and the evidence each test can fire.
---

# Outcome-neutral tests

These are pre-specified checks on the apparatus, run before the confirmatory comparison. They
are neutral to the outcome: none of them can be passed by the hypothesis being true, and none
of them can be failed by it being false. **A failure withdraws the organization it fails on.**
It is reported as a deviation, an apparatus failure rather than a result, and the hypotheses are
read over the remaining organizations. Without Qt, or with Chromium's pool over check 4's
threshold, `H2` has no confirmatory cell and `H1` alone is read, at 95%. Check 1, the
contamination battery, is a reported measurement and withdraws nothing.

The withdrawal rule lives in
[`neutral.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/neutral.py):
`apparatus_holds` is true only when every check on a run passed, and `withdrawing_failures` reads
which failed checks withdraw an organization. There is no partial credit and no override: a
withdrawn organization's cells are not read. The gate takes each withdrawn organization with its
recorded battery, refuses one whose battery failed no check from 2 to 6 of its own (a foreign
arm's failure is `H2`'s, recorded in `H2_WITHDRAWN`), and reads the rest.

Each check returns its evidence beside its pass flag, so a run's JSON carries why it passed
and not only that it did. The pilot figures below are what each check returned on real model
output, and they are here to show that the check *can* fire rather than to preview a result.

A held-out example too long for the model is in no check either, for every run made since that rule
(proposed 2026-12-25; [Registered decisions](registered-decisions.md)). Apache's 32 development runs
were decoded before it, and the leakage and non-degeneracy checks they recorded still count the one
example it leaves out.

## 1. Contamination battery

Three methods, each comparing the post-cutoff corpus against a pre-cutoff control window from
the same projects: the time-based partition itself, Min-K%++ probability, and guided
completion measuring verbatim continuation. Min-K%++ runs on the base checkpoint, of which the
registered Instruct model is a fine-tune, because detection methods are reported inconsistent
on modern models and contamination introduced by instruction fine-tuning went undetected by
every method but one. Guided completion stays on the evaluated Instruct model.

This is the one check that returns no verdict, deliberately. With no published content cutoff
for the checkpoint, a post-versus-pre difference near zero means either no exposure or an
instrument blind to it, and the reading is pre-committed in the report rather than computed:
it is reported as an inconclusive exposure bound, never as evidence of absence.

Measured on six months each side, every membership statistic separates the windows by at
most 0.13:

| statistic | gap |
|---|---|
| Min-K% | -0.130 |
| Min-K%++ | -0.075 |
| Gap-K% | -0.056 |
| guided completion | +0.008 |

Gap-K% exists to be robust to distribution shift, and it returns the *smallest* separation of
the three, which is what the drift reading predicts rather than the memorization one. A
model-less bag-of-words classifier separates the same windows better than Min-K%++ does, so by
the criterion in Meeus et al. (SoK, SaTML 2025) the gap is indistinguishable from drift.
Contamination protection rests on the post-cutoff windows postdating the checkpoint's release,
not on this battery.

## 2. Positive control

Each organization's own adapter must beat the base model on that organization's data, on s:
the lower bound of its crossed 95% interval, over the cell's runs and resampling the cell's
clusters, strictly above zero (Stage 1 report, "Outcome-Neutral Tests";
`partitions.positive_control_crossed`, read by `partition_pilot.py` before the cell). If it
fails, the training setup is broken and the comparison between adapters means nothing: on the
test window the organization is withdrawn, and the read writes the failed check as its battery.
Each run's own check 2 is reported beside it and withdraws nothing. Every test read takes it over
its own runs (a development read, where its runs carry s), so Qt's H2 read, over H2's K runs,
can withdraw Qt on its own.

Passed on OpenStack, deduplicated, both arms under the model's chat template: exact match
0.074 base against 0.407 adapted, paired cluster bootstrap on the difference +0.333
[+0.133, +0.565]. Qt's own control returns +0.218 [+0.120, +0.337]. The base arm uses the chat
template deliberately: scored on the raw prompt the base model falls to zero, which would have
inflated this control.

## 3. Manipulation check

Training loss decreases and adapter weights differ from initialization, per run and per seed.

"Decreases" is the final epoch's mean step loss below the first epoch's, not the last step
against the first: the last step holds only the examples left over after full batches, so its
loss is noise. With one epoch, the halves are compared instead.

## 4. Leakage check

The residual near-duplicate rate between train and test, at a stated similarity, below a
threshold fixed in the report. The check applies dedup's own shingling and Jaccard comparison
across the boundary between two windows rather than within one, and the caller passes the
threshold rather than inheriting a default, so the threshold that ran is always the one
written down.

The registered check is 2% at Jaccard 0.7, read train into test and sibling half into evaluated
half. Measured on OpenStack corpus v3, train into dev, over the dev window's 515 examples
(`window-report-openstack-v3.json`):

| Jaccard | rate |
|---|---|
| 0.7 | 0.97% (5) |
| 0.6 | 1.36% (7) |
| 0.5 | 1.75% (9) |

At 0.8 the rate is zero by construction, since dedup removes pairs at that threshold across
windows as well as within them, so a threshold registered there would be a test that cannot
fail. The registered threshold is therefore set at a looser similarity and bounded above the
measured rate, so that it has something to detect.

## 5. Planted convention

Every null is otherwise ambiguous between "no organization-specific adaptation" and "an
instrument that cannot see one". On each admitted organization's development window, one run
with each half's own convention planted in its training refinements must read `pass` on s on both
halves. Only the planted run is read: the unplanted runs are H1's own data, so a condition on them
would depend on the outcome.

On OpenStack and Wikimedia the plant is δ's (registered 2026-11-16). Each half gets its own quote
style, half a single and half b double, on Python, PHP and JavaScript string literals. On C++, Java
and C# rows keyword spacing stands in: half a puts a space between a control keyword and its
parenthesis and half b puts none. The plant goes into every refinement it can change. On Python
rows it is the plant δ's exchange rate was read on, so on OpenStack's Python check 5 and δ use one
plant; in the other languages it is δ's convention carried, or stood in for. The rule was fixed before the runs: every one of an
organization's first ten admissible partitions must pass on s, each projected to pass with
probability at least 0.95. δ's plant passed 10 of 10 on both organizations, projected at least
0.9928 on OpenStack and 0.9998 on Wikimedia (`planted-check-openstack-code1.0.json`,
`planted-check-wikimedia-code1.0.json`).

On Qt it failed that rule: 9 of 10 passed, and the lowest projection was 0.3535
(`planted-check-qt-code1.0.json`). Qt's coding style already requires half a's spacing, `if (`, so
the plant rewrote at most 0.0053 of half a's examples. That is a difference of degree, not of
kind: Wikimedia's half a quote style is the one MediaWiki prefers, the plant rewrote 0.0161 to
0.0320 of it, and Wikimedia passed. The share does not say why one Qt run failed; it is why no
second code plant was tried on Qt. Qt's check 5 keeps the plant it was first read on: each half's
own end-of-line marker (`# reviewed` or `# approved`, a comment in Python and a bare token in C++)
in half its refinements, whose runs (2026-10-18) passed the same rule, 10 of 10
(`planted-check-qt-marker0.5.json`). The marker is the easy, deliberately artificial ceiling case
(`planted.append_marker`), so a pass with it says nothing about a convention like δ's. No result file sets
Qt's marker runs beside unplanted ones.
Qt's plant was chosen after δ's plant was read there. This is a disclosed deviation from the plan,
and no pass rule changed (research log, 2026-11-17). An organization whose ten runs were never read
under the rule has no registered plant, so its check 5 is refused
until they are (`cells.registered_plant`). The order is fixed in advance: an organization not yet read
takes δ's plant if its ten runs meet the rule, otherwise the end-of-line marker at 0.5 if its ten
runs do, otherwise it is withdrawn as an apparatus failure.

The two GitHub members, mostly Java and C#, where keyword spacing stands in, were read in that
order. On Apache δ's plant met the rule: 10 of 10, projected at least 0.9968
(`planted-check-apache-code1.0.json`), and it is Apache's check 5. On .NET it failed it: 6 of 10 passed, and
the lowest projection was 0.7686 (`planted-check-dotnet-code1.0.json`). The marker then met the rule there, 10 of 10
(`planted-check-dotnet-marker0.5.json`), and it is .NET's check 5.

The marker is a large, easy, artificial habit. On .NET its smallest estimate is +0.3110
(`planted-check-dotnet-marker0.5.json`), against at most +0.0245 on the same ten partitions without a plant
(`planted-paired-dotnet-code1.0.json`), so s detects it there. That does not show that s would detect a
subtle, real habit.

Check 5, as registered, asks that a run with a habit planted in both halves pass on s on each half, in
each of an organization's first ten admissible partitions. Apache passed on δ's plant, 10 of 10
(`planted-check-apache-code1.0.json`). .NET passed 6 of 10 on it (`planted-check-dotnet-code1.0.json`), so
it took the end-of-line marker and passed 10 of 10 (`planted-check-dotnet-marker0.5.json`).
Set beside the unplanted runs of the same partitions, δ's plant raised the contrast in 36 of 40 half-runs
(one half of one run), so s responds to a planted habit. This and every number below is in
`planted-paired-apache-code1.0.json` and `planted-paired-dotnet-code1.0.json`, where raised, gained and lost
mean a 95% interval clear of zero.
On half b, where the plant rewrote many examples (1,382 to 1,867 on Apache, 339 to 558 on .NET), the half's own
adapter gained against the base model in 10 of 10 runs on Apache and 10 of 10 on .NET: it learned the habit.
On half a, where the plant rewrote few or none (90 to 491 on Apache, 0 to 11 on .NET), the rise comes from
half b's adapter, which lost against the base model on half a in 8 of 10 runs on Apache and 10 of 10 on .NET.
Half a's own adapter gained there in 2 of 10 runs and lost in 3 on Apache, and gained in 0 of 10 on .NET.
That count of 2 is close: on partition 5 the lower end is -0.00002, and its sign changes with the bootstrap draw.
On the few held-out examples rewritten in Apache's half a, it gained in 8 of the 8 runs with enough to read.
A pass alone does not show that the plant caused it, because some halves read above zero without it, 8 of 20
half-runs on Apache and 5 of 20 on .NET. The comparison with the unplanted runs is post hoc and exploratory,
for one trained pair of adapters per partition, and no unplanted adapter scored planted text.

The final read takes a withdrawal from a record, not from a name. When both plants fail,
`planted_withdrawal.py` writes it from the two readings. When an organization's registered plant
fails at its test read, `partition_pilot.py` writes it. Both gates apply the rule to the recorded
runs again (`neutral.withdrawing_failures`). They refuse a record in which only one of the two
plants failed, one of another organization, and one whose planted run was the wrong file or cut
short, which fails the check without the apparatus having failed. A planted run made with another
model, rank or decoder than the runs it vouches for is a wrong file. Only `planted_withdrawal.py`
checks that the ten runs are the organization's first ten admissible partitions: the gates check
that both plants were read on the same ten. A record carries the rank its runs were read at,
whichever check failed: one from the rank-256 rerun withdraws the organization from the rerun
alone, which changes no verdict, and one that names no rank is refused.

On exact match, the marker planted on every refinement of one half returns +0.310 and +0.316
over the two sides, about fifteen times what the two real organizations differ by, so the contrast
can see a house style of that size. The marker's strength was measured before it was registered, on OpenStack's first ten admissible
partitions under a rule fixed before the runs: planted in a quarter of the refinements it would
have halted a working apparatus most of the time, and planted in half it passed every run
(research log, 2026-09-30 and 2026-10-01). At the registered decoder greedy exact match then missed
the half-rate convention in most runs, so the check is read on the registered metric, the
reference's log-probability (research log, 2026-10-09). The check reads the plant and its strength
from the run's corpus path rather than trusting it. It refuses a run planted with any plant or
strength other than its organization's (`cells.registered_plant`), planted in only one half, read
on any other window, or from another organization or training size. A read of the sealed window
without it is refused. The planted run's adapter arms must not be degenerate; its base arms are
left out, because the plant rewrites the references they are scored on.

## 6. Non-degeneracy

Exact match is neither 0 nor 1 across every condition on both held-out sets. A condition
pinned at either end carries no information, and a contrast between two such conditions is
arithmetic rather than measurement.

This check has fired for real. On the mismatched arms of one calibration run the adapters
score exactly zero, because an adapter trained on annotated refinements can never match an
unannotated reference, so non-degeneracy failed and the withdrawal rule went false. The ceiling
condition is degenerate by construction, and the apparatus is what said so.

## Beyond the registered six

One further check is not part of the withdrawal rule and is reported beside it.

**The interval's error rate is measured.** Simulated over each organization's registered K
partitions at its projected test size, on the registered metric, the crossed interval the gate
reads has a one-sided false-positive rate at the stricter Holm level of 0.00725 to 0.01125 for
OpenStack and 0.0035 to 0.01325 for Wikimedia against a nominal 0.0125, at every run-to-run spread
from each pilot's 90% lower bound to its 99% upper bound (for OpenStack the two lowest sit at the
simulation's floor). Only Wikimedia's at the 99% bound exceeds nominal, by less than one Monte
Carlo standard error.

## Reading the evidence yourself

Every figure above resolves to a committed file under `datasets/results/`, listed with its
writing script in the [artifact index](artifacts.md). The checks themselves are
`sphragis/experiment/neutral.py`, and a test holds the measurement package to running without
a GPU: a withdrawal condition that can only be exercised on a cluster is one that never fires.
