---
title: Protocol
description: A pre-registered test of whether an organization's house style is learnable from the code it reviews.
---

# Protocol

**Can a model learn an organization's house style from the code it reviews?**
{ .hero-subtitle }

A coding agent becomes useful to an organization once it knows how that organization writes
software: its internal APIs, its error-handling patterns, its naming rules, what its
reviewers reject. Software engineering calls this tacit knowledge, and being unwritten is
exactly why it is absent from public training data. Organizations would gain from pooling
whatever part of it generalizes, but pooling risks exposing proprietary practice.

That tension motivates a research direction, and the direction rests on a premise nobody has
tested: that there is something organization-specific to learn in the first place. Prior work
establishes learnable structure at the repository and the contributor level. Whether an
*organization*, a set of repositories under one review culture, is a learnable unit is open.

Sphragis is the apparatus that tests the premise, as a pre-registered go/no-go gate rather
than as a system contribution. Its Stage 1 plan is registered on the Open Science Framework
(OSF, 2026-12-03), and the study runs under that registration.

## The question

**RQ1.** At what boundary does learned house style transfer in code review: the project, the
organization that contains it, or neither? A LoRA adapter is trained on some of an
organization's projects. How much of what it learns applies to the organization's other
projects, and how much of that is lost again at the organization's boundary?

A *run* splits each organization's projects into two halves and trains one adapter per half.
For a refinement from half `a` of organization `O`, three adapters are scored on the same
example: `O_a`, trained on its own half; `O_b`, trained on the sibling half of the same
organization; and `P_x`, trained on a half of a foreign organization `P`. `O_b` and `P_x` have
not seen the evaluated projects, and they differ only in whether they come from the same house.
With `LP` the mean log-probability per token an adapter assigns the reviewed revision, pooled over
examples (greedy exact match is the registered secondary):

```text
d_proj(O) = LP(O_a) - LP(O_b)      H1 (half-split):                       d_proj(O) > 0
d_org(O)  = LP(O_b) - LP(P_x)      H2 (organization beyond its projects): d_org(O)  > 0
```

A held-out example whose prompt and target exceed the 32,768 tokens the model reads at once is left
out of every measure, and the number left out is reported for each organization and window (proposed
2026-12-25, in force once the third update of the registration is filed: [Registered
decisions](registered-decisions.md)).

Each hypothesis is tested on `LP` and on its non-identifier part, the same score over the
reference's tokens that are not names. Each contrast is the mean of its two halves' contrasts
within a run, then the mean over the organization's K runs, each on its own admissible split. H1 is
tested for every admitted organization. H2 is confirmatory for Qt against Chromium and Chromium
against Qt when both are admitted, the one pair that writes the same language, so the
organizational boundary is not also a language boundary. Every other organization's `d_org` is
reported as exploratory. The cells are defined by `design` in
[`sphragis/experiment/decomposition.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/decomposition.py).

Both outcomes are informative and neither is argued for. The report fixes what every
combination of H1 and H2 outcomes means before any test data exists. The question was first
registered at the organization level, as OpenStack against Qt; the
[research log](log/index.md) records why it was re-registered at this one.

## What the question is not

The question is whether a model learns conventions it can *apply*, not whether a classifier
can separate organizations by any available signal. The evidence is therefore code hunks and
the inline review comments anchored inside them, and commit metadata is excluded by design. A
classifier given commit messages would very likely separate these organizations more easily,
and it would be answering a different question: source attribution rather than
organization-specific adaptation. A null here is consequently a null about
learnable-and-applicable conventions, which is the premise the direction actually rests on,
rather than a claim that the organizations are indistinguishable.

Source attribution is the study's second question, RQ2, and it asks what a declared boundary
protects once a house style can be learned.

## The gate

The pass rule is fixed in advance, in code, in
[`sphragis/experiment/decomposition.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/decomposition.py).

