---
title: Registered decisions
description: Every choice fixed before the seal opens, with the measurement that chose it.
---

# Registered decisions

Each decision below is fixed before the seal opens and stated in the Stage 1 report, except what
opens the seal (Fetch horizon, changed 2026-12-08) and the steps added after registration, which
have a section of their own. Every one is recorded with the evidence that chose it, so a reader can
check the choice rather than take it. Changing one after the test window is fetched is a protocol
deviation and has to be declared as one.

They are grouped by where the decision came from. The first group holds choices argued from
the design and from prior work. The second holds choices a measurement made, under a rule
written down before that measurement existed. A last section lists the data read before the
report and each rule that changed after a reading, in more detail than the report gives.

## Fixed in advance

### Estimand: pooled (`paired_difference`)

Cluster size is non-informative here. The median correlation between a change's size and its
contrast is -0.026 for OpenStack and -0.006 for Qt, so the two estimands do not answer
materially different questions, which is the deciding test in Kahan et al. (IJE 2023). RQ1 is
a claim about refinements, so the participant-average is the matching unit. Pooled is also the
better-calibrated interval: under a true null its two-sided false-positive rate is 0.0575 at 45
changes and 0.0480 at 91, against the change-averaged interval's 0.0638 and 0.0555 (nominal
0.05), and change-averaged runs above pooled at every size measured.

Both are computed and reported: a cell's change-averaged estimate and interval, each change
counted once inside its resampled relation chain, on the cell's own draws (`change_averaged` in
`partitions.h1_over_partitions`), outside the gate. Fixed before any reading it could decide.

### Pass rule: every admitted organization's cell supported, Holm across H1 and H2