**H1 passes only when every admitted organization's cell is supported, on both co-primary scores,
and H2 only when its cells are, on both scores in each pair direction.** RQ1 claims that
organizations have a learnable house style, which is a generality claim, and a rule passing on one
organization does not support it; the second score counts only the reference's non-identifier
tokens, so a gain in vocabulary alone cannot pass either hypothesis. H1 and H2 share one
family-wise level under Holm, read on 97.5% and 95% intervals; H2, at K = 40, reads each score's
critical value calibrated from that score's own simulated null. A cell is supported when its lower
bound is strictly above zero, bounded when its upper bound is below the SESOI δ (a one-sided
equivalence test, read once the cell's sensitivity simulation is registered), and inconclusive
otherwise; beside the verdict each cell reports which of the four outcomes of the two tests it
shows, including above zero but below δ. A cell read below its projected size that cannot detect δ,
or whose spread calibration is refused, is exploratory and leaves its hypothesis, so H2 reads on s
alone when its s′ cell is exploratory ([Registered decisions](registered-decisions.md)). The
interval is the crossed run-by-change bootstrap over K admissible partitions, and the estimand is
pooled. Each of those was chosen before the run that would have been decided by it, and each is
recorded with the evidence that chose it on [Registered decisions](registered-decisions.md).

Before the gate is read at all, the [outcome-neutral tests](outcome-neutral.md) have to pass.
They are checks on the apparatus rather than on the hypothesis. Check 5 plants a convention in
each half's training data and requires s to read above zero on both halves. On OpenStack, Wikimedia and Apache it is δ's
own plant at the dose δ's rate was read at, so on OpenStack's Python check 5 and δ
use one plant. On Qt and .NET, where δ's plant passed 9 and 6 of 10 runs, check 5 plants
each half's end-of-line marker, a large and easy artificial convention, so there it says nothing
about a subtle one ([Registered decisions](registered-decisions.md)). A pass alone does not show
that the plant caused it; the [outcome-neutral tests](outcome-neutral.md) give the later comparison with
unplanted runs. A failure withdraws the organization it fails on, reported as a deviation and an apparatus failure rather than as a
result, and the hypotheses are read over the remaining organizations.

## The corpus, and the seal

Public Gerrit instances mined for hunk-level refinement pairs anchored to inline reviewer
comments, deduplicated, pseudonymised at ingestion, and split into windows by change. H1's
confirmatory cells are Gerrit organizations (OpenStack and Wikimedia admitted; Qt and Chromium on
permission); GitHub organizations, collected through an adapter that shapes pull requests as
Gerrit changes, are a registered replication family read beside them ([registered
decisions](registered-decisions.md)). The table below holds the tracked corpus-v3 manifests of
OpenStack and Qt.

The scrub replaces Gerrit account objects and sweeps addresses out of review comment text. It
leaves the diff payload alone on purpose, because rewriting anything in the source that merely
looks like an address would alter the code the study measures. An address written *inside* a
config file or a DNS record therefore survives into the corpus, and the published artifacts are
redacted separately: `scripts/redact_identities.py` removes third-party addresses from
everything under `datasets/results/`, and a test scans every committed file for one.

Review text stays personal data after the scrub, since a verbatim comment can be found again on its
host, so no review text is published. Model text that can repeat it, a generation conditioned on
review comments or a summary distilled from them, is published only as an HMAC-SHA256 digest under
a key kept off the repository (`scripts/withhold_text.py`); the full texts are held on the
cluster for release under a data-use agreement. Every commit from 96695eb (2026-09-20) up to the
one this change merges onto carries them in history (research log, 2026-10-19). An author who asks
for their reviews to be removed is removed from the corpus and from every later release: write to ajb6289@rit.edu.

| window | OpenStack | Qt |
|---|---|---|
| pilot | 532 | 1,146 |
| train | 4,006 | 7,494 |
| dev | 515 | 805 |
| **test** | **sealed** | **sealed** |
| total collected | 5,053 | 9,445 |

Corpus v2, frozen 2026-09-23 after the Stage 1 data audit: comments written by bots and one-click
"Acknowledged" replies are removed. The audit and what it changed are in the research log.

Corpus v3, frozen 2026-09-28: examples whose target the reviewer wrote, through Gerrit's "Suggest
edit" or its "Fix applied." reply, are removed, since the target is then already in the prompt
and the share of such examples grows from the training window to the development window.

The test window is defined and hash-sealed now and fetched only once its seal opens, never
before the registered fetch horizon: three months after the window ends, so 2027-02-01. The
seal opens on the second OSF update, dated and filed on the registration on or before the first
fetch. It was filed on 2026-12-24; the first update's date opens nothing (research log, 2026-12-08,
2026-12-22 and 2026-12-24). The window's content hash in
the tracked manifests is the hash over no content. Wikimedia is frozen on corpus v3 as well, and its
manifest is not tracked; its window sizes are in `window-report-wikimedia-v3.json`:

```text
openstack  e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
qt         e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
```

`fetch` refuses the sealed window and every month after it, so the seal is enforced by the
apparatus rather than by discipline.

## Where it stands

The confirmatory contrast has not been run. What exists is a dev-window reading, and the dev
window is the most censored window in the corpus, so it is a pre-registration estimate rather
than an unbiased preview.

H1 on the development window over the pilot's 22 admissible partitions per organization, one
training seed each, resampling relation chains, the test read's unit, in nats per token
(203 OpenStack chains, 422 Wikimedia, 363 Qt), each read against its cell's registered bound:

| organization | Holm level | H1 estimate | interval | verdict |
|---|---|---|---|---|
| OpenStack | 97.5% | +0.0231 | [+0.0082, +0.0400] | supported |
| OpenStack | 95% | +0.0231 | [+0.0097, +0.0380] | supported |
| Wikimedia | 97.5% | +0.0058 | [-0.0006, +0.0124] | bounded |
| Wikimedia | 95% | +0.0058 | [+0.0001, +0.0116] | supported |
| Qt | 97.5% | +0.0101 | [+0.0031, +0.0181] | supported |
| Qt | 95% | +0.0101 | [+0.0041, +0.0169] | supported |

OpenStack's and Qt's contrasts are positive at both levels. Wikimedia's intervals lie inside the
band of plus or minus the smallest effect of interest (SESOI, 0.0161 nats per token) at both, and
at 97.5%, the level a bounded reading is made at, its upper bound is below it: bounded. The
development window holds a fraction
of the test window's projected changes, so these readings size the design rather than preview
its verdicts.

Two comparators are read on the development window over the first ten admissible partitions of
each organization, on exact match, as exploratory readings that bind no verdict. A few-shot retrieval arm
(`retrieval-reading-*.json`) reads inconclusive on own half against sibling half for
both organizations at both pool sizes. A rules-file arm, a distilled rules file and a written
guide placed in the system turn (`rules-reading-*.json`), carries no own-minus-sibling
contrast as large as exact match's SESOI (0.01) on either organization. The figures are in
the [artifact index](artifacts.md) and the [research log](log/index.md).

## What is on this site

- [Registered decisions](registered-decisions.md): every choice fixed before the seal opens,
  with the measurement that chose it.
- [Outcome-neutral tests](outcome-neutral.md): what has to hold for the study to be
  interpretable at all, and the pilot evidence that each one can fire.
- [Artifact index](artifacts.md): every committed measurement, and the script that wrote it.
- [Scripts](scripts.md): how the jobs fit together, and the order the H1 reading runs in.
- [Research log](log/index.md): the dated record, including the readings that were
  withdrawn and why.

Every figure on this site is asserted against the artifact that produced it. `make
docs-harvest` fails on a number that has drifted from its measurement, and the test suite
runs the same check.