H1 (own half against sibling half) is read on every admitted organization, and passes only when
every one of its cells is supported, so a pass generalizes across the organizations rather than
resting on one. Requiring every cell makes it an intersection-union test, which holds its level
without adjustment across cells (Berger, Technometrics 1982). H2 (the organization beyond the
evaluated projects) is confirmatory on Qt's C++ examples, against a foreign adapter trained on as
many C++ examples as the sibling, filled to N from the pool's other files, from Chromium's pool: the first
of Chromium, Fuchsia and AOSP, in that fixed order, whose host is admitted for this use and whose
pool covers every matched draw (research log, 2026-10-14 and 2026-10-27).
The two hypotheses share one family-wise level under Holm's step-down: both are read on a
two-sided 97.5% interval, and if one passes, the other is read again on a 95% one. A bounded
reading is made only at the family's first level, and a second-level pass outranks it. An
organization lost after acceptance is reported as a deviation and the hypotheses are read over
the rest. An organization whose recorded battery fails an outcome-neutral check from 2 to 6 is
withdrawn this way (Stage 1 report, "Outcome-Neutral Tests"): the gate takes the battery, names
its failed checks, and refuses one that failed none of the organization's own
(`confirmatory_gate`'s `withdrawn`, `neutral.withdrawing_failures`). A foreign arm's failed check
withdraws H2 alone and leaves the organization in H1: the Stage 1 report says so of the foreign
pool over check 4, and a foreign adapter failing check 3 is read the same way, as the foreign
source's failure. Without Qt or Chromium's pool, or with H2
withdrawn because a foreign arm fails a check (`H2_WITHDRAWN`; research log, 2026-10-14), H2 is
exploratory and H1, the whole family, carries the whole family-wise level: it is read on the 95%
interval alone, bounded against δ.

A cell is **supported** when its lower bound is above zero, **bounded** when its upper bound is
below the SESOI δ (a one-sided equivalence test; research log, 2026-10-14), and **inconclusive**
otherwise, reported as "not detected above" its upper bound. A cell is read bounded only once its
sensitivity simulation, its power, is registered.
The margin moved to δ after the development pilots were read (research log, 2026-10-14).
A cell whose critical p is calibrated (H2's on either score, H2's K; a co-primary cell whose null
missed at its K, Number of runs; any cell calibrated at its test spread, The test window's per-run
spread)
reads supported only where its one-sided
p, the share of draws at or below zero, is also below that critical p, and bounded only where its
bounded-test p, the share of draws at or above δ, is below it too (Stage 1 report, "Verdicts";
`read_intervals`). On an uncalibrated cell the bounded-test p repeats its interval: at 10,000
draws it is below α exactly when the upper bound is below δ. A cell both supported and bounded
counts as supported, below δ, never as bounded. A hypothesis is bounded only when every cell is.

**Co-primary scores for H1 (registered 2026-10-30).** Each H1 organization is read on two
scores, the reference's per-token log-probability and its non-identifier part
(`logprob_per_token:other`: the tokens the lexer does not class as names, summed in the whole
score's nats per token, `sphragis.experiment.tokens`), each a cell, and H1 passes only when every
cell on both scores does: an intersection-union test, which holds its level with no adjustment
(Berger 1982), at the cost of power ("there is no multiplicity problem when the study is designed
to demonstrate efficacy on all of the separate endpoints", FDA, *Multiple Endpoints in Clinical
Trials*, 2022, §III.C.1). An adapter trained on the evaluated projects knows their names, so the
whole score can lead on vocabulary alone; the non-identifier score cannot. The non-identifier
score takes δ unchanged: its parts are in the whole score's units, and the planted quote-style
convention δ was carried at sits in string delimiters, which the lexer classes as other. The
whole score passing where the non-identifier score does not is read as "within-half on the whole
score alone". The GitHub family reads the whole score only.

**H2 on both scores (registered 2026-11-13).** H2's cell is read on the same two scores, each a
cell, and H2 passes only when both do, each at its Holm level: an intersection-union test, as H1's
is, so each H2 cell is sized at power 0.95^(1/2). A cell left exploratory, by a small window or a
refused spread calibration, leaves its hypothesis under the general rule (Reading the test
window; The test window's per-run spread), so H2 reads on s alone when its s′ cell is
exploratory. The non-identifier cell is the same cell scored
again, at H2's K = 40 and over the same runs and changes as the whole score's
(`decomposition.coprimary_read` of `registered_read(org, hypothesis="H2")`), with its own K source
and its own critical p calibrated from its own simulated null (H2's K, below). It was registered
after H2's s′ development contrast and its simulation were read, on the rule that s′ binds H2 only
if its cell detects below δ at two cells and its null holds or calibrates; both held (research log,
2026-11-13). Adding a cell to an intersection-union test can only make the hypothesis harder to
pass. `confirmatory_gate` takes the s′ read as `h2_coprimary` and refuses a design with an H2 cell
read without it (research log, 2026-11-14).

**Four outcomes per cell, beside the verdict (registered 2026-10-30).** A test against zero and
an equivalence test against δ together give four outcomes (Lakens, *SPPS* 2017, "four possible
outcomes"), reported for every cell at every level it is read at: *supported* (above zero, not
shown below δ), *supported, below SESOI* (above zero and below δ: an effect too small to matter),
*bounded* (below δ, not above zero) and *inconclusive*. The test against δ is one-sided, the
interval's upper bound below δ, since a cell below zero reads bounded too. They bind no verdict beyond the pass rule's,
so the test's level and power are those registered; a hypothesis whose passing cells all read
below δ is reported so (`below_sesoi`, the Table III legend's "below δ if every upper bound is";
for a calibrated cell, its calibrated bounded test).

**Mixed cells (registered 2026-10-30).** The every-cell rule stays the headline. When it fails, the
result is read cell by cell, with the partial conjunction "at least r of k" beside it (Readings
beside the pass rule), on each co-primary score. In the form computed (Bonferroni, its adjusted
p-values made non-decreasing in r so a larger r is claimed only with every smaller one), r = k
needs (k - r + 1) times the r-th smallest p below the level at every r, which is stricter than the
conjunction: it can report fewer than k when every cell passes, and its power falls as r rises. It
is read for how many organizations show the effect, never as a second chance to pass. Table III of
the Stage 1 report gives the case its own row: with some H1 cells supported and the rest bounded,
at the family's first level, and H2 anything but a pass (untested included), the reading is
"style transfers within a half in some cells, not all; read cell by cell, s against s′"
(`is_mixed`, `MIXED_READING`).

The admitted organizations are Gerrit hosts whose splits qualify: OpenStack, Wikimedia and Qt.
Chromium is not admitted (no split qualifies) and supplies H2's foreign pool. H1 is
intersection-union over its cells, sized as Power states; with three organizations a
between-organization variance is not estimable with useful precision, so heterogeneity is read
beside the rule, not in it (below). With the co-primary scores (below) H1 has two cells per
organization, so every H1 cell's simulation is read at six cells, and H2's two cells per pair
direction, s and s′, are each simulated at two cells from their own development runs before the
seal (and read at four, should Qt and Chromium both be admitted and the pair read both ways).

### GitHub organizations: a registered replication on a second platform (2026-10-04)

On GitHub, review before merging depends on each project's settings and is often optional, where
Gerrit's is enforced, so a GitHub cell inside H1 would let platform decide the hypothesis; and no
GitHub cell can be powered by Stage 1. The GitHub organizations are therefore a family of their
own, read after the confirmatory hypotheses. **Membership is fixed at Stage 1 (2026-11-20):** the candidates were Apache, LLVM, .NET and
Grafana, in that order, each a member only if its pilot, train and development windows are frozen
and its split meets the criteria at the registered N. Apache and .NET are members; no split of
LLVM's or Grafana's qualifies, so each is reported as not collected (research log, 2026-10-18).
None joins later. Each member is read on H1 only, with the Gerrit
cells' windows, rules and estimand, on the two-sided 97.5% interval; its K comes from its own
development pilot and its bound from its own simulation, of that one cell at 97.5%, both fixed
before its test window is fetched (.NET's planned size: "Added after registration"). The family's reported outcome is the partial conjunction r over its members at
one-sided 0.0125, with each cell's verdict; it binds no verdict on H1 or H2.

### Boundary: strictly above zero

Not a formality. On the unequalized pilot, Qt's pooled estimate is +0.045 with a lower bound
of exactly +0.000, so an inclusive boundary would have read that run as supporting the
hypothesis. It decided a second verdict on the dev window, where OpenStack's lower bound under
the registered numerics came out at exactly +0.0000.

### Power: 0.95 for each hypothesis test

Registered-report guidelines ask for "0.95 or higher for all proposed hypothesis tests"
(Nature Registered Reports author guidelines). H1 passes only when all of its cells do, and the
organizations are independent, so its power is the product of its cells' powers: with k
admitted organizations each cell is sized at 0.95^(1/k). With the co-primary scores H1 has 2k
cells, each sized at 0.95^(1/2k), 0.95^(1/6) for three organizations; the two scores of one
organization are positively correlated, so the product understates the power it targets. The figure is a sensitivity analysis
rather than a power calculation, because power computed from a pilot's own estimate is biased
upward (Albers and Lakens 2018).

### Test window: 2025-11 to 2026-10, twelve months

Twelve months buys more changes for a fraction of a point of additional differential
censoring. At the registered fetch month the twelve-month window carries 0.75 points, against
the 10.33 points the dev window carries, so the confirmatory contrast is read on far cleaner
data than any pre-registration estimate. The window closes before the submission deadline, and
it was set before any test data existed.

### Reading the test window: everything it is read under is fixed first (registered 2026-10-05)

A test-window read (`scripts/partition_pilot.py`) is read on the registered metric, the
reference's per-token log-probability (`cells.REGISTERED_METRIC`), and takes its K from the
organization's K coverage artifact (`--sizing`, written by `scripts/k_coverage.py` from its own
development pilot, in the read's cluster unit), its bounds from the organization's own simulation at that K
(`--sensitivity`), outcome-neutral check 5 (`--planted`), and 10,000 resamples at bootstrap seed
7, the values every development reading used; it refuses to run without any of them. Every run it
reads must carry an outcome-neutral battery that held, its own or, for a likelihood rescoring, the
battery of the generation run it scored (`neutral.recorded_battery`); a run whose battery failed
or is missing stops the read and withdraws the organization, and a planted run is never one of
the runs read. Its levels,
the cell count its bound is simulated for and the spread target it is read at come from the
registration, never the command line: a Gerrit organization's from the design of the admitted
organizations, frozen by one commit before any test window (the Holm levels of its confirmatory
hypotheses, a simulation of its H1 cells), a GitHub member's from the replication family (97.5%
alone, one cell), and for both the 90% upper bound of its own development pilot's per-run
spread (`sizing_bound_90`, "Stated power"). The simulation must have been calibrated on the
development pilot its K source was made from. The read, its K and its bounds resample
the registered cluster unit (a Gerrit organization's relation chains, a GitHub member's changes),
and by chain all three draw the same chains, which each records by a digest of what a read takes
from the chains file: its chain map and training cluster counts (`chains.chains_sha256`,
`cells.cluster_of`). That file holds no test-window change: a second file for
test changes was proposed on 2026-12-22 and decided with the second OSF update, filed on 2026-12-24
("Relation chains for test changes", below). A test window is read only after its
organization is frozen as admitted or as a member. So nothing the reading depends on can be
chosen, or redrawn, after its result is seen.

### Fetch horizon: no earlier than three months after the window ends

This makes the confirmatory contrast's low censoring a protocol guarantee rather than an
accident of when the seal opened. The window ends 2026-11-01, so the earliest fetch is
2027-02-01, when the last month the capture projection counts, 2027-01, is whole. `fetch`
refuses any earlier date on every route (`windows.fetch_horizon`, `split.seal_refusal`). Under
the OSF route the seal opens at this horizon once the second OSF update is filed. It was filed on
2026-12-24, the earliest date the seal takes: the first one's date opens nothing
(`split.SEAL_OPENERS`; research log, 2026-12-08, 2026-12-22 and 2026-12-24). The projection
artifacts' `fetch` field names the last month collected, 2027-01, not the day of the fetch.

The sealed window's size is projected from the training months' arrival rate (.NET's from its
development rate: "Added after registration"). Where the dev window
holds more changes than that rate predicts (Wikimedia), the projection is a lower bound, which only
enlarges the simulated bounds, provided arrivals do not fall below the training rate. So at fetch
the realised change count is compared with the projection, and a window below it is reported
beside the verdict with the simulation's power at the realised size, read with the cell's
calibrated critical p where its K has one, as the read applies it at any size. Beside power,
`power_at_size.py`
reports the smallest effect the cell detects at that size, by the simulation's own bisection at
its registered per-cell power. A cell that then cannot detect δ, its detectable effect above
δ at the family's first level, is exploratory: reported and left out of its hypothesis (Stage 1
report, "Sample size"; `decomposition.small_window`). A hypothesis left with no cell is not
tested, and the rest are read at the Holm levels of what remains.

### Contamination: provenance primary, membership scores descriptive

Changed 2026-10-20 from "Min-K%++ on the base checkpoint is primary, the time partition
corroborative only" (research log). The primary evidence is provenance: every corpus window
opens after the evaluated weights were written (2024-09-17, from the Hub's commit record), and
the backport lookup (registered 2026-10-20, read before the test window) finds targets whose
added lines stood in their project's branches at that upload, removed in a registered
sensitivity beside the estimate. Membership inference barely beats chance on LLMs
(Duan et al., COLM 2024, arXiv:2402.07841), and a blind classifier separates the windows better
than any membership score here (Das, Zhang and Tramèr, arXiv:2406.16201; research log,
2026-10-07). So Min-K%++, Min-K% and Gap-K% are reported as description, and Min-K%++ is read as
evidence of exposure only when its separation of the windows exceeds the bag of words', the 95%
interval of the difference above zero, folds grouped by change and the by-project reading beside
it (`blind.exposure_reading`); otherwise the battery reports that exposure cannot be told from
the windows' drift. Temporal decay is not dependable contamination evidence either (Zhang et al.,
ACL 2026), so neither reading is a verdict on its own. The battery's measured Min-K%++ gap
is -0.075.

### Guided completion: reported as a null instrument

It sits at its floor under both criteria the literature offers, at a gap of +0.008 at the
registered decoder. Swapping
criteria until one separates is what pre-registration exists to prevent.

### Contamination scored text: the hunk with three context lines either side

Bare hunks put only about a fifth of a deduplicated month over the 32-token minimum, too few
to read. With context the scored share rises past four fifths, and the same text is what the
model-less baseline was run on, so the two are directly comparable.

### Rank 256: the grid rerun beside the verdicts, changing none

Rank-32 LoRA learns less than full fine-tuning on code (Biderman et al., TMLR 2024), so a rank-32
null may reflect capacity. The grid is rerun at 256 (Stage 1 report, "Rank 256"): the partition
jobs take `LORA_RANK=256` and tag every result and adapter `-r256` on the registered run's
corpus; each read records its runs' rank and refuses runs at two ranks; a test read is held to
its rank (`cells.require_test_read`) and the rerun is read by the same gates at
`lora_rank=RERUN_RANK`. `decomposition.rank_reading` sets the two gates side by side: a cell
inconclusive at 32 and supported at 256 is capacity-limited; one bounded at 32 counts against a
learnable house style only if bounded at 256 too. The verdicts are the rank-32 gate's.

### Secondary estimate: H1 and H2 summed per organization, reported beside the verdicts

Within an organization both contrasts are bootstrapped on the same draws, so their sum, how much
an adapter from the evaluated half beats a foreign organization's, is reported with a 95%
interval. It answers a weaker question than either hypothesis and binds no verdict. For an
organization with a confirmatory H2 cell, the joint reading and the sum are taken on its C++
examples, where both contrasts share one example set, with H1 restricted there reported beside
them; H1's verdict stays on every example (research log, 2026-10-14). For Qt the sum is read on
C++ over H2's K runs, H2's 40, so both contrasts share one set of runs as well as of examples
(Stage 1 report, "Verdicts and Readings"): its H2 read carries it as `joint`
(`partitions.joint_over_partitions`), and the gate refuses an H2 test read without it.

### Readings beside the pass rule, each binding no verdict (registered 2026-10-02)

From the October 2026 practice sweep (research log, 2026-10-01), each reported for every cell and
hypothesis the gate reads, on the same draws, at the same levels:

- **Meaningful.** A supported cell is also *meaningful* when its lower bound clears its metric's
  SESOI (`decomposition.metric_sesoi`: 0.0161 nats per token on the registered metric, carried
  from 0.01 on exact match at the planted quote-style rate, research log 2026-10-16), the counterpart of `below_sesoi` (three-sided testing: Isager and Fitzgerald,
  AMPPS 2026). "Supported" says the effect is above zero; "meaningful" says it is above the
  smallest effect worth having.
- **At least r of k.** Beside the every-organization rule, the largest r for which "at least r of
  the k admitted organizations show the effect" is rejected, by the partial conjunction test in
  its Bonferroni form (Benjamini and Heller, Biometrics 2008): with each cell's one-sided
  bootstrap p-value (the share of draws at or below zero), reject for r when the r-th smallest
  times k - r + 1 is below the hypothesis's level. A cell whose critical p is calibrated from its
  simulated null (a co-primary score's K, Number of runs) enters with its p scaled by α over its
  critical p (its critical p capped at α), so at the r = k step, which reads α, it counts exactly
  where its own reading does; each r < k reads α / (k - r + 1), where the scaling is an
  approximation, since the critical p was calibrated at α alone; and r = k is claimed only when
  every smaller r is too. The organizations are disjoint corpora, so the cells are independent. A
  failed every-organization rule then still says how many show it. A cell whose spread calibration
  is refused at the level read has no critical p to scale by, so it is left out of this reading and
  the summary below; a cell exploratory by a small window stays in them.
- **Without AI-assisted targets.** The primary estimate recomputed without examples whose change's
  merged commit message carries an AI trailer naming a tool (`scripts/ai_trailers.py`'s rule, read
  at fetch time for the test window). Trailers are voluntary, so this bounds nothing; it shows
  whether the flagged share moves the estimate.
- **Without backports of older code.** Recomputed without examples whose (project, Change-Id) sits
  only on release, maintenance or deployment branches (`scripts/backport_share.py`'s rule), the
  traceable route by which code older than the checkpoint enters. In a project that merges its
  release branches up into development (Qt Creator's model) such a change is the original, so
  none is removed there; the projects are those the raw changes showed on 2026-10-19
  (`backports.MERGE_UP`: Qt Creator, its perfparser and telemetry plugin, Qbs, the installer
  framework and `qttranslations`, none of OpenStack's or Wikimedia's), fixed so a later merge
  cannot move a test read (registered 2026-10-19, before Qt's listing was committed and after a
  first reading of it). Apache and .NET are read by the rule in "Added after registration".
- **Without targets found before the checkpoint.** Recomputed without examples whose added lines
  are found at η ≥ 0.8 in their project's branches as they stood at the evaluated weights' upload
  (`scripts/backport_lookup.py`, `sphragis.corpus.lookup`; registered 2026-10-20, before any
  lookup was read). It reaches what the branch-name rule cannot: a revert, a re-proposal under a
  new Change-Id or a hand copy of older code. Read beside it, the suspicious class (0.2 to 0.8)
  and the examples with no eligible line or no reference are reported as counts.
- **Without layout-only revisions.** Recomputed without examples whose revision changes the
  reviewed hunk's layout alone, the edits a formatter would make (`sphragis/experiment/layout.py`):
  every character but whitespace is kept, and the language's own tokens, read in place between
  the hunk's unchanged lines (alone where neither version reads there), are the same. Python is
  read by `tokenize`, with strings and each block's indentation compared exactly; C, C++, Java,
  Go, JavaScript, TypeScript, PHP, JSON, SQL and QML by their Pygments tokens, strings and
  preprocessor lines exact and, where a line break can end a statement, line breaks kept; every
  other file, whose whitespace can be structure or content (CSS, Scala, shell, Makefile, YAML,
  reStructuredText, Markdown, a patch, text), never is, nor a hunk that may sit inside a string
  or markup. Where the rule cannot tell, the revision is kept. It shows whether the contrast rests
  on what a formatter would enforce (registered 2026-10-18).
- **Reviewer exposure.** For the organization contrast, the per-example sibling-minus-foreign
  difference regressed on its exposure (the share of the sibling half's training examples from
  changes its reviewers reviewed, `scripts/reviewer_overlap.py`), the slope with a change-clustered
  95% interval. A positive slope excluding zero says part of the organization effect travels
  with shared reviewers rather than the organization as a whole. Reviewers are read from
  attention sets, per change, not per comment.

- **Reads as names.** Per cell and level, an s cell supported where its s′ cell at the same level
  is not reads as carried by names: convention or vocabulary, which no score here separates
  (Stage 1 report, "Verdicts and Readings"; `confirmatory_gate`'s `names` for H1 and `h2_names`
  for H2). For H2 the s′ side is its confirmatory s′ cell, read at its own calibrated critical p.
- **Across organizations.** A random-effects summary of every organization's H1 estimate, Gerrit
  and GitHub, each weighted by its bootstrap standard error: REML for the between-organization
  variance, the modified Hartung-Knapp-Sidik-Jonkman interval (scale held at one or above; Röver,
  Knapp and Friede 2015) from three organizations (two give the estimate and variance only), a
  prediction interval from five, and each platform's subgroup summary beside it, descriptive, with
  no moderator test, since meta-regression needs about ten studies (Cochrane Handbook 6.5,
  chapter 10).

Each is implemented before the seal opens (ROADMAP Plan H); none changes the pass rule, the
estimand or the levels.

### Comparators and audits beside the confirmatory test (registered 2026-10-04)

Exploratory, each on the same examples as H1 and scored on exact match, H1's registered
secondary, none binding a verdict:

- **Retrieval**: the base model with the k most similar training-window refinements in its
  prompt, from the own half, the sibling half and the foreign organization, at k = 1 and k = 3.
- **A rules file**: the base model with a house-rules file in its prompt, own, sibling and
  foreign: the organization's own written conventions, and a file distilled under a fixed prompt
  from each half's training-window review comments. It asks whether a declared rules file, the
  form coding agents take conventions in today, recovers what the adapters learn.
- **Exact-match misses, read by people** (Stage 2): a blind audit of 100 non-matching
  predictions per arm, judging whether each is a correct rewrite, so the secondary measure's
  blindness to correct rewrites is measured rather than assumed.
- **Renamed identifiers**: the base model's exact match with identifiers renamed against the
  original, post-cutoff against pre-cutoff, read descriptively as exposure through reused code.
- **Label quality on the test window**: the valid share is measured again on the test window,
  since model raters' labels estimate only the valid share and the audited sample spans train and
  development examples alone (Stage 1 report, "Label quality").
- **A second foreign organization for H2** (registered 2026-10-30): Fuchsia, next after Chromium in
  the registered order, whose pool also covers every matched draw (research log, 2026-10-20),
  trains a second foreign arm on the same runs (`decomposition.EXPLORATORY_FOREIGN_SOURCE`).
  Sibling minus Fuchsia is read beside sibling minus Chromium, on the likelihood score: Chromium
  is a browser and Qt a toolkit, so a contrast that holds against both rests less on one domain.
  Its pool is cleared by the same stop rule, and its digest is fixed in code before the test
  window is fetched (`decomposition.EXPLORATORY_POOL_SHA256`, the stop rule's in
  `foreign-pool-coverage-fuchsia.json`). The steps that clear, train and read it take
  `--exploratory` (`clear_foreign_pool.py`, `rq1_pilot.py` through `foreign_arms.sbatch
  EXPLORATORY=1`, `partition_pilot.py`), each refusing any other source or pool; its read takes no K
  and no simulation, and is recorded exploratory.

### Leakage threshold: 2% at Jaccard 0.7 or above

The threshold has to clear the measured train-into-dev rate, which is 0.97% for OpenStack on corpus v3. At
Jaccard 0.8 that rate is 0.00% by construction, because dedup removes pairs at that threshold
across windows as well as within them, so registering there would be a test that cannot fail.
The same threshold applies to each sibling half's training window and to the foreign pool against
the evaluated half's test window, since shared boilerplate would credit the sibling with
something other than style (Stage 1 report, check 4).

## Decided by the measurements their rules named in advance

### Outcome: the reference's per-token log-probability, exact match secondary (registered 2026-10-09)

Decided by outcome-neutral check 5, under rules fixed before any likelihood result was read. A
convention planted in half of each half's training refinements was found on every planted run
by the reference's mean log-probability per token, a strictly proper score, and on few by greedy
exact match, which credits only an adapter's most likely output. Its SESOI is exact match's,
carried at the exchange rate the registered rule picks, the planted quote-style rate since
2026-10-16 (`likelihood-sesoi.json`); every
reading against a SESOI uses the metric's own (`decomposition.metric_sesoi`). The interval,
K and power figures in the sections below are measured on the registered metric; the exact-match
figures they replace are in the research log.

### Outcome-neutral check 5: δ's plant on OpenStack, Wikimedia and Apache, the end-of-line marker on Qt and .NET (registered 2026-11-16 and 2026-11-17, the GitHub members read 2026-12-25 and 2026-12-26)

Decided by each plant's own runs, under a rule fixed before any was read: item 4 of the
2026-11-16 plan for δ's plant, the same rule fixed on 2026-09-30 (registered 2026-10-01) for the marker. An organization's runs on its first ten admissible partitions must all pass on
s on both halves, each projected to pass with probability at least 0.95. The plant is δ's: each
half's own quote style on Python, PHP and JavaScript literals, with a space or none between a
control keyword and its parenthesis standing in on C++, Java and C#, in every refinement it can
change (f = 1.0, the dose δ's rate was read at). On Python rows it is the plant δ's exchange rate
was read on, so on OpenStack's Python check 5 and δ use one plant. It passed 10 of 10 on OpenStack and on Wikimedia, and is their check 5. On Qt it passed 9 of
10. Qt's coding style already requires half a's spacing, so the plant rewrote almost none of half
a's rows; Wikimedia's half a was lightly rewritten too and passed, so the share is a difference of
degree, and the reason no second code plant was tried on Qt rather than the cause of the failed
run. Qt's check 5 is each half's own end-of-line marker in half its refinements, whose runs passed
the same rule, 10 of 10: the easy, deliberately artificial ceiling case, so a pass
with it says nothing about a convention like δ's, and no result file sets those runs beside unplanted
ones. Qt's plant was chosen after δ's plant was read there.
This is a disclosed deviation from the plan and changes no pass rule (AJ's decision; research log,
2026-11-17). The code reads each organization's own (`cells.registered_plant`), and
`planted_check.py` writes `planted-check-<org>-<plant>.json`. An organization whose ten runs were
never read under the rule has no registered plant: its check 5, and
so its test read, is refused until its runs are read and the decision recorded. That decision is
fixed in advance: an organization not yet read, as the GitHub members then were (mostly Java or C#,
where keyword spacing stands in), takes δ's
plant if its ten runs meet the rule, otherwise the end-of-line marker at 0.5 if its ten runs meet
it, otherwise it is withdrawn as an apparatus failure.

The GitHub members were read in that order (research log, 2026-12-25 and 2026-12-26).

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

The marker is a large, easy, artificial habit. On .NET its smallest estimate is +0.3110
(`planted-check-dotnet-marker0.5.json`), against at most +0.0245 on the same ten partitions without a plant
(`planted-paired-dotnet-code1.0.json`), so s detects it there. That does not show that s would detect a
subtle, real habit.

### Interval the gate reads: the crossed run-by-cluster bootstrap

Decided by the coverage study and the fixed-K simulation. A Gerrit read's cluster is a relation
chain and a GitHub member's a change (research log, 2026-10-21). Under chains, at the 90% upper
bound of the pilot's per-run spread, each H1 cell's simulated one-sided false-positive rate is
within nominal, Qt's at the 95% level exactly at it: at the stricter level 0.0075 for OpenStack, 0.011 for Wikimedia and 0.01175 for
Qt, against 0.0125, and at the 95% level 0.019, 0.02475 and 0.025, against 0.025. At the pilot's
99% upper spread Wikimedia's and Qt's exceed nominal at both levels, Qt's stricter rate most, at
0.01875 (`partition-sensitivity-<org>-rp1.0-logprob_per_token-chains*.json`). The rates in the
rest of this section are the by-change simulations'. A run is one admissible partition at its
own training seed; runs and clusters are crossed rather than nested, so they are resampled
independently (Owen's pigeonhole bootstrap). The gate reads no half of fewer than 10 clusters
(`stats.MIN_CLUSTERS`; Stage 1 report, "Measured calibration of the interval"). On one partition at
three seeds and a seed effect of
0.02 the crossed interval covered at 0.073 two-sided where the median-seed rule reached 0.122. Over
the registered runs, simulated on the registered metric, its one-sided false-positive rate at the
stricter level is 0.00725 to 0.01125 for OpenStack and 0.0035 to 0.01325 for Wikimedia, against a
nominal 0.0125, and at the 95% level 0.01775 to 0.02175 and 0.00725 to 0.02475, against 0.025.
Only Wikimedia's stricter rate at the pilot's 99% upper spread exceeds nominal, by less than one
Monte Carlo standard error at 4,000 null trials. OpenStack's two lowest spread points sit
at the simulation's floor, the spread partitions and change noise give with no run shift
(0.0065), so its range starts there.

### Number of runs: OpenStack K = 10, Wikimedia K = 20; under relation chains, Qt K = 10 too

Decided by the partition study, the pilot and the simulated null. H1 is the mean over K admissible
partitions, replacing five seeds on one registered partition, whose reading moved with the
partition as much as with the seed. K is the larger of two numbers, each kept within 10 to 40.
The reproducibility K is 2v(z / xi)^2, Ritzwoller and Romano's sizing rule, with v at the 90%
upper bound of the development-window pilot's per-run variance and xi the SESOI: the likelihood
pilots' per-run standard deviations at that bound, 0.0068 for OpenStack and 0.0080 for Wikimedia,
put it below the floor on both. The coverage K is the smallest K on a fixed grid (10, 12, 15, 20,
25, 30, 35, 40) at which the simulated null, at that 90% bound and 4,000 null trials, reads false
positives no more often than nominal at both Holm levels (`partitions.coverage_runs`). The rule
reads the grid in order and stops at the first K that holds. Near nominal a rate's Monte Carlo standard
error exceeds its distance from nominal, so the grid is not monotone: Wikimedia's K = 15 reads
0.0135 and K = 35 reads 0.013 at the stricter level against 0.0125, both recorded in the artifact,
and neither changes the K the rule takes. OpenStack's null holds at the floor and Wikimedia's
first at 20, so **OpenStack K = 10** and **Wikimedia K = 20**
(`k-coverage-<org>-likelihood.json`, the K source of a read by change). A sequential rule, adding
runs until they agree, was simulated first and rejected: it ran above nominal where it stopped
early.

Relation chains are H1's cluster unit for a Gerrit test read (research log, 2026-10-21), so the
same rule was read again on each development pilot read under chains, with chains drawn as the
unit: OpenStack's K is 10, Wikimedia's K is 20 and Qt's K is 10
(`k-coverage-<org>-likelihood-chains.json`, the K source a Gerrit test read accepts, which refuses
a K made in the other unit; research log, 2026-10-22).

The co-primary score (Pass rule) is the same cell scored again, so it is read at the cell's K and
after the cell's check 5 (`decomposition.coprimary_read`). Its K source reads its own pilot's
simulated null at that K (`k_coverage.py --registered-runs`); should the null exceed nominal at
either level, its critical value is calibrated from it as H2's is (below), and the H1 gate reads the
cell with it. Every H1 cell's K is thus the one the coverage rule gave its whole score. This rule is
the implementation's of the co-primary decision, registered with it (2026-10-30). A test read on the
co-primary score refuses a K source that does not record the rule read at its own K
(`registered_runs`), so a K the grid found for that score cannot stand in
(`cells.require_test_read`).

### H2's K = 40, each cell's critical value calibrated from its own simulated null (registered 2026-10-30)

On H2's development runs no K in the grid holds the simulated null at both levels (research log,
2026-10-29), a case the coverage rule did not name. "Kept within 10 to 40" is read as a clamp at 40,
as the reproducibility K is clamped at 10: **H2's K is 40** (`decomposition.H2_RUNS`). This reading
was chosen after the grid was read and is declared as a deviation from the rule's letter. At K = 40
the null's one-sided rate is 0.01325 against 0.0125 at the stricter level, under half its Monte
Carlo standard error at 4,000 null studies, sqrt(p(1 - p) / n) (Morris, White and Crowther 2019,
Table 6), and 0.0245 against 0.025 at 95%; every K from 15 is inside Bradley's liberal band, 0.5α to
1.5α (Bradley 1978). That band describes a test as robust; the coverage rule asks for nominal, so
the band shows the excess is small and selects no K. The excess is not accepted: an H2 cell reads
supported when its interval does and its one-sided bootstrap p-value is below its own simulated
null's α-quantile at the sizing bound, so the calibration can only tighten the test (Loh 1987, a
nominal level calibrated by its estimated coverage; `partition_sensitivity.py --calibrate`). The
critical p reads at most α on the null studies it was set on by construction, so a second,
independent set of 4,000 null studies measures the calibrated rate, itself carrying Monte Carlo
error. The K source records that rate and refuses the simulation if it exceeds Bradley's liberal
bound, 1.5α, at either level (`partitions.BRADLEY_LIBERAL`), since the calibration would then not
carry over; the gate refuses bounds powered at another critical p than the one its K applies. Its K
source is that simulation read at K = 40 (`k_coverage.py --registered-runs`), which carries the
critical p; a test read of H2 on either score is refused at any other K, or with a K source that
does not record the rule read at K = 40 (`cells.require_test_read`, held by `partition_pilot.py` and
the gate alike). H2's s′ cell, registered later (Pass rule), takes the same rule on its own pilot
and simulation at K = 40: its K source
(`k-coverage-qt-foreignchromium-likelihood-split-other-chains.json`) carries critical p 0.0148 and
0.0241 at the two levels, its null holding at 97.5% and calibrated at 95%, beside the s cell's own
(research log, 2026-11-13 and 2026-11-14). H2's test reads over partitions (`partition_pilot.py
--hypothesis H2` on the test window, on each score, at `registered_read(org, hypothesis="H2")` and
its `coprimary_read`) and the gate that reads them beside H1 under Holm (`confirmatory_gate`) are
built. As one cell, its detectable effects in that calibrated simulation were +0.0109 and +0.0103
nats per token at the two levels (research log, 2026-11-02); at H2's two cells per pair direction, s
detects +0.0118 and s′ +0.0070 on the 97.5% interval, and +0.0110 and +0.0065 on the 95% one
(research log, 2026-11-13 and 2026-11-14), all below δ.

### The test window's per-run spread: simulated above the sizing bound

Registered by the Stage 1 report (papers#145, 2026-11-10). Every bound and K is read at the 90%
upper bound of its development pilot's per-run spread (Stated power), and the interval's measured
error rate is within nominal at that bound but not at every spread above it. So the Stage 1 report's
Execution step 1 fixes each confirmatory cell's critical-value rule, not only the development
critical values: a cell whose per-run spread on the test window, the standard deviation of its K
runs' estimates (`partitions.run_spread`), exceeds that bound is simulated at that spread, at its K
and realised size, with `COVERAGE_NULL_TRIALS` null studies (`partition_sensitivity.py
--test-read`). A null that holds nominal there changes nothing. One that misses is calibrated as
H2's is, and the cell reads at the smaller of that critical p and its K's own at each level, so
calibration only tightens. A calibration whose rate on the second null half exceeds Bradley's 1.5α
at a level the family reads, or whose critical p is zero there (no p falls below it), leaves the
cell exploratory (`partitions.spread_reading`, `null_reading`). The rule applies to every cell, H2's
and the GitHub family's too, since the family is read with the Gerrit cells' rules.

### Stated power: sensitivity, not power at an observed effect

H1's six cells (three organizations, s and s′) are each sized at power 0.95^(1/6) = 0.9915, so all
six pass together at 0.95 or more (the product understates it, Power above), and H2's cells, two per
pair direction (s and s′), each at 0.95^(1/k) over its k cells: 0.95^(1/2) against Chromium's pool.
Each cell is simulated at that power, its projected test size and its registered K, read under
relation chains at the 90% upper bound of its own development pilot's per-run spread: s at six cells
(`partition-sensitivity-<org>-rp1.0-cells6-logprob_per_token-chains-k<K>.json`), s′ at its s cell's
K (`...-logprob_per_token-other-chains-k<K>[-calibrated].json`), H2 on both scores at K = 40
calibrated. At the two Holm levels, H1 on s detects a half-split contrast of +0.0124 and +0.0115
nats per token on OpenStack, +0.0080 and +0.0074 on Wikimedia and +0.0085 and +0.0079 on Qt; on s′,
+0.0096 and +0.0090, +0.0078 and +0.0073 (calibrated) and +0.0054 and +0.0050; H2's are under H2's
K, above (research log, 2026-11-02, printed by `scripts/log_tables.py sizing`). Each is below the
SESOI, the margin a bounded reading is judged against (Pass rule), and under a true null every
simulated interval lies inside the SESOI band at both levels. Wikimedia's s′ null exceeded nominal
at K = 20, so its cell, like H2's, takes a critical p calibrated to its simulated null (H2's K,
above); OpenStack's and Qt's s′ nulls hold nominal. Wikimedia's test size is a lower bound if
test-window arrivals hold at the training rate (checked at fetch), and its bounds are then
conservative. Power from a pilot's own estimate is biased upward, so no power at an observed effect
is stated.

### Inference numerics: fp32, weights upcast exactly from bf16

Decided by a determinism check across jobs and nodes, repeated at the registered decoder. fp32
reproduces on every prediction across two jobs on different nodes, where bf16 differs between
the jobs and within one process (research log, 2026-09-18 and 2026-10-08), at no measurable cost
in wall time.

## Added after registration, before the test window is fetched

The study was registered on OSF on 2026-12-03. Testing its pipeline on development data then showed
five steps to add before any test data is requested or read: four the registered plan does not
settle, and a fifth it states in a way no Gerrit test read can meet. The study's author decided the
first four on 2026-12-22, on the evidence and with the weak points given here. The fifth, relation
chains for test changes, was proposed the same day, and the author decided it on 2026-12-24 with the
update that holds it. All five are in the second OSF update, filed and accepted on 2026-12-24, before
the test window is fetched (the first, of 2026-12-19, changed what opens the seal). A sixth step,
the held-out examples too long for the model, was proposed on 2026-12-25 and is not the author's
decision yet: the author decides it by filing the third update before the test window is fetched.
Since 2026-12-26 that update is planned as one combined filing, which also takes what the members'
pilots turn up. The paper reports each step as a deviation or an unregistered step. No
hypothesis, metric, interval, pass rule or δ changes. Clarifications of registered wording, such as
whose commit message counts for a GitHub AI trailer, are dated in the research log.

Numbers and sources: research log, 2026-12-22, "Four steps the registered plan does not settle" and,
for the fifth, "Relation chains for test changes"; for the sixth, 2026-12-25, "A held-out example
the model cannot read whole".

### .NET's planned test size: projected from its development rate (2026-12-22)

A planned test size is projected from the training months' rate, and refused when that rate
over-predicts the development window by more than 15%. .NET's does, by 17.8%, and the plan gives no
other way to size a member. **.NET's planned test size is 2,925 changes, projected by the same capture
model from its development window's own rate.** Its bound is simulated at 2,925. Its K is found by
the registered coverage rule at 2,925 and at 3,445, the size the refused training rate gives, and
the larger K is taken. Read on 2026-12-27, both sizes give 20, so **.NET K = 20**
(`k-coverage-dotnet-likelihood.json`). A member is read at 97.5% alone. There the null's rate at K = 20 is 0.0115 at
2,925 changes and 0.011 at 3,445, against 0.0125. K = 15 misses at 2,925 by one null study, 0.01275. These margins are
within one Monte Carlo standard error, so the rule decides K, not a clear gap between the two. This planned-size rule
applies only to a member whose projection is refused; the 15%
tolerance, Apache's projection and the Gerrit organizations' are unchanged.

*The members' readings since (2026-12-28).* At K = 20 and 2,925 changes .NET's simulation detects +0.0061 nats per
token at the 90% sizing bound, below δ (`partition-sensitivity-dotnet-rp1.0-logprob_per_token-k20.json`).
Apache's projection was not refused, so its K is read at one size, 13,794 changes, the projection rounded down.
The null holds there at the grid's first K, so **Apache K = 10** (`k-coverage-apache-likelihood.json`). The
simulation cannot spread Apache's runs as little as its sizing bound, 0.0018, so that point was read at the
simulation's floor, 0.0020 ("Weak points", below). This K holds only if the rule for held-out examples too long
for the model is filed as proposed.
Under the same condition, Apache's simulation at that K, read on 2026-12-30, detects +0.0015 nats per token at
the same point, below δ (`partition-sensitivity-apache-rp1.0-logprob_per_token-k10.json`). With no run shift, the
simulated spread shrinks as the window grows; if Apache's real one does not, its
test can detect only a larger effect, and its false positives can be more frequent than simulated.

*Weak points.* The rate rests on two months and 385 changes: counting error alone gives a 95% range
of about 2,600 to 3,200, and the capture model corrects the second month heavily. The rule was
chosen after the refusal was seen, and cannot be checked against the window it is fitted to. For K
the smaller size is the lenient one, which is why K is read at both. If arrivals fall further, the
registered small-window rule applies. If the window exceeds 3,445 changes, more false positives than
nominal are possible, and no registered rule reads that unless the spread rule applies; every member
and organization has this exposure past its projection.
An open case, found on 2026-12-28: the registered text does not say how K is read when a pilot's sizing bound is
below the smallest spread the simulation can reach, as Apache's is. `partition_sensitivity.py` reads the point at that
smallest spread and records it (`floor`). How the null behaves at a smaller spread is untested, so neither
direction is claimed. No rule is made here, since the result is known; the case is for the third OSF update.
*An option for that update, proposed on 2026-12-30 and not decided.* The case is read K by K. At a K where the simulated
runs with no run shift, on the pilot's own number of changes, already spread more than the sizing bound, the run shift is
set to zero and the point is read there. That K then holds only if its null holds at that point and at the pilot's 99% bound, a second condition for this
case alone; if its simulated spread is above the 99% bound too, it does not hold. The coverage K is the smallest that
holds, and the rest of the registered rule is unchanged. The detectable effect is read at the K taken, at that
point. The report gives both spreads and says that the null is untested below the simulated one. If no K of the grid
holds, the case is decided and reported on its own. It changes neither Apache's K nor its bound, and it was written with both known. Its
sources, what speaks against it and a stronger alternative are in the research log, 2026-12-30.

### Backports on GitHub: by release branch, except where a repository merges back (2026-12-22)

The registered reading without backports (Readings beside the pass rule) finds them by the Gerrit
hosts' branch names, which match none of .NET's release branches and only some of Apache's, and by
shared Change-Ids, which GitHub does not have. **For Apache and .NET a
backport is an example whose pull request was merged into a branch named for a release, when that
branch is not the repository's main line (its default branch, or the branch most of its frozen
examples were merged into) and the repository does not merge its release branches back into its
default branch.** Where a repository merges them back, a change on the release branch is the
original, the registered rule for Qt Creator. The list of repositories that merge back is read from
the titles of the default branches' commits of 2024-10 to 2025-10; one merge of a release branch
puts a repository on it. The list and each repository's default branch are read once and fixed
before the test window is fetched. A repository first seen in the test window is not on the list: it
counts as never merging back, and its default branch is read with its pull requests. An example
whose pull request GitHub no longer returns has no known branch: it stays in the reading, and the
reading says how many there are. Both name patterns and the list are in the research log.

*Weak points.* No published source was found for the merge-back condition; it comes from the
registered rule for Qt. Published work describes branch-to-branch rules as logic-based, and its own
dataset matched the word "backport" instead (Chakroborti et al. 2022). Merge-backs are read from
commit titles, so a project that words them otherwise has its originals left out, and a topic branch
named like a release can put its repository on the list. Some names that may be release lines are not
counted as such (`v6`, `v4` and `staging/1.6.0` hold 37 Apache examples).
The busiest branch can itself be named for a release, most easily where few examples are held: 75
examples are kept for that reason alone, 6 of them in .NET's development window, where 9 are left
out. The reading binds no verdict.

### Deduplicating test examples: against the frozen windows, no frozen example touched (2026-12-22)

The plan keeps the earliest copy of near-duplicate examples, and freezes the earlier windows before
the test window is fetched, but does not say how examples fetched later are deduplicated. **A test
example is left out when it nearly repeats a frozen example or an earlier test example, or when the
registered boilerplate rule removes it judged beside them. No frozen example is removed or
restored.** The threshold and the boilerplate rule are the registered ones.

*Weak points.* Published practice also runs the other way, keeping the test copy and removing the
training one (Lee et al. 2022). Training is frozen here and K rests on it, so the cost falls on the
test window: with the development window standing in, 2.7% to 8.7% of its examples, by organization.

### A Change-Id used again in the test window: the later copy joins neither window (2026-12-22)

The plan says no Change-Id straddles a window boundary, but not what happens when a test-window
change reuses one that a frozen window holds, as a cherry-pick can. **The test-window copy joins
neither window and is counted. The frozen change is unchanged.**

*Weak points.* No published source was found for this case, and the rule drops confirmatory
examples. Few are expected: across the training and development boundary it leaves out one of Qt's
865 examples and none elsewhere. A GitHub pull request's number is its own, so it cannot arise there.

### Relation chains for test changes: a second chain file (proposed 2026-12-22, decided 2026-12-24)

A Gerrit read, its K and its bounds must "draw the same chains", checked by a digest ("Reading the
test window", above). The chain file K and the bounds were made from holds no test-window change,
and rebuilding it after the fetch would change its digest. So no test read of OpenStack, Wikimedia
or Qt could pass the check as written. **Test changes get a second chain file, built by the
registered definition of a chain over every merged change held after the fetch. The first file is
unchanged, and a test read still refuses it unless K and the bounds were made from it. The read
resamples the second file, and its report records both digests. The second file is built once and
committed before any test result is read, and every test read of that organization, on either
hypothesis and either score, uses it.** So the chains still cannot be redrawn after a result is
seen. The chain definition, the resampling unit, K and the bounds do not change. Apache and .NET are
resampled by change and are not affected.

*Weak points.* K and the bounds rest on the chains of the earlier windows. If test chains are longer
or more uneven, the smallest detectable effect may be larger than stated (power falls as cluster
sizes vary more, Lauer et al. 2015), and K may be too small to hold false positives at the nominal
rate. A few test chains will also contain a change with examples in the training window, so those
test changes are not fully independent of the data the models were trained on: with the development
window standing in, 2 of OpenStack's 211 chains, 1 of Wikimedia's 441 and 9 of Qt's 368 do.

### Held-out examples too long for the model: left out of every measure, and counted (proposed 2026-12-25, decided by the update)

The plan scores every held-out example, and has no rule for one the model cannot read whole. The
registered model, as configured, reads 32,768 tokens at once. The plan's text does not state that
limit; the lengths it gives are the 2,048-token training context and the 256 new tokens of
decoding. One Apache example in the development window is too long: an SVG drawing
(`apache/ignite-3#6538`) of 17,710 tokens of prompt and 17,652 of target. The scoring step stops on
it, and would stop the same way in the sealed read.
**A held-out example whose prompt and target together, as the scoring step counts them, exceed
32,768 tokens is left out of every measure: the likelihood and exact match, in every arm, of every
organization, in the development and the test window. The number left out is reported for each
organization and window.** Runs of one cell must leave out the same examples, and a test read that
cannot state the number, for its own runs or for its check 5 run, is refused.

Apache's development window holds 3,699 examples. The plan excludes projects without
training-window examples, and 142 of the 3,699 are theirs, so each run scores the other 3,557. The
long example is one of those. OpenStack, Wikimedia, Qt and .NET have none in their development
windows, so none of their results changes.

*Weak points.* The rule was written after a scoring job failed on that example. No likelihood,
leakage or exact-match value of Apache was looked at for this choice. It was known that all 32
Apache runs had passed their leakage check, since a run that fails it halts before it trains. The
measures now describe the examples that fit the model, not every example: an adapter that did better
or worse on very long files would not show it. Apache's 32 stored runs were decoded before the rule,
and the checks each of them recorded (leakage, non-degeneracy) still count the example. How many test
examples will be left out is not known before the fetch. For Apache about five are expected, inferred
from 6 of the 35,704 in its earlier windows. Wikimedia, Qt and .NET may lose some too: their
training windows hold 2 of 4,184, 1 of 7,493 and 1 of 6,266 that are too long. OpenStack's three
windows hold none. The model's card describes a longer context (YaRN), which was left aside: it is
another model setup, and every organization would have to be scored again. No official guidance was
found on an exclusion met in a pilot. The general advice is to update the registration or be open
about the change (Center for Open Science, 2017, "Preregistration: A Plan, Not a Prison").

## Data read before this report

The Stage 1 report states in brief what was read before it was written and which rules changed
after a reading. This is the full list, each item with the research-log entry that records it.
An entry is cited by its date and the first clause of its title. The test window is sealed and
unread.

**Held before the report:** the pilot, train and development windows of OpenStack, Wikimedia, Qt
and the GitHub organizations; LineageOS's windows, read to keep it out of the confirmatory cells;
Qt's and AOSP's corpora fetched over REST before their grants; Chromium's pool; and the pools sized to choose
Qt's foreign organization (V8, AOSP, Fuchsia).

| what was read, and what it set or changed | research log |
|---|---|
| N was set from training-window counts alone. | 2026-09-29, "H1 over repeated partitions" |
| Repeated splits replaced a single split after OpenStack's development contrast depended on which split was drawn. One single split's H1 reading on exact match had passed. | 2026-09-27, "OpenStack on corpus v2 at the half size"; 2026-09-28, "OpenStack on corpus v3" and "Planned before any run: how much of H1 is the partition"; 2026-09-29, "Partition-to-partition variation is comparable to the seed effect" and "H1 over repeated partitions" |
| K comes from development runs. Its coverage rule was added after a simulated null passed more often than nominal. | 2026-10-09, "The H1 simulation on likelihood" and "Wikimedia's K under the coverage rule: 20" |
| Exact match was the outcome. Its repeated-split development H1 readings, on OpenStack and Wikimedia, were both inconclusive; a single split's reading had passed (the row above). It then failed the planted-convention check under greedy decoding, and s replaced it. δ's definition and that check's criterion were fixed before any result on s was read. | 2026-09-28, "OpenStack on corpus v3"; 2026-09-29, "The repeated-partition design on the development window"; 2026-10-01, "Wikimedia's development-window pilot"; 2026-10-08, "Every stored partition run rescored at penalty 1.0"; 2026-10-09, "Check 5 fails at the registered decoder" and "Planned before any likelihood result is read" |
| The rate carrying δ to s was first the adapters' gain ratio. It was replaced once by the planted rate, under a rule fixed after development readings and before the planted runs. No development verdict changed. | 2026-10-15, "Planned before any planted quote-style result is read"; 2026-10-16, "The planted quote-style rate excludes the registered one" |
| The bounded margin became δ after development H1 readings on s. One development verdict moved from inconclusive to bounded. | 2026-10-14, "The bounded reading becomes a one-sided equivalence test at the SESOI" |
| Relation chains replaced changes as the cluster unit after those readings and before any chain was read. No verdict moved, and Qt's K fell. | 2026-10-21, "Relation chains registered as H1's cluster unit" and "Relation chains read on the development window"; 2026-10-22, "Relation chains simulated" |
| Chromium is the first of Chromium, Fuchsia and AOSP, in that fixed order, whose pool covers every matched draw. Chromium's pool rule widened from capped V8 to every code project after the V8 and AOSP pools were sized. Fuchsia's listings had run by then; its coverage had not been read. | 2026-10-16, "Chromium's V8 pool, read within its grant, cannot cover a matched draw"; 2026-10-19, "AOSP's pool, read over six months of listings, cannot cover every matched draw" and "Chromium re-read as a rate grant"; 2026-10-20, "Fuchsia's pool covers every matched draw with its first project"; 2026-10-27, "Chromium's pool covers every matched draw with its first project" |
| Exploratory comparators read sibling minus foreign across languages on OpenStack and Wikimedia before H2's language matching was fixed. | 2026-10-06, "The retrieval comparator read"; 2026-10-07, "The rules-file comparator read"; 2026-10-14, "Planned before any adapter d_org on s is read" |
| After development readings on s′ (by token class, before it was a co-primary), on H2's contrast (inconclusive) and on its simulation, s′ became co-primary for H1, H2's K the cap, and Fuchsia an exploratory arm. Fuchsia's development contrast, read after, is supported. | 2026-10-15, "s split by token class"; 2026-10-18, "s split by token class on Qt"; 2026-10-29, "H2's development pilot is inconclusive"; 2026-10-30, "Five design decisions before the seal"; 2026-11-01, "Fuchsia's exploratory arm read beside Chromium's" |
| After H2's s′ development contrast (inconclusive) and its simulation at K = 40, s′ bound H2 too, which can only tighten H2. | 2026-11-11, "The development pilots carry the readings registered beside the cells"; 2026-11-13, "H2 on s′ at K = 40 calibrated" |
| Check 5's plant became δ's after the Stage 1 review, under a rule fixed before its runs. It held on OpenStack and Wikimedia; Qt, where it did not, kept the end-of-line marker, which had passed the same rule, a choice made after that reading. No pass rule changed. | 2026-11-16, "Planned before any run: check 5 on δ's plant"; 2026-11-17, "Check 5 on δ's plant" and "Decided: Qt's check 5 keeps the end-of-line marker" |
| Qt and AOSP were first fetched over REST before their grants. Both REST fetches stopped with the collection stop, recorded on 2026-09-22 and carried out on 2026-09-23, when the hosts' robots.txt was read. Qt's pre-grant build ran faster than its crawl delay and was then blocked for about thirty-three hours, which the log reads as a firewall ban. AOSP's records were then fetched over its git host on 2026-09-23 and 2026-09-25, and Chromium's git host was used three times (two ref listings and one fetch of a single commit), all before their grants. Chromium's review host was queried before its grant as well: comments read on a sample of changes, a scoping pass, and a test that reached it in two local runs after the stop, which the log records as a breach of it; a guard test also opened one connection to a Google address and a review step tried one to the review host, sending no request. Nothing from those Chromium contacts is in the corpus. OpenStack's held corpus was collected faster than the crawl delay its robots.txt asks for, throughout. Host checks on 2026-09-29 sent about fifteen requests to TYPO3's disallowed `/changes/` and spaced OpenDev's size queries a second and a half apart, against the two seconds its robots.txt asks. | 2026-09-15, "Collection: our own volume got connections to opendev dropped"; 2026-09-16, "Qt's ban lifts"; 2026-09-21, "Chromium yields reviewer comments at Qt's rate"; 2026-09-22, "RQ1 re-registered around granularity" and "Chromium scoped"; 2026-09-23, "A rebased test reached chromium-review" and "The review UIs are closed to crawlers and the git hosts are not"; 2026-09-29, "Candidate organizations beyond Qt and Chromium"; 2026-10-14, "Google's git hosts need their maintainers' written permission"; 2026-10-18, "Qt's development pilot on its granted corpus" |
| A pilot on Qt's data led to the bot filter and to testing two boundaries. Source-attribution pilots on Qt's and AOSP's data set AOSP last in the order. None of these pilots is in a figure in the report. | 2026-09-18, "How long each client trains decides which altitude leaks" and "Composition, not coherence, was the confound worth testing"; 2026-09-22, "RQ1 re-registered around granularity"; 2026-09-23, "A data audit"; 2026-10-14, "Planned before any adapter d_org on s is read" |
| LineageOS was read and kept out of the confirmatory cells: its training window is too small for an H1 cell. | 2026-09-29, "Candidate organizations beyond Qt and Chromium"; 2026-09-30, "Wikimedia meets the split criteria and is admissible at N = 1,850" |

## Where these live in the code

| decision | enforced by |
|---|---|
| cells, pass rule, Holm, verdicts (`confirmatory_gate` on test reads), the replication family | [`sphragis/experiment/decomposition.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/decomposition.py) |
| K, the reading over partitions, the spread rule | [`sphragis/experiment/partitions.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/partitions.py) |
| power and the detectable effect at a test window's realised size (Fetch horizon) | [`scripts/power_at_size.py`](https://github.com/ajbarea/sphragis/blob/main/scripts/power_at_size.py) |
| the held-out examples too long for the model | [`sphragis/experiment/length.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/length.py) |
| what makes a cell readable, the test-window read's resamples and seed | [`sphragis/experiment/cells.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/cells.py) |
| readings beside the pass rule, across organizations | [`sphragis/experiment/across.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/across.py) |
| estimand, interval | [`sphragis/measure/stats.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/measure/stats.py) |
| outcome-neutral checks and the withdrawal rule | [`sphragis/experiment/neutral.py`](https://github.com/ajbarea/sphragis/blob/main/sphragis/experiment/neutral.py) |
| the seal, and refusing to fetch past it | [`sphragis/corpus/`](https://github.com/ajbarea/sphragis/tree/main/sphragis/corpus) |
| the evidence behind every row above | [Artifact index](artifacts.md) |

The dated record of how each of these was arrived at, including the readings that were
withdrawn, is the [research log](log/index.md).
