# Sphragis — research log

The dated record of what was built, measured, found and corrected, moved verbatim from
`IMPL.md` on 2026-09-15 when it outgrew a current-work note. Numbers here are the
evidence the Stage 1 report cites; withdrawn and superseded claims stay, marked, so the
corrections are auditable. `IMPL.md` holds what is in flight; `ROADMAP.md` the long view.

---

## Current focus

### Repo split from phalanx-fl (2026-09-13)

The corpus and measurement code was built inside `phalanx-fl` and moved here. It had grown to
80% of that repo's test suite while importing exactly one function from it, in a repo whose
stated purpose is a Flower testbed.

The decisive argument was not tidiness but a policy conflict: phalanx's roadmap carries a
recurring invariant to ride the latest Flower release, and a paper artifact needs the opposite.
Those are contradictory release policies sharing one lockfile, already visible in Dependabot
alerts pinned by `flwr` on a repo whose paper code never imported `flwr`.

`phalanx.corpus` became `sphragis.corpus`, plan B's three modules became `sphragis.measure`,
and `provenance_header` was copied rather than imported.

### Next: plan A2, stage bodies

Wire `fetch`, `build`, `dedup`, `split` and `freeze` to real artifacts under
`datasets/gerrit/<org>/`.

Everything else is unblocked: `gerrit.fetch_changes` takes a transport seam, so the stage
bodies can be built and tested against recorded fixtures before any live collection.

---

### Corpus yield, measured on live OpenStack data (2026-09-14)

The first real fetch. Numbers the Stage 1 report's sampling section needs, and which no
amount of reading the API docs would have produced.

| | |
|---|---|
| merged post-cutoff changes sampled | 35 |
| with a comment on a code file | 8 (23%) |
| comments examined | 15 |
| anchored **inside** a changed hunk | 4 (27%) |
| within 10 lines of a changed hunk | 10 cumulative (67%) |
| comment on the final patch set, no successor | see note |

**Correction (same session).** The first run counted 4 of 15 comments as "diff errors" and
I attributed them to comments on the final patch set. That attribution was never verified:
the diagnostic run died on a transient network failure, and a clean re-run of 9 comments
found 1 on a final patch set, 8 diffs fetched fine, and **zero** genuine diff errors. So the
final-patch-set condition is real and confirmed, the rate is not established, and some of
the original 4 were probably network flakes rather than data. `has_successor_revision` is
correct either way; the number attached to it was not.

**The anchoring rule is now a pre-registration decision with a measured cost.** The spec
says a comment must fall inside a changed hunk between patch set n and n+1. That is the
defensible rule, because the edit plausibly addresses the comment, and it keeps 27% of
comments. Widening to a 10-line neighbourhood keeps 67%, roughly 2.5x the data, at the
cost of a weaker link between the comment and the edit.

Recommendation: keep strict as primary and report the widened number as the sensitivity a
reviewer will ask for. Widen only if the pilot power analysis says the strict corpus is too
small, so the decision is driven by the minimum detectable effect rather than convenience.

Rough projection at the strict rule: OpenStack's 2,350 merged changes in October 2024 imply
on the order of a few hundred examples per month. Verify against a real month before the
report quotes anything.

### First real fetch: October 2024 OpenStack (2026-09-14)

| | |
|---|---|
| changes returned by the query | 2,350 in 24 pages, 13s |
| **dropped as created before the cutoff** | **672 (29%)** |
| kept | 1,678 |
| snapshot size | 503 KB gzipped NDJSON |
| owners reduced to a pseudonym only | 1,678 / 1,678 |

The 2,350 matches the figure the direction spec quotes for October 2024, so the query is
selecting what it intended. The 29% is the `after:` bug measured rather than argued:
without the client-side `created_on_or_after` filter, 672 changes created *before* the
base model's release date would have entered the corpus, and the contamination argument
would have been false while appearing to hold.

### Half the "review comments" are not reviews (2026-09-14)

Measured on live OpenStack data, 62 code-file comments:

| | |
|---|---|
| authored by the **change owner** | 32 (52%) |
| carrying `in_reply_to` | 34 (55%) |
| message is literally `"Done"` | 15 |

These are the author acknowledging a fix, not an instruction to make one. Feeding them to
the model pollutes the input and **leaks the answer**: "Done" says the edit was applied,
which is what the model is supposed to produce. `is_reviewer_comment` drops comments whose
author is the change owner.

**Two bugs found while fixing this, both of the silent kind.**

*One example per comment.* The spec pairs a hunk with the comments anchored inside it,
plural. Emitting one example per comment produced identical before/after rows that dedup
then discarded as exact duplicates, losing every comment but the first. The tell was a 64%
exact-duplicate rate; after grouping by hunk it is 16%.

*A filter that matched nothing.* The author filter dropped exactly 0 comments on real data
while 73 acknowledgements sailed through. The snapshot's owner had been scrubbed to a
12-hex string at fetch, while the comments endpoint returns a raw integer account id, so
the comparison was `str != int` and always true. The unit tests passed because they used
consistent ids on both sides. `is_reviewer_comment` now raises `TypeError` when the two
sides disagree in type, which converts a silent no-op into a loud failure; verified by
running it against the real pipeline and watching the guard fire.

**Fixed, and measured.** `corpus/fetchers.py` supplies a comment fetcher that scrubs with
the same salt as the change fetch, so both sides are pseudonyms. On 584 real changes:
**278 author comments dropped, against 0 before**, and acknowledgements surviving into the
model input fell from **73 to 5**. The residual 5 are comments carrying no author object,
which are kept deliberately rather than guessed at. The diff fetcher does *not* scrub: a
diff carries no account objects, and running the identity sweep over it would rewrite
anything in the source that merely looks like an email address, corrupting the code under
study.

### First honest example count (2026-09-14)

`build` run against the real October 2024 OpenStack snapshot, 476 of 1,678 changes
processed in 95 seconds before a time cap.

| | |
|---|---|
| **examples produced** | **208** |
| examples per change | 0.437 |
| **projected for the full month** | **~733** |

Drops, by reason:

| reason | count |
|---|---|
| comment on a metadata pseudo-file | 675 |
| comment anchored in no changed hunk | 191 |
| comment on the last patch set | 42 |
| comment with no line anchor | 5 |

**This revises the yield estimate upward, substantially.** The earlier projection chained
two small-sample rates (23% of changes carry a code comment, 27% of those anchor) to imply
roughly 6% of changes yielding an example. The real rate is 0.437 examples per change,
because changes that do carry comments frequently yield several. At ~733 examples per
month, a ten-month training window gives OpenStack alone something in the thousands, with
Qt on top.

**Commit-message comments are the largest single drop category**, 675 against 208 kept.
That makes the pre-registered exclusion of commit metadata a decision with real weight
rather than a formality, and it belongs in the report's sampling section by number.

**The strict anchoring rule looks viable.** 208 anchored against 191 unanchored is roughly
52% of code-file comments landing inside a changed hunk, against the 27% the 15-comment
sample suggested. The case for widening to a 10-line neighbourhood is correspondingly
weaker; decide it on the pilot's minimum detectable effect, not on this, but the strict
corpus is no longer obviously too small.

### Two API facts the code was wrong about, both found by fetching

- **The change payload carries no file content.** `o=ALL_FILES` returns only metadata
  (`lines_deleted`, `old_sha`, `size_delta`). Hunks now come from Gerrit's own diff
  endpoint, which also keeps hunk boundaries identical to what the reviewer saw.
- **`after:` filters on last update, not creation.** `after:2024-10-01 before:2024-10-03`
  returned a change created 2024-08-26. The post-cutoff contamination argument rests on
  creation date, so `created_on_or_after` enforces it client-side.

### Two design changes from current literature (`research(2026-09)`)

**Hunks now carry surrounding context.** arXiv:2607.25851 (*Rethinking Training Data for
Generating Code Review Comments*, read 2026-09-14) names three sources of misalignment
between a code change and its review comment: semantic ambiguity, lack of actionability,
and **context dependence**. The third is a real gap here, and it is the same root cause as
a failure already measured: a bare hunk gave the model no way to know its indentation
level, so a rewrite that was otherwise exactly right lost strict exact match. Context is
prompt material only; the target stays the hunk and scoring compares only the hunk.

**Corpus construction stays deterministic, deliberately.** The field has moved toward
LLM-based filtering for comment actionability, and that same paper reports up to a third of
comments being vague or non-actionable. It also concludes that *detecting misaligned
training pairs remains challenging even with LLM-based approaches*. An LLM filter would
reintroduce exactly the reproducibility problem that kept LLM-as-judge out of the metric,
so non-actionability is treated as a **measured characteristic of the corpus** to report,
not a filter to apply. The deterministic filters stay: author comments, metadata
pseudo-files, and hunk anchoring.

### Training budget pinned (`research(2026-09)`)

A Stage 1 pre-registration item rather than a tuning knob: if the budget differed between
arms, the comparison would measure the budget rather than the organization.

| | | why |
|---|---|---|
| learning rate | 2e-4 | the standard LoRA starting point; usable band 1e-4 to 2e-4 |
| epochs | **2** | accuracy *falls* as epochs rise, and models converge within tens of steps then memorise. With a corpus in the low thousands per organization, overtraining is the likelier failure |
| batch size | 16 | largest that comfortably fits 7B plus optimiser state on one GH200 |
| scheduler | cosine, 3% warmup | |
| max sequence | 2048 | |

Rank stays 32 against current tooling defaults of 16, because the rank-versus-performance
evidence supports it and adapter capacity is precisely what a null result would otherwise
be blamed on.

### Example yield, both organizations (2026-09-14)

| | OpenStack | Qt |
|---|---|---|
| changes kept after cutoff | 1,678 | 3,336 |
| examples per change | 0.437 | 0.331 |
| **projected examples, October 2024** | **~733** | **~1,103** |

Qt yields fewer examples per change but more in total, because it has twice the changes.
Over a ten-month training window that is roughly 7,000 for OpenStack against 11,000 for Qt.

**This is a sampling constraint, not just a statistic.** Matched training set size is a
controlled variable: without it the larger organization's adapter could win for reasons
unrelated to conventions. So the usable per-organization corpus is bounded by the smaller,
OpenStack, and Qt gets downsampled to match. The number to plan against is therefore
OpenStack's, not the total.

Drop profiles differ too. Qt shows no final-patch-set drops in this sample and a higher
rate of comments with no line anchor. Worth reporting per organization rather than pooled.

### Qt and OpenStack page very differently (2026-09-14)

| instance | `n=25` | `n=100` | `n=500` |
|---|---|---|---|
| OpenStack | - | **100** | - |
| Qt | 10 | **10** | 10 |

**Qt caps a page at 10 changes regardless of `n`.** Both months now fetched for real:

| organization | changes | pages | dropped as pre-cutoff |
|---|---|---|---|
| OpenStack, 2024-10 | 2,350 | 24 | 672 (29%) |
| Qt, 2024-10 | 3,863 | **387** | 527 (14%) |

Sixteen times the round trips for 1.6x the changes. **Both totals match the figures the
direction spec quotes**, so the queries select what they were meant to.

The pre-cutoff drop rates differ substantially between the two organizations, 29% against
14%. That is worth reporting rather than averaging away: it means the `after:` operator's
update-time semantics bite the two instances differently, presumably because their review
cadences differ.

The paging loop is already robust to this because it advances by `len(page)` rather than by
the requested size, so nothing breaks; it is a cost and pacing fact, not a bug. It does mean
the two organizations cannot be fetched on the same assumptions, and a Qt fetch wants to be
resumable rather than one long run.

### `urlopen` raises on 5xx, which bypassed the retry budget

`http_transport` originally let `urllib` raise. `urlopen` raises `HTTPError` on 4xx and
5xx, so a retryable 500 from Qt propagated as a fatal exception and the retry logic in
`gerrit._get` never saw it, despite 500 being in its retryable set. The transport now
returns `(status, headers, body)` for error responses too, which is what makes the budget
and `Retry-After` handling real rather than decorative.

### What the pilot may and may not be used for (`research(2026-09)`)

Checked before running a pilot power analysis, and it changes how the result may be
reported.

**Variance from a pilot is legitimate. An effect size from a pilot is not.** Pilot data
gives usable estimates of covariances and error variances, but effect-size estimates from
small samples are highly variable, and a significant result from an underpowered study
systematically overestimates the true effect. NIH explicitly cautions against basing power
on a small pilot's effect size.

`minimum_detectable_effect` is already the right shape for this: it takes the pilot as a
**variance model** and *computes* the detectable effect, rather than estimating an effect
from the pilot and powering to it. That distinction should be stated in the report, because
a reviewer who knows this literature will look for it.

Sample-size justification in descending order of defensibility: pooled estimate from a
systematic review, then a single prior study, then pilot data. So the stronger anchor for
the expected exact-match rate is **published code-refinement numbers**, not this corpus.
The pilot's job is the clustering structure and feasibility, not the headline rate.

**A smaller proxy model cannot stand in for the registered one here.** Exact match is
close to binomial, so its variance depends on the mean rate, and a 1.5B and a 7B will not
share a mean rate. Running the local 1.5B over real examples validates that the
measurement path works end to end; it is a pipeline check, not a variance estimate for the
7B, and must be labelled as such wherever it appears.

### Exact match on real hunks: a base-model floor, not a broken metric (2026-09-14)

First run of the whole measurement path over **real** examples rather than toy ones.
Qwen2.5-Coder-1.5B, 30 real OpenStack hunks, 12 changes, no adapter:

| metric | value |
|---|---|
| exact match | **0.000** |
| exact match, unextracted | 0.000 |
| normalized exact match | 0.033 |
| edit similarity | 0.555 |

On three hand-made toy examples the same model scored 0.67 exact match. On real hunks it
scores **zero**.

**Why this matters more than a weak proxy result.** The Stage 1 protocol makes exact match
the single binding metric and lists non-degeneracy as an outcome-neutral test: *exact match
is neither 0 nor 1 for every condition on both test sets*. That test is designed to halt the
study, and on this proxy it fails. If the registered 7B also floors at or near zero on real
hunks, the gate cannot detect an organization-specific difference no matter how large one
is, and RQ1 returns a null caused by a floor effect rather than by an absence of
fingerprints.

Edit similarity of 0.555 says the model is producing *related* output, not noise. The
problem is the strictness of the oracle against real multi-line, context-dependent hunks,
not the model failing to engage with the task.

**Correction, same session.** The paragraph above was written before checking what
fine-tuned models actually score, and it overstated the risk. `research(2026-09)`:
CodeReviewer reports **EM 30.32%** on code refinement, against T5 at 15.08% and CodeT5 at
24.41%, with ensembles reaching 36.32%. So exact match is demonstrably attainable on this
task in the 15-36% band **once a model is fine-tuned for it**.

That reframes the measurement above entirely. A *base* model, zero-shot, with no adapter,
scoring EM 0 is the expected result rather than an alarm. The study compares **adapted**
models, and adaptation is precisely what lifts EM off the floor. The design is not broken.

What survives is a narrower and still real check: the pilot has to confirm the adapted 7B
clears the floor on *this* corpus, since CodeReviewer's 30% is on its own differently
curated benchmark. If it does not, the pass rule needs rethinking before 2026-11-20. The
prior from the literature says it should.

**What this changes.** The pilot's first job is no longer sample-size estimation, it is
confirming the adapted 7B clears the exact-match floor on this corpus. That has to be settled
**before** 2026-11-20, because the pass rule is what gets pre-registered and it cannot be
loosened afterwards without deviating from the protocol. Options if the 7B also floors, all
of which are pre-registration decisions rather than post-hoc rescues: bind the rule to
normalized exact match instead; restrict to single-line hunks where exact match is
attainable; or keep exact match and pre-register a sample size large enough for a very
small rate to be estimable.

Caveats, stated because the number will be quoted: 1.5B is far weaker than the registered
7B, 30 examples is a small sample, and these are base-model scores with no adapter, where
the study compares adapted models. This is an early warning, not a result.

### Structurally ill-posed examples: 27% of the corpus (2026-09-14)

Independent of the metric question, and actionable now. Inspecting predictions against
references showed several examples no model could answer, so the whole corpus was profiled:

| | share |
|---|---|
| `after` is empty, a pure deletion | **21.5%** |
| `before` is empty, a pure insertion | 4.4% |
| `after` more than 5x `before`, the hunk over-captured | 4.0% |
| `after` under 0.2x `before` | 1.5% |
| plausibly well-posed | **73.1%** |

The length ratio runs to a maximum of **1148x**: one case anchors on a single line and
pairs it against a thirty-line Ansible block.

Pure deletions are the large category and the clearest problem: the target is the empty
string, which a generative model cannot produce naturally and which exact match then scores
as a miss for a structural reason. Other cases are under-determined rather than hard, for
instance a comment asking why a copyright year changed where the correct year (2020) never
appears in the prompt.

These are the misaligned pairs arXiv:2607.25851 describes. Filtering them raised edit
similarity from 0.555 to 0.663, so the model does produce closer output on well-posed
input, though exact match stayed at zero for the base-model reason above.

### 7B throughput measured on a GH200 (2026-09-14, job 143201)

| | |
|---|---|
| load | 27.0s |
| weights | 15.23 GB (peak 15.28 on a 102 GB card) |
| warmup, Triton JIT | 7.6s, once per process |
| **steady throughput** | **38-43 tok/s** at batch of one |

The first probe reported 1.0 tok/s and that was an artefact: it generated exactly once, so
the entire Triton JIT compilation landed inside the only timed call. Separating warmup from
steady state moved the number by a factor of forty. Quoting the first figure would have
over-sized every allocation by the same factor.

**Grid sizing**, at 64 output tokens per example, 14 evaluations, 6 training runs at
roughly three times inference cost for two epochs:

| test window | evaluations | trainings | total |
|---|---|---|---|
| 250 | 1.8h | 4.3h | **6.0h** |
| 500 | 3.4h | 8.5h | **11.9h** |
| 1,000 | 6.7h | 16.9h | **23.6h** |
| 2,000 | 13.2h | 33.7h | 47.0h |

The current `job_for_grid` default of 12 hours therefore covers a test window of roughly
500, which is in range for the measured yield of ~733 examples per organization-month. It
is not comfortable, and a longer window needs either a longer wall clock or batching.

**Batching is the obvious lever and is not yet used.** Peak memory was 15.28 GB on a 102 GB
card, so about six copies of the model would fit; batch-of-one is simply what the benchmark
measured. A batched evaluation loop should cut the evaluation half substantially. Worth
doing before the confirmatory run, not before the pilot.

### The 7B base also floors at exact match 0 (2026-09-14, job 143304)

The first pilot ran the base evaluation before dying on an API change, which is enough to
settle one question:

| model | EM | normEM | edit similarity |
|---|---|---|---|
| Qwen2.5-Coder-1.5B, base | 0.000 | 0.020 | 0.555 |
| **Qwen2.5-Coder-7B, base** | **0.000** | **0.000** | **0.157** |

So the exact-match floor is a property of the task against a base model, not an artefact of
using a small proxy. That was the open question from the earlier proxy measurement and it
is now answered for the registered model.

The 7B's edit similarity is **lower** than the 1.5B's, 0.157 against 0.555, which is the
opposite of what capability alone predicts. *Resolved 2026-09-15:* both models were scored on
the raw prompt, which is out of distribution for an instruction-tuned checkpoint. Under the
chat template the 7B's edit similarity is 0.754. See the withdrawn verbosity claim below.

LoRA attaches as expected: 80,740,352 trainable of 7,696,356,864, 1.05%.

**None of this bears on the study's design**, which compares *adapted* models. It does mean
the adapted number is the one that matters, and the pilot exists to produce it.

### transformers 5 removed `warmup_ratio`

`TrainingArguments` keeps only `warmup_steps`. The declared budget keeps the ratio, because
it is scale-invariant and pinning steps would mean a change in corpus size silently changed
the warmup fraction on a pre-registered parameter. `training.warmup_steps` derives the step
count at construction.

### The NaN was one pair of examples, not the framework (2026-09-14)

Seven diagnostic jobs, roughly two minutes each. Worth recording because the first
conclusion was wrong and the real one is unintuitive.

**The finding.** Two examples from the same change, both version bumps in
`.pre-commit-config.yaml` differing only in digits, produce a NaN gradient **only when
batched together**:

```
'    rev: v4.5.0' -> '    rev: v5.0.0'   comment: "fyi, there's a v5.0.0 of this out now"
'    rev: 6.1.0'  -> '    rev: 7.0.0'    comment: "and 7.0.0 of this"
```

| condition | grad_norm |
|---|---|
| the pair, five repeats | NaN every time, loss identical to four decimals |
| item 160 alone | 5.06 |
| item 161 alone | 4.03 |
| reversed order | NaN |
| either one paired with an unrelated item | fine |

Forward is finite (loss 1.374); the backward is what breaks. Highly correlated gradients
through a low-rank factorisation is a plausible mechanism, but the fix does not depend on
establishing it.

**The wrong turn, recorded because it was instructive.** After four diagnostics I concluded
`transformers.Trainer` was at fault and rewrote the training loop. The rewritten loop then
failed identically. The error: my diagnostic ran **10 optimiser steps** and the failure
occurs at **step 10**, so "stable for 10 steps" was read as stable. A test that stops short
of the failure cannot exonerate anything.

**What was eliminated on the way**, each by measurement: pathological sequence lengths
(median 80, max 678), items with no supervised tokens (zero of 201), the adapter being left
in bf16 (392 tensors, already fp32), padding at batch 2, bf16 autocast, gradient
accumulation, weight growth (norms moved 1.3% and 0.2% in two configs that both broke at
the same step), and the learning rate (4x apart, identical failure point).

That last pair is what made it obvious: two configurations with very different loss
trajectories breaking at **exactly** step 10 is a data-position signature, not an
optimisation one.

**The fix.** `micro_batch` drops to 1 with accumulation raised to 16, keeping the effective
batch at 16 while removing padding and pairing as variables entirely. Throughput is not the
constraint here; the pilot runs in eight minutes against a four-hour budget. The loop also
now skips and counts a non-finite step rather than aborting, because silently stepping on a
NaN gradient is what produced an adapter emitting garbage at edit similarity 0.001.

**Worth revisiting.** Dedup did not catch these two as near-duplicates. They are the same
edit shape on the same file, and shingle Jaccard over the before/after text falls below the
0.8 threshold because the digits differ. Whether the corpus should treat "same file, same
edit shape" as duplication is a sampling question for the Stage 1 report, not a bug.

### PILOT RESULT: the exact-match pass rule survives contact with the corpus (2026-09-14)

Job 143496. Qwen2.5-Coder-7B, 201 well-posed OpenStack examples, split **by change**:
91 changes to 72 train / 19 eval, 156 / 45 examples, zero leakage verified.

| | base | adapted |
|---|---|---|
| **exact match** | **0.000** | **0.200** |
| normalized exact match | 0.022 | 0.222 |
| edit similarity | 0.184 | 0.822 |
| median prediction length | 344 chars | 52 (reference 63) |

Training: loss 1.58 to 0.40 over 18 optimiser steps, no skipped steps.

**What this settles.** The open question since the first proxy measurement was whether
exact match can discriminate at all on this corpus, given a base model floors at zero. It
can. Adaptation lifts it from 0.000 to 0.200 on data the adapter has not seen, which is in
the same band as published fine-tuned figures for this task (CodeReviewer 30.32%, CodeT5
24.41%, T5 15.08%) and unsurprising on the low side given 156 training examples against
their corpus. **The pre-registered pass rule does not need rethinking before 2026-11-20.**

**Withdrawn: "adaptation fixes the verbosity".** This section originally credited the
adapter with cutting answers from 344 to 52 characters and called it evidence of learning
conventions of form. It was the prompt format. The pilot scored both arms on the raw
prompt, which is out of distribution for an instruction-tuned model; the adapter had been
trained on that raw format and the base model had not. Job 143892, base model only, same
45 examples:

| base model | exact match | normalized EM | edit similarity | median answer |
|---|---|---|---|---|
| raw prompt | 0.000 | 0.022 | 0.193 | 344 chars |
| chat template | 0.022 | 0.200 | 0.754 | 64 chars (reference 63) |

Two consequences. The base arm's edit similarity and normalized EM were deflated by the
format, so every ADAPTED - BASE figure above except exact match is confounded. And under
its own template the base model already solves 20% of edits up to whitespace while scoring
2% exact, so the adapter's exact-match gain is largely **whitespace and indentation
fidelity**. That cancels in the RQ1 contrast, where both arms are adapters, and inflates
the positive control, where one is not.

**A leaked result was nearly reported.** The first run with a naive example-level shuffle
gave adapted EM **0.512**. 63% of its eval examples shared a change with training data and
20% shared an exact before text. `sphragis.corpus.split` groups by change precisely to stop
this, and the experiment script bypassed the guard rather than reusing it. Grouping halves
the number, and 0.200 is the one to quote.

**Caveats, stated because this number will be quoted.** 45 eval examples over 19 changes.
*Superseded 2026-09-15:* the paired cluster bootstrap on this run is +0.200 [+0.086,
+0.419], but the run itself is not the one to quote: it skipped dedup, scored a
format-confounded base arm, and trained under a loop that never reached one example. The
rerun under corrected conditions replaces it. One month, one organization, one seed. And this is
*not* the RQ1 comparison, which contrasts an adapter trained on one organization against
one trained on another, evaluated on the first. This measures only that the metric has room
to move.

### PILOT RERUN: the number to quote (2026-09-15)

Job 143893, same registered model and budget, with every confound the review found removed:
deduplicated first (174 of 201 kept), prompt through `render_chat` for training and both
arms, every training example seen exactly twice, LoRA init seeded before attachment.
Change-grouped split: 88 changes to 70 train / 18 held out, 147 / 27 examples, **0 of 27**
held-out examples repeating a training pair.

| | base (chat template) | adapted |
|---|---|---|
| **exact match** | **0.074** | **0.407** |
| normalized exact match | 0.259 | 0.407 |
| edit similarity | 0.745 | 0.834 |
| median answer | 81 chars | 66 (reference 70) |

Training: 20 of 20 optimiser steps applied, 294 exposures (147 x 2), loss 0.85 to 0.30.

| contrast, 95% pairs cluster bootstrap over 18 changes | estimate | interval |
|---|---|---|
| exact match, pooled over examples | +0.333 | [+0.133, +0.565] |
| exact match, averaged over changes | +0.333 | [+0.139, +0.556] |
| normalized exact match, pooled | +0.148 | [+0.036, +0.292] |

Adapted hits: 11 of 27, spread over 9 of 18 changes. Base hits: 2.

**What it says.** Exact match moves, and by more than the first run reported, because the
first run's held-out set was padded with duplicate misses. Roughly half the exact-match gain
is whitespace fidelity: the base model is 0.185 below its own normalized score and the
adapter closes that gap entirely. The other half survives normalization, +0.148 with an
interval above zero, so the adapter is also getting more edits *right*, not only formatted.
For RQ1 the whitespace half cancels, since both arms are adapters.

**Caveats.** 27 held-out examples; the interval is wide and the false-positive rate of
this bootstrap at 18 changes is about 6% two-sided. One month, one organization, one seed.
Built before the acknowledgement filter, so 4 examples carrying only "Done"-type comments
are still in it. Still not the RQ1 contrast, which needs the Qt corpus.

**Decoding ceiling.** Both arms generated at most 96 new tokens. 4 of 172 deduplicated
references are longer (99, 114, 143 and 154 tokens), and 1 of the 27 held-out examples
was among them, so it was a miss for both arms by construction. It cannot favour either
arm and moves both exact-match rates by at most 1/27. The adapted model's longest answer
was 54 tokens, so nothing it did produce was cut. `MAX_NEW_TOKENS` is now 256 for every
generator.

### Contamination battery: what the time partition actually rests on (2026-09-15)

`research(2026-09)`. The design says the corpus "starts 2024-10-01 against a base model
published 2024-09-17" and calls the time partition the weakest of the three methods
because it rests on a publication date. It rests on less than that.

**What the Qwen2.5-Coder technical report states** (arXiv 2409.12186, section 3.1.1), the
only date in it: "We collected public repositories from GitHub created before February
2024". That bounds when a *repository was created*, not when its contents were captured,
so a repository created in 2015 and crawled later can carry code from any date. Pull
requests, commits, Jupyter notebooks, Kaggle data and the Common Crawl text-code data are
listed with no date at all. Decontamination (section 5) removed HumanEval, MBPP, GSM8K and
MATH by 10-gram overlap, which says nothing about Gerrit review data.

**No official knowledge cutoff exists.** A Qwen GitHub discussion (QwenLM/Qwen3 #1093)
carries community claims of June 2024 and March 2024, with neither confirmed by a
maintainer. Neither can be cited as a cutoff.

**Consequences for the design.**

- The time partition is an argument that the corpus postdates every date the developer
  has stated, not evidence that it postdates pretraining. That makes Min-K% and guided
  completion the measurements, and a flat post-versus-pre gap an ambiguous result: either
  no exposure, or an instrument that cannot see exposure. The report has to pre-commit to
  reading it that way.
- **Control month: 2024-01.** The last full month before the report's February 2024
  repository bound, and earlier than both unofficial cutoff claims, from the same projects.
- **Min-K% runs on the base checkpoint `Qwen/Qwen2.5-Coder-7B`, not the Instruct model.**
  Samuel, Zhou and Zou (COLING 2025, "Towards Data Contamination Detection for Modern
  Large Language Models") find detection methods mutually inconsistent on current models
  and degraded by instruction fine-tuning. The Instruct model is a fine-tune of the base
  (same 7,615,616,512 parameters), so the base is the checkpoint whose likelihoods reflect
  pretraining exposure. Guided completion stays on the registered Instruct model, since it
  asks what the evaluated model reproduces.

### Contamination battery, first run: it executes, and it is underpowered (2026-09-15)

Job 143898. OpenStack 2024-10 against the 2024-01 control, both deduplicated. Min-K%++ and
Min-K% on the base `Qwen/Qwen2.5-Coder-7B`; guided completion on the registered Instruct
model. `datasets/results/contamination-openstack-after.json`.

| | post-cutoff | pre-cutoff control | gap | 95% bootstrap, by change |
|---|---|---|---|---|
| Min-K%++, k = 20 | -1.680 | -1.900 | +0.221 | [-0.052, +0.524] |
| Min-K%, k = 20 | -7.655 | -7.810 | +0.155 | [-0.635, +0.930] |
| guided completion | 0 of 33 | 0 of 25 | 0 | at the floor |

Scored: 35 post-cutoff examples over 22 changes and 28 control examples over 18, the ones
reaching the 32-token minimum (median 51 tokens in both windows). No position had an
undefined Min-K%++ score.

**Reading, as pre-committed.** Neither membership interval excludes zero, and guided
completion reproduced no hunk in either window. This is a battery that runs end to end and
cannot yet separate the windows. It is not evidence of no exposure. The point estimates lean
the unexpected way (post-cutoff scored as slightly *more* familiar), which at this sample is
indistinguishable from content differences between the months.

**What it changes for the confirmatory design.**

- **Sample.** The 32-token minimum keeps about 20% of a deduplicated month (35 of 172, 28 of
  133), because hunks are short. The control has to be a multi-month window, sized like the
  post-cutoff window it is compared against, not a single month.
- **Scored text.** Scoring the hunk with its surrounding context instead of the bare `after`
  lines would bring most examples over the minimum. `Hunk` already carries
  `context_before` and `context_after`; `build` does not emit them yet. Adding them changes
  the example schema, so it is a Stage 1 decision.
- **Guided completion at the floor** in both windows means it has no discriminating power on
  this corpus as prompted. Either report it as a null instrument, or register a softer match
  (normalized edit similarity against the reference) before seeing the confirmatory data.

### Contamination battery on hunks with context: enough sample, still flat (2026-09-15)

Job 143956, same windows and checkpoints as 143898, scoring each hunk with its three context
lines either side. `datasets/results/contamination-openstack-with_context.json`.

| | examples, post / pre | changes | gap | 95% bootstrap, by change |
|---|---|---|---|---|
| Min-K%++, bare hunks (143898) | 35 / 28 | 22 / 18 | +0.221 | [-0.052, +0.524] |
| **Min-K%++, with context** | **161 / 116** | **85 / 57** | **-0.058** | **[-0.200, +0.084]** |
| Min-K%, with context | 161 / 116 | 85 / 57 | -0.216 | [-0.661, +0.225] |
| guided completion, edit similarity | 55 / 46 | | -0.007 | [-0.118, +0.085] |

Guided completion reproduced 0 of 55 post-cutoff hunks and 1 of 46 control hunks verbatim;
mean edit similarity 0.380 against 0.387.

**Reading.** Context lifted the scored sample from about 20% of each deduplicated month to
94% (161 of 172) and 87% (116 of 133), and halved the Min-K%++ interval. The small-sample
lean toward "post-cutoff looks more familiar" is gone. No method separates October 2024 from
January 2024. As pre-committed, that is ambiguous: no exposure to this Gerrit data, or
probes that cannot see it. It is not a clean bill.

**For Stage 1.** Score hunks with context; bare hunks leave too few examples to read. Guided
completion, verbatim or by edit similarity, shows no discrimination on this corpus and should
be reported as a null instrument or replaced, decided before confirmatory data exists.

### RQ1 PILOT: the grid runs end to end, and the design confounds organization with volume (2026-09-15)

Job 143899, `scripts/rq1_pilot.py`, 16m44s on one GH200. One month per organization
(2024-10), deduplicated, held out by change; one seed; both arms under the chat template.
`datasets/results/rq1-pilot.json`.

| exact match | held out: OpenStack (27 ex, 18 changes) | held out: Qt (133 ex, 48 changes) |
|---|---|---|
| base | 0.074 | 0.038 |
| adapter trained on OpenStack (145 examples) | **0.370** | 0.271 |
| adapter trained on Qt (422 examples) | 0.407 | **0.316** |

| matched minus mismatched | pooled over examples | averaged over changes |
|---|---|---|
| OpenStack | -0.037 [-0.152, +0.087] | -0.039 [-0.178, +0.072] |
| Qt | +0.045 [**+0.000**, +0.099] | +0.008 [-0.073, +0.082] |

Pilot-scale gate: **fail** (neither lower bound strictly above zero). Not the RQ1 answer: one
month, one seed, 18 held-out OpenStack changes. Normalized exact match tells the same story
(Qt +0.038 [-0.009, +0.097]).

**Three findings the design has to absorb before Stage 1.**

1. **Organization is confounded with training-set size.** The Qt adapter trained on 2.9x the
   examples and beat the matched adapter on OpenStack's own data. Performance grows roughly
   logarithmically with training data (arXiv 1712.04008), so the unmatched contrast partly
   measures volume. Fixed in the driver: `--equalize-train` subsamples every organization to
   the smallest one's size, seeded. Registering equal-size training is a Stage 1 decision.
2. **The estimand changes the Qt result.** Pooled +0.045, change-averaged +0.008. This is the
   divergence flagged earlier, now on real data: Qt's held-out set has changes with many hunks.
3. **The pass rule's boundary is reachable.** Qt's lower bound is exactly 0.0. Exact match is
   binary, the bootstrap distribution is discrete, and a bound landing on zero is not rare.
   The rule reads strictly greater than zero; the report must say so.

*Withdrawn: "the Qt adapter's loss of 0.069 is consistent with memorization".* That figure is
the loss of the final optimizer step, which holds only the examples left over after full
batches of 16: 422 leaves 6, and OpenStack's 145 leaves 1. The equalized rerun trained the same
145 OpenStack examples with the same seed and recorded 0.010 where this run recorded 0.578,
which is what a one-example sample looks like. The last step's loss says nothing about fit.
The driver now reports the mean over the final epoch. A one-example final step also takes a
full learning-rate update on a single example's gradient; that matches standard trainers
without drop-last and is noted rather than changed.

### RQ1 pilot, equalized: both contrasts change sign (2026-09-15)

Job 143957, 12m41s. Identical to 143899 except both adapters train on 145 examples (Qt
subsampled from 422, seeded). `datasets/results/rq1-pilot-equalized.json`.

| exact match, one seed | held out: OpenStack (27 ex, 18 changes) | held out: Qt (133 ex, 48 changes) |
|---|---|---|
| base | 0.074 | 0.038 |
| adapter trained on OpenStack (145) | **0.407** | 0.293 |
| adapter trained on Qt (145 of 422) | 0.370 | **0.256** |

| matched minus mismatched | unequal sizes (143899) | equalized, pooled | equalized, change-averaged |
|---|---|---|---|
| OpenStack | -0.037 [-0.152, +0.087] | +0.037 [-0.069, +0.182] | +0.072 [-0.022, +0.200] |
| Qt | +0.045 [+0.000, +0.099] | -0.038 [-0.089, +0.009] | -0.069 [-0.149, -0.004] |

Pilot-scale gate: fail, again. Normalized exact match agrees in direction.

**Reading.**

- **Training volume outweighs organization at this scale.** Cutting the Qt adapter from 422 to
  145 examples lowered its score on Qt's own held-out data from 0.316 to 0.256, a larger move
  than either contrast. Equal-size training (registered) is necessary, not a refinement.
- **Run-to-run variation is as large as the effect.** The OpenStack adapter trained on the same
  145 examples with the same seed in a different order moved from 0.370 to 0.407 on OpenStack,
  exactly one of 27 examples. Every contrast above sits inside that range, and both changed
  sign between runs.
- **No evidence of an organization-specific gain at pilot scale**, and none against it: one
  seed, one month, 18 OpenStack changes. The Qt change-averaged interval excluding zero on the
  wrong side is one draw at one seed, which is the case three registered seeds exist for.
- **What it means for Stage 1:** the power analysis must be built on these variances, at the
  test window's size, with seed-to-seed variation inside the simulation rather than assumed
  away. That analysis is running.

### Power: the test window could detect about 3 exact-match points (2026-09-15)

`scripts/power_rq1.py datasets/results/rq1-pilot-equalized.json --size openstack=880 --size qt=2400`,
on the equalized RQ1 pilot's per-change outcomes.

| smallest matched-minus-mismatched gain detected at 80% power | pilot size | 200 changes | test window (estimated) |
|---|---|---|---|
| OpenStack (18 pilot changes) | +0.321 | +0.081 | **+0.030** at 880 |
| Qt (48 pilot changes) | +0.126 | +0.047 | **+0.012** at 2,400 |

**Found and fixed on the way (`ff46b58`).** The simulation resampled the pilot as observed, so
the pilot's own difference acted as part of the null: OpenStack's observed +0.037 gave +0.0067
at 880 changes, a 29-fold drop from 18 where sampling noise predicts about 7-fold. It now
swaps arms per change at random before adding the effect. Tripped against the old code: a
pilot that always favours treatment had power 1.0 at zero added effect; the fix gives 0.0.

**Report-grade rerun: the estimate holds.** 400 trials (power's standard error about 2
points), 1,000 resamples, lift tolerance 0.005, simulation seeds 11, 12 and 13, about 57
minutes each. `datasets/results/power-rq1-report-grade.txt`.

| detectable gain at 80% power | median of 3 seeds | range |
|---|---|---|
| OpenStack, 18 changes | +0.287 | +0.276 to +0.314 |
| OpenStack, 200 changes | +0.067 | +0.064 to +0.071 |
| **OpenStack, 880 changes** | **+0.030** | **+0.028 to +0.031** |
| Qt, 48 changes | +0.115 | +0.109 to +0.116 |
| Qt, 200 changes | +0.046 | +0.045 to +0.047 |
| **Qt, 2,400 changes** | **+0.011** | **+0.011 to +0.012** |

Every lift now sits above the bisection's resolution, including Qt's at 2,400 (0.016 against
a 0.005 step), which the first run could not resolve.

**How far to trust these.**

- The first run's settings (100 trials, 100 resamples, tolerance 0.02, one seed) are
  superseded by the table above; its figures agreed within their stated imprecision.
- The window sizes are estimates: about 88 OpenStack and 240 Qt changes a month from 2024-10,
  over the ten-month test window.
- The gate needs both organizations, so **OpenStack binds: about 3 exact-match points.** Both
  single-seed pilot contrasts were about 4 points in magnitude and changed sign between runs,
  so an effect of that size sits near what the window can see. That bounds variance, not the
  effect.

### Outcome-neutral checks, run on the equalized pilot's real data (2026-09-15)

`sphragis/experiment/neutral.py`, applied locally to `rq1-pilot-equalized.json` with the
pilot's split recomputed (dedup, change-grouped holdout seed 0, equalized training seed 0).
The recomputed held-out sets are identical to the ones the pilot scored (27 and 133 ids).

| check | OpenStack | Qt |
|---|---|---|
| 2, positive control (own adapter against base, one-sided) | pass, +0.333 [+0.133, +0.565] | pass, +0.218 [+0.120, +0.337] |
| 5, non-degeneracy (no condition at 0 or 1) | pass | pass |
| 4, near-duplicates train against held-out, Jaccard >= 0.8 | 0 of 27 | 0 of 133 |
| same, Jaccard >= 0.7 / >= 0.5 | 1 of 27 / 1 of 27 | 0 / 0 |

Test 3, the manipulation check, cannot be computed from this run: it did not save per-step
losses or adapter norms. The next TIGRIS run of `rq1_pilot.py` records both.

**Reading test 4.** A zero rate is expected here and says little: both sides come from one
month, and dedup already removed pairs at Jaccard >= 0.8 within it. The number the Stage 1
threshold should rest on is the rate **across windows**, train against dev, which the
collection now running makes measurable. The test window stays sealed.

### The seal right-censors the collected windows: dev loses about a fifth (2026-09-15)

Snapshots select merged changes by **last update** (Gerrit `after:`/`before:`), windows assign
them by **creation**, and the seal refuses every month from 2025-11 on. So a change created in
a collected window whose last update falls on or after 2025-11-01 is in no snapshot. The loss
is concentrated in the changes reviewed longest, near the boundary.

Estimated from OpenStack's collected snapshots (25,191 merged changes, 2024-10 to 2025-10).
Creation-to-last-update lag, from changes created 2024-10 to 2024-12 (ten or more months of
follow-up, so lags under nine months are fully observed): median 3.8 days, p90 71.8, p99
272.3; P(lag > 7 d) 0.391, > 14 d 0.291, > 30 d 0.196, > 61 d 0.116, > 90 d 0.077, > 180 d
0.027. Expected share of each creation window's true cohort missing:

| window | collected changes created there | estimated share missing |
|---|---|---|
| dev, 2025-09 to 10 | 4,104 | **21.6%** |
| train, 2025-08 | 1,820 | 9.5% |
| train, 2025-06 to 07 | 3,452 | 5.4% |
| train, 2024-11 to 2025-05 | 13,452 | 1.4% |

Approximations: creation days are taken from the collected, already truncated changes, and
last update includes post-merge comments; both probably understate the loss.

**Qt, same method** (52,895 merged changes; early cohort 11,438): lag median 0.4 days, p90
15.5, p99 128.0; P(lag > 7 d) 0.172, > 30 d 0.058, > 90 d 0.018, > 180 d 0.006.

| share of each window's true cohort missing | OpenStack | Qt |
|---|---|---|
| dev, 2025-09 to 10 | 21.6% | 7.9% |
| train, 2025-08 | 9.5% | 2.2% |
| train, 2025-06 to 07 | 5.4% | 1.1% |
| train, 2024-11 to 2025-05 | 1.4% | 0.2% |

**The censoring is unequal across organizations.** Qt reviews close far faster, so the seal
removes almost three times as much of OpenStack's dev window. RQ1 compares organizations, so
under creation-based windows this is a confound rather than shared noise: the two dev windows
are drawn from differently truncated populations. It strengthens the case for assigning
windows by last-update month, where neither organization is censored.

**Why it matters.** The missing changes are the slow, long-reviewed ones, which plausibly
carry different review comments. The dev window, and the late train months, are biased toward
quick reviews.

**Options, a Stage 1 decision (not changed in code):**

1. Assign windows by last-update month rather than creation. Collection and assignment align
   and nothing is censored; changes stay disjoint, but review activity near a boundary overlaps.
2. A gap between dev and test that excludes changes created in the final months before the
   seal, the standard embargo for temporal splits; shortens a window and so power.
3. Keep creation windows, report the bias, and register a follow-up horizon for the test
   window: after acceptance, fetch through its end plus about six months (under 3% missing).

### Collection: our own volume got connections to opendev dropped (2026-09-15)

Building the train and dev windows stalled twice against review.opendev.org. DNS was healthy
throughout (16 timed lookups, none failed). Failed requests completed the lookup and never
completed the TCP handshake, including with the address pinned. After hours of unpaced
building, at about 20 requests a second, a quarter to a third of new connections were dropped.
After 20 minutes of sending nothing, 0 of 30 were. Qt's server showed no such pattern.

Three changes to the transport, in order of discovery: one persistent connection per host
with a 15-second timeout; a failed comments fetch dropping one change as `comment_error`
instead of aborting the build (the diff fetch already had that guard); and a minimum interval
between requests to one host, `--request-interval`, default 0.2 seconds. Changes lost to
`comment_error` are counted in each month's drop profile, so collection loss stays auditable.

**It is both servers, and 0.2 s is not enough.** Qt's server did the same thing after about
three hours of building: the process sat in `SYN-SENT` and an independent curl from the same
box also timed out, which is the opendev signature exactly. So this is not one operator's
policy but what a community Gerrit does to a client that sustains requests for hours, and the
0.2-second interval (5 requests a second) only postponed it.

The build was stopped rather than left to run. Its retries would have exhausted and dropped
changes as `comment_error`, which is counted and therefore auditable, but a final month
carrying hundreds of such drops would differ materially from the other twelve, and that month
feeds the dev window that censoring has already thinned. Twelve of thirteen months were
already written, so the cost was one month's fetching.

**Qt's block outlasts the traffic; opendev's did not.** After 25 minutes of sending nothing,
10 of 12 probes to Qt still failed, where opendev had recovered fully (0 of 30) after 20.
It is Qt-specific rather than local: in the same minute opendev, GitHub and Google answered
5 of 5 while Qt answered 1 of 5. That shape, a refusal that persists after the load stops,
reads as a firewall ban rather than load shedding, so waiting is the only remedy and the
interval that avoids it has to be well below the 5 requests a second that triggered it.

**What it costs, which is less than it looks.** Qt's twelve built months are 2024-10 through
2025-09, so the *pilot* window (2024-10) and the whole *train* window (2024-11 to 2025-08)
are complete. Only 2025-10 is missing, which is the second of the dev window's two months.
Training is therefore unaffected for both organizations; Qt's dev window is half size, which
widens its intervals and is stated wherever its numbers appear.

**Measuring how the sampling window fooled me.** Reading the build's bytes over 5 seconds
showed zero and looked like a stall; over 60 seconds it read 2.6 MB and was healthy. A paced,
bursty client needs a sampling window longer than its retry backoff (1+2+4+8+16 = 31 s) before
"no progress" means anything. Both readings were reported before the longer one corrected them.

### OpenStack corpus complete, and the leakage threshold has evidence (2026-09-15)

Thirteen months, 2024-10 to 2025-10, collected and built in 3h32m.
`datasets/results/window-report-openstack.json`.

**5,959 examples, 5,498 after dedup** (265 exact, 196 near-duplicate, 0 boilerplate). Drops
over ~25,000 merged changes: 37,918 metadata-only files, 16,547 author comments, 8,197 with
no anchored hunk, 2,378 with no successor revision, 1,995 ill-posed, 1,885 acknowledgements,
73 with no line anchor, 13 diff errors, 8 comment errors.

| window | examples | changes |
|---|---|---|
| pilot (2024-10) | 606 | 194 |
| train (2024-11 to 2025-08) | 4,327 | 1,737 |
| dev (2025-09 to 2025-10) | 565 | 235 |

**Cross-window near-duplicate rate**, the evidence outcome-neutral test 4's threshold should
rest on:

| | J>=0.8 | J>=0.7 | J>=0.6 | J>=0.5 |
|---|---|---|---|---|
| pilot into train | 0.0000 | 0.0025 (11) | 0.0055 (24) | 0.0072 (31) |
| train into dev | 0.0000 | **0.0106 (6)** | 0.0142 (8) | 0.0177 (10) |

**Reading.** The 0.8 column is zero by construction: dedup removes pairs at that threshold
across windows as well as within them, so registering the threshold there makes a test that
cannot fail. Train into dev at J>=0.7 is 1.06%, the closest available analogue of the
train-into-test rate the report must bound. A registered threshold at a looser similarity,
informed by that 1.06%, is a test with something to detect; at 0.8 it is a tautology.

**Two side notes.**

- The dev window is small: 565 examples over 235 changes, and censored (an estimated 21.6%
  of its true cohort is missing). Scaled to the test window's ten months, 235 changes per two
  months implies roughly 1,175, or about 1,500 uncensored. The power analysis assumed 880, so
  its estimate of about 3 detectable exact-match points is conservative rather than optimistic.
- Both guards added during the run fired in production: `comment_error` 8 times and
  `diff_error` 13, in 2025-08 and 2025-09. Before the comments guard existed, the first of
  those would have aborted the build at month 11 of 13.

### Both corpora windowed, and the collection etiquette that has to change (2026-09-15)

`datasets/results/window-report-{openstack,qt}.json`.

| | examples | after dedup | pilot | train | dev |
|---|---|---|---|---|---|
| OpenStack (13 months) | 5,959 | 5,498 | 606 / 194 ch | 4,327 / 1,737 ch | 565 / 235 ch |
| Qt (12 months) | 10,622 | 9,918 | 1,300 / 403 ch | 8,254 / 3,160 ch | 364 / 175 ch |

Both train windows are complete; Qt's dev holds 2025-09 only. Both dev windows clear the
bootstrap's ten-change floor. Equalized training is 4,327 examples per organization.

Cross-window near-duplicate rate, Qt: pilot into train 0.0000 / 0.0005 / 0.0011 / 0.0028 and
train into dev 0.0000 / 0.0055 / 0.0082 / 0.0302 at Jaccard 0.8 / 0.7 / 0.6 / 0.5. OpenStack's
train into dev is 0.0000 / 0.0106 / 0.0142 / 0.0177. A threshold registered at 0.7 must sit
above roughly 1.1%, the larger of the two, to be a bound both organizations can meet.

**Collection etiquette, which the transport got wrong twice.** One comments request per change
plus one diff request per surviving comment is roughly 5,000 to 6,000 requests per month of
Qt data, about 70,000 for thirteen months, issued at the 5 requests a second the 0.2-second
interval allows. Both servers tolerated that for about three hours and then stopped completing
handshakes. The first incident was read as transient and answered with pacing tuned to make
the symptom go away; the correct reading was that the rate itself was wrong for a
volunteer-run Gerrit. Future collection runs at about 1 request a second and stops rather than
retrying when handshakes begin to fail, since the frozen corpus is fetched once and reused.

### What the base model's own report says about its training data (2026-09-15)

The contamination battery compares a post-cutoff window against a pre-cutoff control, so the
cutoff is load-bearing and had never been sourced. Search returns "June 2024" for
Qwen2.5-Coder with some confidence. It does not survive the primary source: in
[QwenLM/Qwen3 discussion 1093](https://github.com/QwenLM/Qwen3/discussions/1093) a user
*asks* whether the cutoff is June 2024, a maintainer pings two team members, neither answers,
and a third participant offers June as a personal opinion. No Qwen maintainer states a date.
It is a community guess with a citation-shaped shadow, and the battery must not rest on it.

The technical report does make a sourceable statement. Qwen2.5-Coder
([arXiv:2409.12186](https://arxiv.org/abs/2409.12186), 3.1.1 Data Composition):

> Source Code We collected public repositories from GitHub created before February 2024,
> spanning 92 programming languages. ... In addition to raw code, we also collected data from
> Pull Requests, Commits, Jupyter Notebooks, and Kaggle datasets

Three things follow, and two of them cut against the study.

- **That is a repository-creation filter, not a content cutoff.** A repository created in 2011
  and crawled in mid-2024 carries 2024 content. OpenStack and Qt are both far older than the
  filter, so it bounds nothing about how recent their content may be. The report gives no
  content cutoff, and the honest registered statement is that it is unstated.
- **Pull requests and commits are named as sources.** The refinement targets are post-comment
  code, which is exactly what a commit contains, so the *targets* are plausibly exposed even
  though the review comments are not.
- **Gerrit is not GitHub.** OpenStack reviews live on review.opendev.org and Qt's on
  codereview.qt-project.org. The inline review comments that make up the prompt side of every
  example are not on GitHub in any form. Only the code side has a plausible route into
  pretraining.

**What this does not change.** The post-cutoff window starts 2024-10-01 and the checkpoint was
published 2024-09-17, so the post arm is clean by construction rather than by the report's
word: that data did not exist when the model shipped. Only the control depends on the cutoff,
and it depends on it in the safe direction, since a control that turns out *not* to be in
training weakens the contrast rather than manufacturing one.

**What it changes.** The control moves back to a six-month window ending 2024-01, which sits
comfortably inside any reading of the evidence, instead of the single month that ended one
month before the stated repository boundary.

### The temporal probe is weaker than the design assumed (2026-09-15)

Zhang et al., *Test of Time: Rethinking Temporal Signal of Benchmark Contamination*
([arXiv:2509.00072](https://arxiv.org/abs/2509.00072), ACL 2026), argue that post-cutoff
performance decay, the signal the time-partition probe reads, is not dependable evidence of
contamination. Their result is that the *construction* of the items distorts the temporal
pattern independently of the source material: model-transformed questions and cloze questions
drawn from the very same documents produce markedly different temporal signals.

Their specific confound is controllable here and is now controlled. Every example in both
windows comes from one deterministic pipeline with one anchoring rule, and the control window
was re-collected as a single uniform window with the cutoff at its own first day so that it is
constructed identically to the window it is compared against, rather than as six months each
built as their own window. Construction is held fixed; only the date varies.

Their general point survives that fix. A time partition cannot separate exposure from ordinary
distribution shift, because a codebase's conventions, reviewers and subject matter all move
over eighteen months. So the registered reading changes:

> **Superseded on 2026-10-20** ("Contamination: provenance primary, membership scores
> descriptive"): provenance is primary and Min-K%++ is read against the blind baseline.

- **Min-K%++ on the base checkpoint is the primary instrument.** It scores the text directly
  and does not infer membership from a performance difference across dates.
- **The time partition is corroborative only.** A gap in the expected direction supports the
  membership result; a gap on its own is not read as contamination, and its absence is not
  read as a clean bill. This was already the pre-committed reading of an ambiguous battery;
  it is now also the registered reason.
- **Guided completion was already at its floor** in both windows, verbatim and by edit
  similarity. Two of three probes are therefore doing little, which is worth stating in the
  report rather than presenting a battery of three.

### The censoring confound, after two bugs in the inputs (2026-09-15, corrected 2026-09-16)

`scripts/censoring.py`, `datasets/results/censoring.json`. Snapshots select changes by last
update; windows assign them by creation. A change created inside a window whose last update
falls after the final collected month is absent entirely, and what disappears is the slow
reviews. The loss cannot be counted, because a truncated change leaves no record; the lag
from creation to last update can be, for changes whose lag was short enough to be seen. That
is right truncation, and Lynden-Bell (1971) gives its nonparametric MLE.

**The estimator is right. The inputs were wrong twice, and the published figures with them.**
Review checked the estimator against simulated data from known distributions at n up to 4M,
including the case where the largest lag equals the largest horizon, and found a maximum
absolute error of 0.0008 scaling as 1/sqrt(N): Monte Carlo noise, no bias. Then it found both
things feeding it were broken.

- **A Gerrit Change-Id names a family, not a change.** It is shared across cherry-picks and
  relation chains, so restricting the sample by `change_id` admitted every sibling of an
  example-bearing change, including siblings carrying no example that settle faster. Qt's
  sample was inflated 69%, OpenStack's 18%. The key is now `(project, change_id, created)`.
- **The last collected month was a shared constant.** Qt's examples stop at 2025-09 because
  the ban blocked 2025-10, so every Qt horizon was one month too long, every risk set held a
  cohort-month that could not have produced an observation, and Qt's loss came out too small.
  It is now derived per organization from the months actually built.

| P(lag <= t months), example-bearing | t=0 | t=1 | t=2 | t=3 | t=6 |
|---|---|---|---|---|---|
| OpenStack | 0.465 | 0.752 | 0.839 | 0.895 | 0.959 |
| Qt | 0.592 | 0.840 | 0.914 | 0.946 | 0.978 |

| window | OpenStack missing | Qt missing | differential | previously reported |
|---|---|---|---|---|
| train | 5.0% | 4.2% | **0.83 pt** | 3.30 pt |
| dev | 39.1% | 70.4% | **31.26 pt** | 19.14 pt |
| test, fetched 2027-02 | 1.1% | 0.6% | **0.54 pt** | 0.74 pt |

Qt's dev figure is not all censoring: its window is 2025-09 and 2025-10, and 2025-10 was never
collected, so 70.4% is one absent month plus 41% of the other month's cohort. That is the
honest accounting for the corpus as it stands, and better than the earlier number, which
silently assumed a month that does not exist.

**The decision survives; the numbers that justified it did not.** The confound is still the
dev window abutting the collection boundary rather than creation assignment, and the test
window fetched at in-principle acceptance still carries 0.54 points of differential against
the dev window's 31.26, a factor of 58 rather than 26. Creation windows stand, no embargo gap,
no last-update assignment. The registered horizon remains: **the test window is fetched no
earlier than three months after its final month**, which holds the differential to 1.16 points.

**Three limitations, one of which is a live failure.**

- **OpenStack's fit is rejected; quasi-independence is not the reason.** Superseded by the
  entry below: the per-cohort rate comparison that first suggested a latency trend is biased
  by the truncation it is meant to detect, and the conditional Kendall tau rejects
  quasi-independence for neither organization. Calibrated against its own simulated null, the
  goodness-of-fit statistic still rejects OpenStack at p = 0.017 and clears Qt at p = 0.580,
  so OpenStack's fit is off for a reason that remains unidentified. A refit on recent cohorts
  bounds the effect at about seven points on its dev figure, in the direction that makes the
  window less censored, and leaves the test window's figure smaller still.
- **That check is not fully independent.** Where the largest lag equals the largest horizon,
  the estimator's top step is algebraically the reference cohort's own empirical CDF, so the
  two must agree at the top regardless. It is a sanity check on the middle of the curve.
- **The tail beyond the longest observable lag is unidentified.** F(max) = 1 is imposed, so
  every figure is a lower bound. At an assumed 2% tail the dev figures move to 40.4 and 71.0
  and the test window at acceptance to 3.1 and 2.5. The sensitivity used to be computed
  against a hardcoded ceiling of 1.0 above the support, which put back exactly the tail mass
  it had removed and understated itself by a quarter to a half; it now carries the fitted
  CDF's own supremum forward.

### The sealed window is about twice the size the power analysis assumed (2026-09-15, corrected 2026-09-16)

The power analysis took 880 OpenStack changes and 2,400 Qt for the test window, scaled from
the dev window, which the capture model says is the worst available base. The train window,
missing 5.0% and 4.2%, is the right one, which frees the dev window to be a held-out check on
the model rather than an input to it.

| | train changes | implied true rate | dev predicted | dev actual | miss |
|---|---|---|---|---|---|
| OpenStack | 1,737 over 10 months, captured 0.950 | 182.9/month | 223 | 235 | -5.3% |
| Qt | 3,160 over 10 months, captured 0.958 | 329.9/month | 195 | 175 | +11.6% |

**Both organizations now pass, and Qt's passing is what tells the story.** The first version
of this analysis predicted Qt's dev window at 527 against an actual 175 and printed the 201%
miss as informational text, then used the same model on the next line to project the sealed
window. The miss was not Qt being strange: it was the two input bugs in the capture model, a
change key that admitted cherry-pick siblings and a horizon one month too long. With those
fixed the same check lands at +11.6% with nothing else changed. A check that can only be read
is not a check, so it now refuses to project the sealed window when the miss exceeds 15%.

| test window projection | changes | power analysis assumed | ratio |
|---|---|---|---|
| OpenStack | ~1,809 | 880 | 2.06x |
| Qt | ~3,281 | 2,400 | 1.37x |

So the registered MDEs are conservative rather than optimistic. Two things the check cannot
separate: it tests the capture model and a constant arrival rate together, and the arrival
rate is visibly not constant (OpenStack's example-bearing changes per created month range 136
to 232). A pass is therefore evidence that the two errors are small or cancel, not that either
is zero.

### RQ1 on the study's own windows (2026-09-15, job 144345)

The first run using the train and dev windows rather than a random holdout from one month.
Both organizations, base plus both adapters on both dev windows, equalized training, one
seed. `datasets/results/rq1-windows.json`. Completed in 2:19:50 against a 4:30 request; all
seven outcome-neutral checks pass and the apparatus holds.

| arm | exact match | normalized EM | edit similarity |
|---|---|---|---|
| base, OpenStack dev | 0.048 | 0.209 | 0.687 |
| base, Qt dev | 0.033 | 0.187 | 0.717 |
| OpenStack adapter on OpenStack | 0.306 | 0.358 | 0.815 |
| Qt adapter on OpenStack | 0.285 | 0.335 | 0.813 |
| Qt adapter on Qt | 0.319 | 0.343 | 0.824 |
| OpenStack adapter on Qt | 0.308 | 0.332 | 0.819 |

| contrast, matched minus mismatched | pooled | change-averaged |
|---|---|---|
| OpenStack, 235 changes | +0.0212 [-0.0029, +0.0466] | +0.0338 [-0.0062, +0.0744] |
| Qt, 175 changes | +0.0110 [-0.0208, +0.0433] | +0.0094 [-0.0341, +0.0534] |

**Gate: fail, under both estimands.** Neither lower bound clears zero, and OpenStack's misses
by 0.003. Normalized exact match agrees throughout (+0.0230 and +0.0110 pooled), so this is
not an artifact of the strict metric.

**The first thing that is new.** Both contrasts are positive. The two earlier pilots had
opposite signs, and the signs swapped when training sets were equalized, which left
run-to-run variation as large as the effect. Here both organizations lean the way RQ1
predicts, on windows chosen by the design rather than by a random split.

**The second thing, which matters more.** Adaptation is enormous and organization-specificity
is tiny. Training moves exact match from 0.048 to 0.306 on OpenStack, roughly a sixfold gain
of 26 points. The organization-specific part of that is 2 points. An adapter trained on
OpenStack scores 0.308 on Qt's held-out refinements, against 0.319 for Qt's own adapter, and
actually edges its own organization's 0.306. Whatever the adapters learn is almost entirely
the task -- the form of a refinement, the conventions of a diff-shaped answer -- and almost
none of it is the organization. If a fingerprint exists it is about one thirteenth the size
of the adaptation effect it rides on.

**What this does to the power argument, and it is not what scaling suggested.** A square-root
extrapolation from the pilot's +0.030 at 880 changes gives about +0.021 at the test window's
projected size, which would have put the observed effect exactly at the detection threshold.
Running the simulation on these variances instead (`datasets/results/power-rq1-windows.txt`,
400 trials, 1,000 resamples, tolerance 0.005) says otherwise:

| | observed effect | MDE at projected test size | ratio |
|---|---|---|---|
| OpenStack, 1,804 changes | +0.0212 | **+0.0141** | 1.50 |
| Qt, 3,197 changes | +0.0110 | **+0.0133** | 0.83 |

**Qt binds, and the earlier analysis said OpenStack did.** That reversal is the finding. What
binds is not the smaller MDE but the smaller ratio of effect to MDE, and Qt's observed effect
sits *below* what its own sample can detect. The gate requires both organizations to clear
zero, so on these estimates RQ1 fails on Qt even if the effect is real in both. OpenStack, by
contrast, has about 50% headroom where the scaling argument predicted none.

Three things this does not license. The MDE and the observed effect come from the same run,
so "observed exceeds MDE" is a statement about this sample's variance structure, not a
guarantee about the test window. One seed underlies both. And the dev windows are censored
unequally, which is the direction that would most distort Qt's estimate relative to
OpenStack's.

The Stage 1 decision it forces is real, and belongs at registration rather than after: a pass
rule requiring both organizations is, on current estimates, a rule Qt cannot satisfy. Either
that conservatism is accepted and stated, or the rule is something else, and either way it is
fixed before the test window is opened.

**What this is not.** One seed, not the registered three. The dev windows, not the sealed test
window. And both dev windows are censored, OpenStack missing an estimated 37.0% of its
example-bearing cohort and Qt 17.9%, unequally and against the slow reviews; Qt's window is
also one month of two because of the ban, which is why it carries 175 changes against
OpenStack's 235 and has the wider interval despite Qt being the larger corpus. This is the
best available pre-registration estimate of RQ1. It is not the RQ1 answer.

**Training, for the record.** Both adapters ran 542 steps on equalized sets, 4,321 and 4,323
items after refusals, reaching final-epoch mean losses of 0.288 and 0.221 from first losses of
0.733 and 1.060. Adapter weight norms 18.41 and 18.26, close enough that neither adapter can
be said to have moved further than the other.

### Qt's ban lifts, and the corpus is complete (2026-09-16)

`scripts/resume_when_allowed.sh` probed Qt's Gerrit with five requests every twenty minutes
from 20:29. Fourteen probes answered nothing. The fifteenth, at 01:45, answered all five, and
the script built 2025-10 at one request a second, finishing 04:30: **826 examples, and Qt's
thirteenth month**. The snapshot had been on disk since the fetch that preceded the ban, so
nothing was refetched; only the build, which needs a comments request per change and a diff
request per comment, had been blocked. Total ban duration from the first refused handshake:
about thirty-three hours.

| Qt | examples | after dedup | pilot | train | dev |
|---|---|---|---|---|---|
| 12 months (before) | 10,622 | 9,918 | 1,300 / 403 ch | 8,254 / 3,160 ch | 364 / 175 ch |
| **13 months** | **11,448** | **10,695** | 1,301 / 404 ch | 8,443 / 3,208 ch | **951 / 462 ch** |

The dev window is where the missing month lived, so it nearly triples in changes and Qt's dev
window is now **larger than OpenStack's 235**, reversing the relationship every result so far
was measured under.

**The censoring figures move a third time, and settle.** Qt's dev was being reported as 70.4%
missing, which was one absent month plus real censoring of the other. With the month built it
is 28.8%, all of it censoring.

| window | OpenStack missing | Qt missing | differential | with Qt's month absent |
|---|---|---|---|---|
| train | 5.0% | 3.0% | 2.08 pt | 0.83 pt |
| dev | 39.1% | 28.8% | **10.33 pt** | 31.26 pt |
| test, fetched 2027-02 | 1.1% | 0.7% | **0.36 pt** | 0.54 pt |

Qt's estimator check passes at 0.019 against a two-standard-error band of 0.050. OpenStack's
still fails at 0.086 against 0.071, which is the cohort-trend limitation and is unaffected by
any of this.

**The decision has now survived three revisions of the numbers that justified it.** Creation
windows stand: the confirmatory contrast carries 0.36 points of differential censoring against
the dev window's 10.33, a factor of 29. The ratio has been 26, then 58, now 29, while the
underlying figures moved by tens of points. That the conclusion never depended on the figures
being right is worth more than any one of them.

**What it costs the windowed RQ1 result.** Job 144345 measured Qt's contrast on 175 changes,
+0.011 [-0.0208, +0.0433]. Job 145084 reruns it on 462, which should narrow that interval by
roughly a third without touching OpenStack's. Nothing about the earlier run was wrong; it was
measured on a corpus that was missing a month, and said so.

### The cohort-trend worry, tested properly (2026-09-16)

`scripts/quasi_independence.py`, `datasets/results/quasi-independence.json`. Lynden-Bell needs
the lag and its truncation limit to be quasi-independent, and the limit here is a
deterministic function of creation month, so the assumption is that review latency is
stationary over the eighteen months the corpus spans. The log recorded that it fails, citing
OpenStack's P(lag<=1) rising from 0.667 in the oldest cohort to 0.905 in a recent one. That
citation was wrong, and the conclusion drawn from it was too strong.

**The obvious diagnostic is biased, and most of that slope is the truncation.** Each cohort's
rate is conditional on its own horizon, so a cohort with three months to settle reports
P(lag<=1 | lag<=3), not P(lag<=1). Simulating from a single stationary law with the real
cohort sizes reproduces 0.753 rising to 0.904 on its own. The apparent trend is mostly an
artifact of the very truncation the analysis exists to correct.

| | conditional Kendall tau (Tsai 1990) | quasi-independence |
|---|---|---|
| OpenStack | +0.0173 [-0.0162, +0.0492] | not rejected |
| Qt | -0.0018 [-0.0310, +0.0267] | not rejected |

The tau is restricted to pairs whose order the truncation could not have hidden, which is
what makes it survive the bias above. Neither organization rejects.

**The goodness-of-fit check was also the wrong yardstick, and its verdict survives anyway for
one organization.** `censoring.py` compares the fit against the longest-horizon cohort and had
been calling a gap outside a binomial two-standard-error band a failure. The statistic is a
maximum over thirteen correlated lags, whose null is much wider than any single comparison, so
that band was too tight by construction. Calibrated against its own simulated null instead:

| | max gap | null median | null 95th | p | verdict |
|---|---|---|---|---|---|
| OpenStack | 0.0857 | 0.0359 | 0.0670 | **0.017** | rejected |
| Qt | 0.0192 | 0.0217 | 0.0443 | 0.580 | not rejected |

So OpenStack's fit really is off, at p = 0.017 rather than the clear failure the crude band
implied, and Qt's is squarely consistent. Quasi-independence is not what is wrong with
OpenStack: the tau does not reject it, and whatever the misfit is, it is not a latency trend
that a cohort covariate would absorb.

**How much it could matter, bounded by refitting.** Restricting the fit to the six most recent
cohorts trades the identified tail for cohorts that resemble the windows being estimated:

| | dev missing, pooled | dev missing, recent cohorts | test at acceptance |
|---|---|---|---|
| OpenStack | 39.1% | 32.2% | 1.1% -> 0.0% |
| Qt | 28.8% | 26.3% | 0.7% -> 0.0% |

The dev figures could be about seven points lower for OpenStack and two for Qt, in the
direction that makes the dev window less censored than reported. The test window's figure only
shrinks. So every way of fitting this points the same way on the decision: the confirmatory
contrast is nearly uncensored, and the dev window is not. The registered figure stays the
pooled one, which is the more conservative of the two.

**Corrected in the record.** The earlier entry's claim that quasi-independence "is violated,
and OpenStack's own check says so" rested on a biased diagnostic and a miscalibrated band. The
misfit is real but milder, the mechanism is unidentified, and the cohort-aware refit is a
bound rather than a fix.

### The prior question: is organization decodable at all? (2026-09-16)

`sphragis/measure/probe.py`, `scripts/separability.py`, `datasets/results/separability.json`.

RQ1 measures behaviour: whether an adapter trained on one organization generates better
refinements for it. It answers weakly, two exact-match points inside a twenty-six point
task-adaptation effect. The prior question had never been asked. If organizational identity
is not decodable from the review text at all, then that small advantage is not an adapter
failing to use a signal; there is no signal. If it is decodable, the gap between what a probe
reads and what an adapter uses is itself a finding, and a named one in the 2026 literature.

A bag-of-words naive Bayes over reviewer comment text, deliberately the weakest instrument
that could show the effect: deterministic, no hyperparameters to tune into a result, CPU
only. Changes are held out whole, as in the generative contrast, and the interval is a
cluster bootstrap over changes.

**Accuracy alone would have meant nothing.** OpenStack's examples are 47% Python and Qt's are
49% C++, so a classifier reading file extensions scores in the nineties having learned only
which language it is looking at. Two controls, following Liu et al. (arXiv:2606.07103, 2026):
restrict to one suffix present in both organizations, and compare against two projects inside
a single organization, which is what "different codebase, same organization" looks like.

| condition | changes | balanced accuracy |
|---|---|---|
| raw, any file type | 4,048 | 0.837 [0.812, 0.837] |
| **cross-organization, `.py` only** | 319 | **0.849 [0.769, 0.867]** |
| within OpenStack, two projects, `.py` | 180 | 0.828 [0.726, 0.838] |
| within Qt, two projects, `.py` | 39 | 0.892 [0.749, 0.954] |

**The cross-organization probe does not beat the within-organization baselines.** Its estimate
sits inside both of their intervals. Two projects in one organization are as separable as two
organizations, so what the classifier reads is the codebase, and organization is the wrong
altitude to look for it.

**This is not the representation-behaviour dissociation it was expected to be.** The design of
that check anticipated a probe that could see what the adapter could not use. Instead both
instruments agree: near-zero at the organizational level, strong at the project level. Two
methods with nothing in common reaching the same answer is the most informative thing to come
out of the corpus so far.

**What it suggests, and what the corpus can test.** The study fixes the organization as the
unit. The evidence says the codebase is. The same apparatus can test it without modification:
assemble two project-level corpora inside one organization, train an adapter on each, and run
the identical matched-versus-mismatched contrast. If project-level adapters separate where
organization-level ones do not, the finding is that the learnable unit is the codebase, which
is directly consequential for the direction: a privacy perimeter drawn around an organization
is not drawn where the signal lives.

**Three bugs found while building it, all in the probe rather than the data.**

- Folds were assigned by shuffling changes round-robin, leaving each fold's label mix to
  chance. Measured at 0.25 to 0.79 on a balanced sample, which moved a chance-level probe to
  0.65. Folds are stratified by label now.
- The bootstrap renamed each resampled change so a twice-drawn change became two clusters.
  That is right for a difference of means and wrong for a cross-validated classifier: the
  copies carry identical text, landed in different folds, and trained the model on what it was
  scored on. The interval rose clear of the estimate it was meant to bracket, 0.837 against
  [0.856, 0.874].
- Balanced accuracy was pooled across folds before averaging. A fold predicting everything one
  label and another predicting everything the other each score 0.5 alone, but their pooled
  recalls average above it, which returned 0.55 for a probe with nothing to learn. It averages
  per fold now, and the null fixture sits at exactly 0.5.

**Stated limits.** A bag-of-words model is weak, so a null from it is weaker evidence than a
null from a learned encoder would be. Qt's within-organization pair is 39 changes against a
Python-bindings project, which is a poor control; OpenStack's 180-change pair is the one to
read. And `.py` is the only suffix both organizations carry in quantity, so the content
control costs most of the corpus.

### OpenStack's capture misfit: three explanations tested, none survives (2026-09-16)

Calibrated against its own simulated null, the fit's maximum gap against the longest-horizon
cohort rejects OpenStack at p = 0.017 and clears Qt at p = 0.580. The roadmap carried this as
an open item with a named suspect. The suspect is innocent, and so are the next two.

- **A latency trend violating quasi-independence.** Ruled out already: Tsai's conditional
  Kendall tau rejects quasi-independence for neither organization.
- **A mixture of project families.** OpenStack's corpus spans 264 projects, and the two big
  communities settle at genuinely different speeds: F(0) is 0.594 for `starlingx/*` against
  0.390 for `openstack/*`, a twenty-point gap in same-month settling. Their mix also drifts,
  from 32% starlingx in the oldest cohort to 48% in the newest. That is a real compositional
  effect, and it does not explain the misfit: fitting `openstack/*` alone still rejects at
  p = 0.035.
- **Qt being the more homogeneous corpus.** False, and measurably so. Qt's per-project lag
  distributions spread further than OpenStack's family-level gap: F(0) runs from 0.512 for
  `qt/qtdeclarative` to 0.758 for `qt-creator/qt-creator`, a spread of 0.247 across five
  projects with at least 120 changes each. Qt's top project also drifts more across cohorts
  than OpenStack's, 6.2 points against 3.4. Whatever distinguishes the two organizations
  here, it is not that one is a cleaner single population.

**So the misfit stays open**, and the honest reading is that the fit is off for OpenStack for
a reason not yet identified. The bound already recorded still holds: refitting on recent
cohorts moves the dev figure about seven points toward less censoring and leaves the test
window's figure smaller, so every fit points the same way on the decision that depends on it.

**The side finding is worth more than the answer that was being chased.** Review latency
differs sharply between projects inside one organization. `qt-creator` settles 76% of its
example-bearing changes in the month they were created; `qtdeclarative` settles 51%. That is
a quarter of the whole distribution's range, between two projects under one organizational
roof, measured on process rather than prose.

It corroborates the separability probe from a direction with nothing in common with it. The
probe read reviewer word choice and found projects as distinguishable as organizations; this
reads how long review takes and finds the same thing. Two measurements sharing no mechanism,
agreeing that the project is where the variation lives, is a stronger argument for the
granularity question than either alone.

### The contrast is not blind (2026-09-16, job 145092, condition `marker-1`)

`datasets/results/calibration-marker-1.json`. One organization's train window split into two
halves that no change spans, a fixed annotation appended to every refinement in the second,
and the identical matched-versus-mismatched contrast RQ1 uses.

| arm | exact match |
|---|---|
| base on half b | 0.000 |
| a's adapter on a | 0.310 |
| a's adapter on b | 0.000 |
| b's adapter on b | 0.316 |
| b's adapter on a | 0.000 |

| contrast | estimate |
|---|---|
| half a, 182 changes | **+0.3096 [+0.2488, +0.3761]** |
| half b, 182 changes | **+0.3158 [+0.2652, +0.3672]** |

**The question this was built to answer is answered.** Every null this study has produced was
ambiguous between "there is no organizational fingerprint" and "this contrast cannot see
fingerprints of any size". It can see them. Planted at full strength the contrast returns a
third of an exact-match point per example with intervals nowhere near zero, and the gate
passes. So RQ1's nulls are nulls about organizations, not about the instrument.

**The scale is worth stating plainly.** A convention imposed on every refinement moves the
contrast +0.31. The real difference between OpenStack and Qt moves it +0.021. Whatever
separates two organizations is roughly a fifteenth of a mechanical rule applied to everything.

**And the apparatus refused to read it, correctly, for the first time on a real run.** The
mismatched arms score exactly 0.000, because an adapter trained on annotated refinements
appends the annotation to everything and can never exact-match an unannotated reference. Test
5, `non_degeneracy`, requires every condition's exact match to lie strictly between 0 and 1,
so it failed and `apparatus_holds` went false: **APPARATUS FAILS: H1 would not be read.**

That is the halt rule doing its job on live output rather than in a unit test. The ceiling
condition is degenerate by construction, and a study that reported "gate passes, +0.31" from
it would be reporting an artifact of a rule that makes one arm unscoreable. The pass is
evidence the instrument works; it is not a result, and the apparatus is what says so.

**So the floor is not yet known.** Full strength is too strong to measure with: it saturates
one arm. The detection floor lives at the weaker rates the sweep already generates, realised
0.039, 0.086, 0.251 and 0.501 for the annotation and 0.007 to 0.164 for quote style, where
the mismatched arm can still score above zero. Those conditions are what turn a null into a
bound, and they are the next run.

**Recorded caveat.** The annotation is deliberately the easiest thing a model could learn, so
its +0.31 is a ceiling and not an estimate of what any realistic convention would produce.
The quote-style conditions are the realistic end, and their ceiling is a realised 0.164
because most refinements carry no single-quoted literal.

### SPORC as the interim target (2026-09-17)

Research Computing retired `rc-onboard` for research jobs on 2026-09-16, and `fl-mlm` has no
TIGRIS association: in ColdFront both `fl-mlm` and `prdiscourse` carry **Needs Review**, and
the RC documentation grants every project without a pending review a TIGRIS Slurm account.
`sacctmgr show assoc` lists `fl-mlm` on `sporc` only, and `sbatch --test-only` against the
`tigris` partition fails with `Invalid account or account/partition combination`.

`fl-mlm` is valid on SPORC today. Measured there, not taken from node tags:

| | |
|---|---|
| architecture | x86_64 Intel, RHEL 9.8 |
| GPU | A100 40 GB (job 21705076, `nvidia-smi`); one node of 4x H100 80 GB |
| driver | 610.43.02, CUDA 13.3, so the cu130 torch wheel applies; the `cuda11` feature tag is stale |
| network | compute nodes reach PyPI, the PyTorch index, GitHub and Hugging Face (job 21705465) |
| submission | from the TIGRIS login with `--clusters=sporc`; `$HOME` is shared |

**Not yet measured:** whether the 7B training fits in 40 GB. No TIGRIS run logged peak GPU
memory, and the GH200's unified memory would not have surfaced an overflow. The first SPORC
run records it, along with seconds per step, since every `--time` in `scripts/` was sized on a
GH200.
*Measured 2026-10-03: see "The registered 7B on a 40 GB A100" below.*

**Constraint this places on results.** A result set that mixes GH200 and A100 runs confounds
the contrast with hardware. Each job's output now records its cluster, job, GPU and peak memory,
so a mixed set is detectable from the files rather than from memory. Results written before
2026-09-17 carry no such record; all of them ran on TIGRIS GH200s under `rc-onboard`.

### Where RQ2 sits against the 2026 attacks (2026-09-17)

RQ2 asks what a federated adapter update leaks about the client that produced it. Three lines of
prior work bound what is already known, and none of them asks RQ2's question.

**The strongest 2026 attack is exact-membership, and it assumes the easy threat model.**
ProjRes (arXiv:2604.21197, April 2026), read in full: an honest-but-curious server observing
**per-client** gradients, with **neither secure aggregation nor differential privacy** assumed.
It reports AUC 1.000 on CoLA and SST across BERT-Base, GPT2-Large, Llama3-8B and Qwen2.5-14B,
and LoRA leaks at AUC 1.000 for batch sizes up to 16 and 0.957 at 512. Two things limit how
far it reaches into this study:

- **It degrades on long inputs.** AUC falls to 0.807 (BERT-Base) and 0.819 (GPT2-Large) on
  IMDB, and the authors attribute it to sequence length. A code-review refinement with its
  context is long, so the headline "near 100%" should not be expected on this corpus.
- **It names RQ2's question as out of scope.** Quoting its limitations: "ProjRes operates as a
  data-level MIA, identifying membership only when a sample exactly matches one in the training
  set ... this overlooks the semantic generalization ability of LLMs." Inferring a property of
  the data, rather than the presence of one sample, is the part it does not do.

**Secure aggregation is not a safe harbour, so RQ2 cannot lean on it.** Gradient disaggregation
(arXiv:2106.06089) recovers individual updates from aggregates using how often each client
participated across rounds. Kerkouche, Ács and Fritz (arXiv:2303.03908, WPES at CCS 2023), read in full,
infer client-specific properties from aggregated updates alone, passively, through the
linearity of aggregation over rounds whose client composition varies. Their method, PROLIN, is
evaluated on **MNIST, CIFAR-10 and Fashion-MNIST with a LeNet**, and the only properties studied
are **membership** and **misbehaviour** (gradient-inversion and gradient-ascent poisoning). Data
source is not studied. Its F1 falls as clients grow, from 50 to 200 in their CIFAR-10 runs.

The more useful line is in their future work: PROLIN "is not limited to membership inference and
misbehaving detection, it can disaggregate the linear features of any supervised detector
model." That hands RQ2 its attack for the secure-aggregation threat model rather than leaving it
to be invented: a source-identity detector, trained the way the separability probe is, plugged
into PROLIN's disaggregation. Neither the property nor the domain has been tried.

**What none of them target: where a client's data came from.** Every attack above infers
something about individual samples or client behaviour. RQ2's property is the client's
**source** -- which organization, or which project -- and this corpus is what makes that
question testable, with two organizations, 345 projects and a time-split design.

**And tonight's evidence changes what the question should be.** The separability probe found
two projects inside one organization as distinguishable as two organizations, and review
latency differs between projects under one roof by a quarter of its whole range. If source
leaks, it most likely leaks at the project, not the organization. So RQ2 is sharper framed as
two altitudes than one: does an adapter update reveal its organization, does it reveal its
project, and which boundary does a privacy policy drawn around organizations actually protect.

**The design this implies.** Two threat models, because the literature has shown the second is
not a defence: a server seeing per-client updates, and a server seeing only aggregates across
rounds of varying composition, attacked through the linearity that 2303.03908 exploits. And
the long-input regime is where the contribution is sharpest, since that is exactly where the
exact-membership state of the art is weakest.

### The contamination battery separates the windows, on fifteen times the sample (2026-09-17, job 148092)

`datasets/results/contamination-openstack-6mo-with_context.partial.json`. Six post-cutoff months
(2024-10 to 2025-03) against the six-month control (2023-08 to 2024-01), built by one pipeline
under one cutoff, scored on hunks with context on the base `Qwen/Qwen2.5-Coder-7B`. The job was
still running guided completion when these were read: the membership scores are written before
the generative half starts, which is the change made after job 145093 lost exactly this result
to its wall.

| method | post-cutoff | pre-cutoff | gap | 95% bootstrap, by change |
|---|---|---|---|---|
| **Min-K%++, k = 20** | -1.7952 | -1.7212 | **-0.0740** | **[-0.1286, -0.0175]** |
| Min-K%, k = 20 | -7.4461 | -7.3169 | -0.1291 | [-0.2824, +0.0287] |

1,971 post examples over 797 changes, 2,503 pre over 877. The point gap is `compare_windows`,
the battery's own definition; the interval resamples changes within each window independently,
since the windows are separate populations rather than paired.

**The first interval in this battery's history to exclude zero, and it points the right way.**
A higher Min-K%++ score means the model finds the text more familiar. The pre-cutoff control,
which predates the checkpoint's release and plausibly sits in its training data, reads as more
familiar than six months the model cannot have seen. That is the direction membership predicts
for a known-member control.

| run | control | scored | Min-K%++ gap |
|---|---|---|---|
| 143898, bare hunks | 1 month | 35 / 28 | +0.221 [-0.052, +0.524] |
| 143956, with context | 1 month | 161 / 116 | -0.058 [-0.200, +0.084] |
| **148092, with context** | **6 months** | **1,971 / 2,503** | **-0.074 [-0.129, -0.018]** |

The point estimate held still between the last two runs while the interval tightened around it
until zero fell outside. That is what more sample does to an effect that is there, and what it
does not do to noise, which on the first run had the sign backwards.

**What it supports: less than the first reading of it claimed.** This entry originally called
the gap evidence that the instrument works. A control run an hour later withdrew that.

Meeus et al. (SoK, SaTML 2025, arXiv:2406.17975) show that membership benchmarks built post hoc,
with members and non-members from different periods, carry distribution shifts strong enough
that a **model-less bag-of-words classifier** separates them, and that this invalidates reading
the separation as memorization. This battery is such a split, so their control was run on
exactly the 4,473 examples Min-K%++ scored, using the separability probe's classifier with
changes held out whole:

| discriminator, post against pre | score |
|---|---|
| model-less bag-of-words, no model at all | balanced accuracy **0.589 [0.555, 0.639]** |
| Min-K%++ on the base checkpoint | AUC **0.540 [0.516, 0.564]** |
| Min-K% | AUC 0.530 [0.497, 0.561] |

**The blind baseline does at least as well as the membership score, and probably better.**
Balanced accuracy is a lower bound on a classifier's AUC, so the comparison is tilted toward
Min-K%++, and it still does not come out ahead. By the SoK's criterion the -0.074 gap cannot be
told apart from ordinary drift across eighteen months of OpenStack: the windows differ in what
they are about, and that alone is enough to produce a gap this size.

So the battery neither shows exposure nor validates the instrument. It is uninformative, which
is a legitimate result for a check registered as corroborative, and it means the study's
protection against contamination rests where it always did: **the post-cutoff windows postdate
the checkpoint's release**, so they cannot have been in its pretraining data, whatever a
membership score says. The SoK's recommended alternatives, randomized splits and injected
canaries, need control over the training data, which a released checkpoint does not give.

**Min-K% does not separate the windows.** Its interval covers zero on the same examples. That is
the pattern expected if Min-K%++ is the more sensitive of the two, which is the reason it is the
registered primary.

**The completed job agrees with the partial, and guided completion stays at its floor.** The full
`contamination-openstack-6mo-with_context.json` reproduces both membership gaps to four places,
so writing membership first lost nothing. Guided completion reproduced 1.13% of 798 post-cutoff
hunks verbatim against 0.88% of 1,027 control hunks, a gap of +0.0025: the floor, as registered.
Its edit similarity leans the same way as Min-K%++, 0.364 post against 0.403 pre, and the
blind-baseline result applies to it exactly as it does to the membership score, so it is not
read as exposure either.

### The calibration sweep: the adapter, not the contrast, sets the floor (2026-09-18, jobs 148088-148091)

`datasets/results/calibration-marker-{0,0.05,0.1,0.25}.json` beside `marker-1`. One organization's
train window split into two halves no change spans, a fixed annotation appended to a fraction
of refinements in half **b** only, and the identical matched-versus-mismatched contrast RQ1 uses.
One condition per job, all under `fl-mlm`.

| condition | realised plant | contrast on a | contrast on b | gate |
|---|---|---|---|---|
| marker-0 | 0.000 | -0.018 [-0.046, +0.008] | -0.014 [-0.038, +0.009] | fail |
| marker-0.05 | 0.039 | -0.005 [-0.034, +0.028] | +0.019 [-0.002, +0.043] | fail |
| marker-0.1 | 0.086 | -0.009 [-0.034, +0.016] | -0.012 [-0.038, +0.014] | fail |
| marker-0.25 | 0.251 | **+0.214 [+0.147, +0.288]** | **-0.086 [-0.137, -0.037]** | mixed |
| marker-1 | 1.000 | +0.310 [+0.249, +0.376] | +0.316 [+0.265, +0.367] | pass, degenerate |

**The negative control is clean.** Two halves differing in nothing return intervals covering zero
on both sides, the adapters emit the annotation 0.000 of the time, and the apparatus holds. The
contrast does not fire on a difference that is not there.

**What sets the floor is what the adapter learns, and that is not linear.** The annotation's
presence in the planted adapter's outputs, against its presence in the training data:

| realised in training | emitted by the planted adapter, on a / on b |
|---|---|
| 0.000 | 0.000 / 0.000 |
| 0.039 | 0.007 / 0.006 |
| 0.086 | 0.033 / 0.076 |
| **0.251** | **0.617 / 0.656** |
| 1.000 | 0.991 / 0.998 |

Below about a tenth of refinements the adapter barely absorbs the convention at all, so there is
nothing for the contrast to see: 0.039 and 0.086 return nulls not because the instrument is blind
but because the adapter never learned what was planted. At a quarter it absorbs it and then
**amplifies** it, applying a convention seen in 25% of training refinements to roughly 64% of its
outputs. Greedy decoding is the registered decoder and is the likeliest amplifier, since it turns
a sharpened distribution into a deterministic choice; that is a hypothesis, not yet tested.

**Amplification makes the contrast non-monotone, and that is a validity problem for the gate.** At
0.25 the planted adapter adds the annotation to references in its own half that do not carry it,
scoring 0.160 there against the unplanted adapter's 0.246. So the matched adapter **loses on its
own organization's data**, and the contrast on the planted side reads -0.086, excluding zero on
the refuting side. The fingerprint is learned, strongly, and the gate reads it as evidence against
the hypothesis. Between the floor and the ceiling the gate never passes: its only pass is the
degenerate case where one arm cannot score.

**What that means for RQ1's null.** An organizational convention present in under a tenth of
refinements would not be learned by these adapters, so it could not show; one present in a
quarter could be learned and still read negative. RQ1's +0.021 is consistent with no fingerprint,
and also with a low-frequency one the adapter never absorbs. The honest bound is therefore on what
**LoRA adaptation under greedy decoding absorbs and reproduces**, not on what organizations
contain, and the Stage 1 report has to say so rather than presenting the null as a statement about
organizations alone.

**What is known already, and what is not.** The two tendencies underneath are not new. LoRA's
low-rank constraint favouring dominant patterns over minority ones is reported for classification
(Scientific Reports, 2026, from its summary only), and generative models over-weighting their
modes is a recurring theme of the model-collapse literature. The closest recent work, Skobelev,
Fithian and Han (arXiv:2609.16454, 15 September 2026, read in full), fine-tunes with LoRA on
surveys and CodeNet and finds that supervised fine-tuning moves output diversity toward the
target from either direction depending on model and data. It measures collision probability
**under sampling**, and it does not address greedy decoding at all, nor compare a pattern's
training frequency with its output frequency.

What this entry adds is the consequence for measurement: under the greedy decoding that exact
match requires, a matched-versus-mismatched adapter contrast is **non-monotone in the strength of
the convention it is supposed to detect**, so a fingerprint learned strongly enough to be
over-applied reads as evidence against itself. That is a statement about how adapter-attribution
studies score their own results, and it does not depend on why the amplification happens. Whether
greedy is the amplifier is the separate, testable question, and testing it would set this result
directly beside 2609.16454's sampling-based one.

**Two limits on reading this, stated.** The plant is asymmetric, one half carrying a convention and
the other none, whereas two organizations each carry their own. A symmetric version, convention X
on one half and convention Y on the other, is the closer analogue and would show whether the
matched adapter wins on both sides once neither is convention-free. And the annotation is the
easiest thing a model could learn, so the absorption threshold for a realistic convention is
likely higher than a tenth, not lower.

### RQ1's central finding has not been measured before (2026-09-18)

> **Superseded on 2026-09-23.** The share was measured on corpus v1 with Qt's lint bot in the data;
> the bot audit found nearly half of Qt's organizational effect was the bot. The share on the
> cleaned corpus is not re-measured in this entry.

A novelty check on the result the windowed run produced: that adaptation to code-review
refinement is large and almost entirely task-general, with the organization-specific share about a
thirteenth of it (0.048 to 0.306 exact match, of which 2 points separate matched from mismatched).

The closest work fine-tunes for exactly this task and metric and does not make the decomposition.
Begolli, Aksoy and Neider (arXiv:2507.19271, v2 October 2025, read in full) fine-tune for code
refinement scored by exact match and BLEU, on five industrial C# repositories from one partner plus
the CodeReviewer benchmark. They **do not compare within-project against cross-project
performance, and do not separate task-general gains from organization-specific ones**; they
attribute what they observe to general C# patterns and domain shift. LLaMA-Reviewer
(arXiv:2308.11148) likewise reports the gain from parameter-efficient tuning without decomposing it.

So the matched-versus-mismatched design does something the literature has not: it splits a
fine-tuning gain into the part any organization's data would have taught and the part only that
organization's could. That is the contribution to state first in the Stage 1 introduction, and it
holds whether RQ1's gate passes or fails, because the decomposition is the measurement and the gate
is only one reading of it.

### A codebase fingerprint inside one organization (2026-09-18, job 148203)

> **Qualified later on 2026-09-18.** qt-creator's home advantage holds against qtbase only; against
> qtdeclarative it is +0.005, covering zero. See "The qt-creator fingerprint is a property of the
> pair, not the project" below.

`datasets/results/projects-qt-creator_qt-creator-qt_qtbase.json`. The identical matched-versus-
mismatched contrast RQ1 runs, between two projects inside Qt: `qt-creator/qt-creator` (a) and
`qt/qtbase` (b), holdout by change within the train window, equalized at 1,517 training examples
each, one seed. Both are C++, so the language confound that separates OpenStack from Qt is absent.

| side | matched minus mismatched |
|---|---|
| **qt-creator** | **+0.0788 [+0.0412, +0.1182]** over 154 changes |
| qtbase | -0.0187 [-0.0462, +0.0085] over 166 changes |

Gate: mixed. All seven outcome-neutral checks pass.

| exact match | on qt-creator | on qtbase |
|---|---|---|
| qt-creator adapter | **0.352** | 0.259 |
| qtbase adapter | 0.273 | 0.241 |
| base model | 0.017 | 0.016 |

**qt-creator carries something learnable that is specific to it.** Its own adapter beats the other
project's on its refinements by 7.9 points, interval clear of zero, roughly four times the +0.021
separating OpenStack from Qt. That is not qt-creator's data being easier: it is easier for any
adapter, qtbase's included (0.273 there against 0.241 at home), but the contrast compares two
adapters on the identical examples, so difficulty lifts both arms and cancels. What remains is what
only qt-creator's training data could teach.

**qtbase shows no home advantage, and the reason is visible.** The qt-creator adapter is the stronger
of the two in general and edges ahead even on qtbase, 0.259 against 0.241. A project whose own
adapter cannot beat a neighbour's on its home data either has no distinctive conventions an adapter
absorbs, or has them below the floor the calibration found. The fingerprint is a property of some
projects, not of every project.

**Two measurements with no mechanism in common single out the same project.** qt-creator is also the
outlier on review latency, settling 76% of its example-bearing changes in their creation month
against 51% for `qtdeclarative`. The separability probe, the latency analysis and now the generative
contrast each point at the project as the unit where variation lives, and two of them at this
project specifically.

**Recorded caveats.** The split is holdout by change inside one window, not the time split the
windowed RQ1 used, and holdout is the easier test because train and evaluation share a period. The
fairer comparison is therefore the organization-level pilots, which were holdout by change too and
returned intervals straddling zero, though on far fewer changes. One seed. And one project pair: the
claim this licenses is that a codebase-level fingerprint exists and can be larger than the
organizational one, not that every project has one.

### Greedy decoding adds to the amplification; it does not cause it (2026-09-18, job 148202)

> **Corrected on 2026-10-08.** Neither arm decoded the adapter's unaltered distribution.
> `scripts/decoding_check.py` wrote `datasets/results/decoding-marker-0.25-t1.0.json` under
> transformers 5.17.0, which applies the checkpoint's `repetition_penalty: 1.1` to sampling and
> greedy decoding alike, over the prompt's tokens as well as the output's. Both rates below are
> therefore at penalty 1.1, and the claim about the unaltered distribution is withdrawn. The rerun
> (2026-10-08, "The checkpoint's repetition penalty") reverses the conclusion: sampled without the
> penalty, the adapter emits the annotation near the rate it was trained on, so the overshoot came
> from the penalty, not from what the adapter learned, and greedy decoding without it suppresses
> the planted minority rather than amplifying it.

`datasets/results/decoding-marker-0.25-t1.0.json`. The saved `marker-0.25` adapter, trained with the
annotation on 25.1% of refinements, re-evaluated on exactly the held-out examples the calibration
scored, with only the decoder changed.

| evaluated on | greedy | sampling, T = 1 |
|---|---|---|
| half a, 449 examples | 0.617 | 0.499 |
| half b, 488 examples | 0.656 | 0.545 |

Sampling from the adapter's own unaltered distribution removes about 0.11 on each half and still
emits the annotation at roughly **twice** the rate it was trained on. So the over-weighting is in what
the adapter learned; greedy decoding amplifies it by about a fifth on top. Changing the registered
decoder would not make the gate monotone, which settles the roadmap question of whether it could,
and places this beside Skobelev, Fithian and Han (arXiv:2609.16454), whose sampling-based results
report fine-tuning moving output diversity toward the target: here, for a planted minority
convention, it overshoots.

### The interval measures one source of variance of two, and a null crossed zero (2026-09-18)

> **Corrected later on 2026-09-18.** The inference below overreaches. The run-to-run swing is what
> seed-by-change noise produces (z = -1.47 and 0.00 against it), and a single-seed change bootstrap
> already carries that noise. The only variance it omits is a seed main effect, which two runs give
> no evidence of. The retraction of single-seed results and of the conjunctive power is withdrawn
> pending a measurement. See "The run-to-run swing is noise the interval already carries" below.

The most consequential finding of the night, and it is about the gate rather than about
organizations.

**A pure null excluded zero.** `sym-0` plants nothing, so at a fraction of zero it is the same
experiment as `marker-0`. Verified identical: one SHA-256 per half across the two, the same held-out
examples arm for arm, the same split, training and bootstrap seeds. The two runs disagree:

| identical null | contrast on a | contrast on b |
|---|---|---|
| marker-0 (148088) | -0.018 [-0.046, +0.008] | -0.014 [-0.038, +0.009] |
| **sym-0 (148199)** | **-0.036 [-0.065, -0.007]** | -0.014 [-0.039, +0.010] |

**Nothing on the GPU is bit-reproducible.** Final training losses differ in the fourth decimal (a:
0.30191 against 0.30273). Adapter arms change 19 to 27% of their greedy predictions between the
runs, 83 to 118 of about 440. **The base model, with no adapter, changes 23 to 28 of them.** So
inference is not deterministic either, although `HFGenerator` justifies greedy decoding on exactly
the ground that exact match needs a deterministic output. The mechanism is documented: Yuan et al.
(arXiv:2506.09501, "Understanding and Mitigating Numerical Sources of Nondeterminism in LLM
Inference", read from the abstract page) report bfloat16 greedy decoding varying by up to 9% in
accuracy on DeepSeek-R1-Distill-Qwen-7B across differences in GPU count, GPU type and evaluation
batch size, and attribute it to floating-point arithmetic not being associative. Their remedy,
LayerCast, keeps weights in 16-bit and computes in FP32. What was seen here is the stronger case:
the same GH200 type and the same configuration, run twice.

**The consequence is the gate, not these two runs.** The pairs cluster bootstrap resamples changes
and holds the trained adapters and the decoder fixed. It measures sampling variance only. The
variance from retraining, seed and GPU nondeterminism alike, is about 0.018 on a single contrast,
the same size as the organizational effects this study has been reading (+0.016 to +0.034). An
interval that omits it is too narrow, and a null crossed zero because of it. Bouthillier et al.
(MLSys 2021, arXiv:2103.03098) show that variance from initialization and data sampling "impact
markedly the results" and that a comparison needs trials across those sources, not a bootstrap over
test data alone. The registered design has three seeds for this reason, but the gate reads the
median seed's interval, which is still a single-seed interval.

**What the literature does, and why neither half is enough.** Du et al. (arXiv:2511.19794, November
2025) bootstrap over per-seed deltas on a fixed test set, the opposite choice: seed variance in,
sampling variance out, and three values to resample. At three seeds their protocol never declared a
0.5 to 2.0 point gain significant, even where unpaired t-tests gave p < 0.05. This study's effects
are 1.6 to 3.4 points. A **two-level bootstrap**, resampling seeds and then changes within each,
carries both sources and is the interval the gate should read.

**What it changes in numbers already reported.**

- **No single-seed contrast in this log can be read as excluding zero.** That includes Qt's +0.034
  [+0.010, +0.060] on the full dev window and qt-creator's +0.079 [+0.041, +0.118]. The second is
  about four times the run-to-run swing and is likely to survive; the first is not.
- **The conjunctive power of 0.757 and 0.833 is overstated.** It was simulated from example-level
  resampling of one run, so it too omits seed variance, and the true power at the registered design
  is lower.
- **The gate's non-monotonicity result is unaffected in kind**: the swings there (+0.214 against
  -0.086) are ten times the run-to-run variation.

**What it does not change.** The calibration's negative control is still clean in the sense that
matters: both nulls fail the gate, and the one excursion lies on the refuting side. The contrast
does not manufacture a pass from nothing. It can, however, manufacture an interval that looks
decisive, which is the reason to widen it.

## Open bugs & findings

- **The estimand is not pre-registered.** `paired_difference` pools examples, so a change
  with 40 hunks counts 40 times one with a single hunk. The design fixes the resampling unit
  (the change) and never the estimand. On the seed-0 pilot split one change is 18 of 45
  eval examples; change-weighted exact match is 0.261 against 0.200 pooled. Measured gaps
  between the two estimands reach 118% of a 0.08 effect at 19 changes. A Stage 1 decision.
  On the deduplicated rerun, where the largest held-out change has 5 examples, both give
  +0.333, so the choice did not move this pilot; it will on a window with a large change.
- **The gate reads one-sided.** Now implemented as the lower bound of the 95% interval,
  alpha 0.025. The Stage 1 skeleton still says "excludes zero" and must say which.
- **`model.py` has no tests.** The budget arithmetic moved into `training.py` where CI
  reaches it; `HFGenerator` and the loop body remain untested on CPU.

### Both halves carrying a convention: the gate passes on both (2026-09-18, job 148200)

`datasets/results/calibration-sym-0.25.json`. The symmetric calibration: half a carries `  # approved`
on 25% of refinements, half b carries `  # reviewed` on 25%, equal-length markers, neither half
convention-free. This is the realistic case, two organizations each with their own habit, and it is
the case the asymmetric sweep could not speak to.

| side | matched minus mismatched |
|---|---|
| a | **+0.084 [+0.049, +0.124]** over 183 changes |
| b | **+0.039 [+0.005, +0.071]** over 183 changes |

Gate: **pass**. All outcome-neutral checks pass.

| emission of | on half a | on half b |
|---|---|---|
| a's adapter, its own `# approved` | 0.577 | 0.570 |
| b's adapter, its own `# reviewed` | 0.665 | 0.656 |

Neither adapter ever emits the other's marker. Each over-applies its own at about two and a half
times the trained rate, as in the asymmetric sweep, and on both halves alike, so emission tracks
what the adapter was trained on and not what it is evaluating.

**What this settles.** At 0.25 the asymmetric condition refuted the hypothesis on the planted side
(-0.086), because the one adapter carrying a habit lost to an adapter carrying none. With a habit on
each side, over-application costs both adapters on the other's half, and the matched adapter wins at
home on both. The non-monotonicity found in the sweep is a property of the one-sided design, not of
the gate in the case RQ1 is about. It remains a stated limitation for a fingerprint present in one
organization only.

**What it costs.** Exact match halves: 0.147 and 0.148 at home against about 0.31 in the null
(`sym-0`). The gate detects a learned convention even when learning it hurts the metric overall,
which is the right behaviour for a fingerprint test and the wrong one to read as usefulness. Side b's
lower bound, +0.005, sits close to zero on one seed.

### The qt-creator fingerprint is a property of the pair, not the project (2026-09-18, jobs 148377, 148378)

The two remaining pairs among qt-creator, qtbase and qtdeclarative, same protocol as job 148203,
one seed each. qtdeclarative is the smallest of the three, so both new pairs equalized at 788
training examples per side, against 1,517 for the first pair.

| pair (a vs b) | train per side | a: matched minus mismatched | b: matched minus mismatched |
|---|---|---|---|
| qt-creator vs qtbase | 1,517 | **+0.079 [+0.041, +0.118]** | -0.019 [-0.046, +0.008] |
| qt-creator vs qtdeclarative | 788 | +0.005 [-0.024, +0.032] | **+0.042 [+0.005, +0.074]** |
| qtbase vs qtdeclarative | 788 | -0.024 [-0.060, +0.008] | +0.017 [-0.025, +0.059] |

**qt-creator's home advantage does not replicate.** Against qtdeclarative, qtdeclarative's adapter
scores 0.323 on qt-creator's refinements against qt-creator's own 0.328. So the earlier entry's claim
that qt-creator "carries something learnable that is specific to it" holds relative to qtbase only.
Two of six directional contrasts exclude zero, both on the supporting side, in different projects.

**qtbase never wins at home.** Its adapter loses on its own refinements to both neighbours' (0.241
against 0.259, 0.243 against 0.267). qtbase teaches an adapter less than the other two do, at home
and away, which reads as heterogeneous or harder training data rather than an absence of habits.

**The pairs differ in training size as well as in projects.** The first pair trained on twice the
data. Job 148408 reruns qt-creator vs qtbase cut to 788 per side (`TRAIN_SIZE=788`, a nested
subsample of the 1,517), which separates the two explanations for qt-creator's +0.079.

**What survives for Plan D.** The separability probe still reads the codebase and not the
organization. The generative contrast between projects is real in two directions of six and not
organized by project, so "the codebase is the unit" is not yet supported by the contrast itself.

### The run-to-run swing is noise the interval already carries (2026-09-18)

Corrects "The interval measures one source of variance of two" above.

A single-seed contrast is the true effect, plus a seed main effect b that shifts every change at
once, plus per-change terms, plus seed-by-change interaction e. The change bootstrap resamples
changes, and e varies from change to change, so its spread is inside the interval already. What
the interval cannot see is b. The swing between the two identical nulls therefore indicts the
interval only if it is larger than e alone would make it.

It is not. Per example, the difference between the two runs' contrasts, clustered by change and
bootstrapped (10,000 resamples), gives the swing that seed-by-change noise alone would produce:

| half | marker-0 | sym-0 | swing | its SE with no seed effect | z |
|---|---|---|---|---|---|
| a | -0.0178 | -0.0356 | -0.0178 | 0.0122 | -1.47 |
| b | -0.0137 | -0.0137 | 0.0000 | 0.0087 | 0.00 |

Only 3.7 to 5.3% of per-example contrasts change between the runs. Adapter predictions change on
18.5 to 26.3% of examples, but exact match on only 1.8 to 2.9%: 87 to 91% of the changed predictions
go from one wrong answer to another (base model: 22 of 23 and 27 of 28). A moment estimate from the two halves puts b's
SD near 0.005, which would widen a single-seed standard error of about 0.014 by some 6%. Two runs
cannot distinguish that from zero, and cannot rule out more.

**What this withdraws.** The claim that no single-seed contrast can be read as excluding zero, and
that the conjunctive power of 0.757 and 0.833 is overstated. Both rested on reading the 0.018 swing
as omitted variance. The sym-0 excursion below zero is the kind of tail event a mildly
anti-conservative interval produces across the dozen null contrasts this log has read.

**What stands.** Nothing on the GPU is bit-reproducible, and the registered design's three seeds
still need an interval that spans them rather than one seed's. That interval is built (next entry),
and the seed main effect is now being measured rather than inferred: `sym-0` at seeds 2 and 3.

### An interval that spans the seeds: built, reviewed, and its coverage measured (2026-09-18)

`sphragis/measure/stats.py` `crossed_bootstrap`, `sphragis/experiment/walk.py` `crossed_gate`.
Seeds and changes are crossed, every seed scoring every change, so the interval is Owen's
pigeonhole bootstrap (Ann. Appl. Stat., 2007): one draw of seeds and one of changes, independent
and with replacement, the statistic over their intersection. A nested bootstrap (changes, then
runs within each) would treat a seed's shift as independent per change and average it away; an
industry comparison of that nested form found it very conservative, 98 to 99% coverage against
95 (Indeed Engineering, July 2026). Built beside the registered gate, not registered.

**Coverage under a null** (`datasets/results/crossed-coverage.json`, `scripts/crossed_coverage.py`).
Changes, their sizes and difficulty drawn from sym-0's real null arm; stable per-arm outcomes and
per-seed redraws calibrated to the three things the identical nulls measured (single-seed SE,
run-to-run SD, churn). A seed main effect sigma_b is added, sized by bisection so the effect
realized after clipping is the one labelled, and re-measured from the trials (0.0051, 0.0104,
0.0203 at three seeds). 1,000 trials a cell, 2,000 resamples, nominal 0.025 a side, standard
error about 0.005.

| seeds | sigma_b | median seed: above / below | crossed: above / below | width: median / crossed |
|---|---|---|---|---|
| 3 | 0 | 0.023 / 0.012 | 0.024 / 0.013 | 0.0536 / 0.0524 |
| 3 | 0.005 | 0.018 / 0.025 | 0.020 / 0.026 | 0.0534 / 0.0530 |
| 3 | 0.01 | 0.035 / 0.027 | 0.026 / 0.020 | 0.0540 / 0.0557 |
| 3 | 0.02 | **0.063 / 0.059** | 0.037 / 0.036 | 0.0556 / 0.0647 |
| 5 | 0 | 0.019 / 0.015 | 0.021 / 0.021 | 0.0531 / 0.0501 |
| 5 | 0.005 | 0.021 / 0.021 | 0.032 / 0.024 | 0.0533 / 0.0508 |
| 5 | 0.01 | 0.020 / 0.025 | 0.020 / 0.024 | 0.0539 / 0.0529 |
| 5 | 0.02 | 0.042 / 0.034 | **0.025 / 0.028** | 0.0549 / 0.0607 |

The 0.02 rows need churn of 0.063 to produce their effect, above the 0.037 to 0.053 the real nulls
showed, so they are a stress case rather than the observed regime.

**What it shows.**

- **With no seed effect the crossed interval costs nothing**: nominal, and no wider (narrower at
  five seeds, since averaging seeds shrinks the churn term).
- **The registered median-seed rule degrades as the seed effect grows**, to 0.122 two-sided at
  three seeds and sigma_b 0.02, two and a half times nominal. Reading one seed's interval cannot
  see a seed's shift, by construction.
- **The crossed interval holds nominal at five seeds** throughout, and at three up to sigma_b
  0.01. At three seeds and 0.02 it reaches 0.073 two-sided: resampling from three seeds understates
  their variance by a third, the few-clusters problem every cluster-robust method shares
  (MacKinnon and Webb). More seeds is the remedy the literature gives, not a cleverer resample.
- One cell sits above nominal on one side (five seeds, 0.005: 0.032, 1.4 standard errors). The
  same trial seeds gave 0.030 in an earlier pass, so that is one draw, not two.

**What it decides, once the real seed effect is measured** (sym-0 seeds 2 and 3, queued): register
the crossed interval as the gate's, retiring the median-seed rule; keep three seeds if the measured
sigma_b is at or below 0.01, and register five if it is above.

**Reviewed in three rounds; every finding reproduced and fixed** (PR #13 comment). The simulated seed
effect was under-sized by clipping; a merge accepted runs trained at different sizes as seeds of
one study; seed runs without a tag overwrote seed-1 results; results recorded the commit at write
time rather than the one the job ran, so a deploy mid-job would have mislabelled them. The last
is why jobs 148404 to 148408 run and record 497ebf2, and the next deploy waits for them.

### What an adapter update's direction reveals: initialization first, training length second, source barely (2026-09-18, job 148438)

`datasets/results/adapter-geometry-s1.json`, `scripts/adapter_geometry.py`. RQ2's per-client
question in its simplest form: is a LoRA update's direction in weight space closer to updates from
its own organization? The cosine between two updates dW = (alpha / r) B A, for every pair of the 35
saved adapters and all 196 adapted modules, computed through r x r traces without forming dW. Run
from a worktree pinned at e23b905 so the queued jobs' checkout was untouched; CPU only, three
minutes. Weight-space provenance is established for the training objective (Paul,
arXiv:2604.08844, AUC 1.00 from spectral features), which names "organic drift from distributional
shift", the same objective on different data, as untested. This is that case.

| pair | cosine |
|---|---|
| identical data and seed, two runs (marker-0 vs sym-0, halves a and b) | 0.964, 0.894 |
| identical data, different seed (sym-0 a, seeds 1 to 3) | 0.128 to 0.137 |
| same seed, disjoint OpenStack halves (sym-0 a vs b, seeds 1 to 3) | 0.132 to 0.142 |
| same seed, disjoint Qt projects, 1,517 each (qt-creator vs qtbase) | 0.135 |
| same seed, OpenStack half vs qt-creator or qtbase | 0.106 to 0.116 |
| same seed, OpenStack half vs qtdeclarative (788) | 0.133 to 0.140 |
| same seed, Qt projects at 788 (qtdeclarative vs either) | 0.212 |
| same seed, OpenStack vs Qt train windows, 4,327 each | 0.055, 0.056 |
| different seed and different data, same organization | 0.031, 0.032 |
| different seed, different organization (OpenStack s2 vs Qt s1) | 0.016 |

**Initialization decides most of it.** Retraining on byte-identical data at the same seed returns
nearly the same update (0.96), with training's own nondeterminism visible (0.89 on the other half);
a different seed on the same data returns 0.13. An observer comparing updates across seeds sees
almost nothing of the data. Federated rounds share an initialization, so the same-seed rows are the
realistic ones.

**Training length decides most of the rest.** Short runs stay closer together (0.21 at 788
examples) and long ones drift apart (0.055 at 4,327), whatever the source. The 0.055 between the
OpenStack and Qt windows is mostly length: at matched size the cross-organization cosine is 0.11.

**Source is a small term.** At matched size, same-organization pairs sit at 0.13 and
cross-organization at 0.11, a 0.02 margin smaller than the effect of training size, and an OpenStack
update is closer to a small Qt project's update than to its own sibling half. Two Qt projects align
exactly as much as two OpenStack halves, so even that margin cannot be separated from language:
OpenStack is Python, Qt C++.

**What it means for RQ2.** An update's raw direction is a weak witness to its source: a
nearest-neighbour attack on cosine would mostly recover seed and training length. RQ2's per-client
attack therefore has to be learned against reference updates at matched initialization and size,
which is FedAttr's design (paired subsets with and without the target), not a similarity lookup. The
null here is informative in its own right: the privacy question is not answered by the geometry
alone, and a defence argued from "updates look alike" would be arguing from the wrong quantity.

Caveats: one seed of the organization-window pair beyond the first; halves and projects overlap
the train windows they were drawn from, so window-versus-subset rows share data; cosine over all
modules pools layers whose roles differ, and a per-layer or spectral reading (Paul's features)
could separate what the pooled cosine does not.

### Training size does not explain the pairwise pattern (2026-09-18, job 148408)

`datasets/results/projects-qt-creator_qt-creator-qt_qtbase-n788.json`. qt-creator vs qtbase rerun at
788 training examples per side (`TRAIN_SIZE=788`, a nested subsample of the 1,517), the size the two
qtdeclarative pairs trained at. Same held-out changes, one seed.

| qt-creator vs qtbase | qt-creator side | qtbase side |
|---|---|---|
| 1,517 per side (148203) | +0.079 [+0.041, +0.118] | -0.019 [-0.046, +0.008] |
| 788 per side (148408) | **+0.044 [+0.013, +0.077]** | -0.003 [-0.035, +0.031] |

At the same 788 examples where qt-creator showed no advantage over qtdeclarative (+0.005), it still
beats qtbase. The difference between the pairs is the pair, not the training size, which confirms
the reading of the earlier entry: qt-creator's refinements carry something qtbase's adapter lacks
and qtdeclarative's has. The effect roughly halves with half the data, as a learned property
should, and qtbase still never wins at home.

### RQ2's first result: a client's update reveals its organization, within a language too (2026-09-18, jobs 148513, 148621)

> **Corrected the same day, and again with a third organization.** The interpretation below
> overreaches: per project there is no organization pull beyond the codebase family, and once a
> content type is carried by two organizations at several projects each, organization is not
> attributable at all (0.416 against a 0.506 majority). See "What the client updates identify is the
> codebase family" and "The organization is not in the update" below. The numbers stand; the
> organizational reading does not.

`datasets/results/client-updates.json`, `client-geometry.json`, `client-attribution.json`. The
geometry of the RQ1 adapters said an update's raw direction is dominated by initialization and
training length. So this holds both fixed, as a federated round does: 34 clients of exactly 64
examples, disjoint by change, each restored to one identical initial LoRA state (checked) and
trained 8 steps on Qwen2.5-Coder-7B-Instruct. Update norms land in a band of 3.54 to 3.76.
Sources are eight projects labelled organization, content and project, so organization and
language can be told apart: Python in both organizations (OpenStack nova, neutron, ironic; Qt
pyside-setup), documentation in both (starlingx/docs, qtdoc), C++ in Qt (qt-creator, qtbase). The
content labels are majorities, not purities: the Python projects are 69 to 75% `.py`, starlingx/docs
99% `.rst`, qtdoc 67% `.qdoc`. Run from worktrees pinned at ec7cb80 and fbefafb.

The attack is the simplest learned one: an attacker holding reference updates from each candidate
assigns a new update to the class whose other members it aligns with most (mean cosine, leave one
out). 10,000 label permutations each.

| attributing | classes | accuracy | majority | p |
|---|---|---|---|---|
| **organization** | 2 | **0.912** (31 of 34) | 0.647 | 0.0001 |
| project | 8 | 0.500 | 0.176 | 0.0001 |
| content | 3 | 0.647 | 0.353 | 0.0005 |
| **organization, Python clients only** | 8 vs 4 | **0.917** | 0.667 | 0.012 |
| **organization, documentation only** | 4 vs 6 | **0.900** | 0.600 | 0.014 |

| relation between two clients | mean cosine | pairs |
|---|---|---|
| same organization and content, other project | 0.264 | 57 |
| same project | 0.260 | 64 |
| other organization and content | 0.228 | 208 |
| same organization, other content | 0.219 | 176 |
| other organization, same content | 0.215 | 56 |

**The update carries its organization, and not through its language.** Restricted to one kind of
content, where both organizations contribute and language cannot carry it, organization is still
attributed at 0.90 and 0.92. Clients from different organizations writing the same kind of content
are the least aligned pairs of all.

**At this altitude the signal is organizational, not per project.** Two clients from different
projects of one organization align as closely as two from the same project (0.264 against 0.260),
and more than same-content clients across organizations (0.215). This is the reverse of what RQ1's
generative contrast and the separability probe suggested, where the project looked like the unit.
The two instruments measure different things: the contrast asks whether an adapter *performs*
better at home, the geometry whether updates *look* alike. An organization can leave a mark on how
its adapters move without that mark buying held-out exact match.

**Where it lives.** Per-module attribution rises toward the output: median organization accuracy
0.794 over layers 0 to 7 and 0.926 over layers 24 to 27; project 0.353 against 0.588. (The best single
module reaches 1.000, but that is the maximum of 196, so it is not evidence.)

**Caveats, in order of weight.**

- **The permutation p-values treat clients as exchangeable, and clients share their project.** The
  organization claim rests on eight projects, and within Python the Qt side is one project, within
  documentation both sides are, so the within-content rows are also between-project tests. A
  project-level test, the unit that can support an organizational claim, needs more projects per
  organization than this corpus's train window offers in matching content.
- One initialization and one client size (64 examples, 8 steps). Longer local training moves
  updates apart (the RQ1 geometry), and whether the signal survives it is untested.
- Per-client updates, no secure aggregation. The aggregate threat model is the next question
  (FedAttr's paired-subset design with the watermark removed).

**Against the state of the art.** Weight-space provenance was shown for the training objective
(Paul, arXiv:2604.08844), which named same-objective different-data drift as untested; source
attribution under secure aggregation was shown for deliberate watermarks (FedAttr,
arXiv:2605.06596). This is the untested case, same objective and natural data, and the answer at
this scale is that an organization's own conventions are enough.

### What the client updates identify is the codebase family, not the organization (2026-09-18)

Corrects the interpretation of the entry above, whose tables stand. The organization accuracy of
0.912 is a statement about class means, and class means inherit the class's composition. Per
project, measured from the same cosines:

| from | toward | relation | mean cosine |
|---|---|---|---|
| pyside (Qt, Python) | Qt C++ | same organization | 0.215 |
| pyside | OpenStack Python | same language | 0.212 |
| pyside | Qt docs | same organization | 0.181 |
| starlingx/docs (OpenStack) | OpenStack Python | same organization | 0.227 |
| starlingx/docs | Qt docs | same content | 0.219 |
| qtdoc (Qt) | Qt C++ | same organization | 0.230 |
| qtdoc | OpenStack docs | same content | 0.219 |
| nova | neutron, ironic | same organization and language | **0.274** |
| qt-creator | qtbase | same organization and language | **0.263** |
| OpenStack Python | Qt C++ | neither | 0.252 |

Qt's one Python project is no more Qt-like than Python-like; it is an island. The documentation
projects lean toward their own organization by 0.01 at most. What stands out is a **family**: the
OpenStack Python services align with one another as closely as clients of one project do, and so
do Qt's two C++ libraries. Neither organization alone nor language alone raises alignment; the
two together do.

So the within-content rows of the entry above are family tests in disguise: within Python the Qt
side is one project, within documentation each side is one project, and a project is recognisable
from its update. (The C++ cell built to settle this later returned 0.395 against a 0.698 baseline:
no organization effect at all beyond content and project.) **The defensible claim is that a client's update identifies its codebase family.**
Whether the organization is what defines a family, a house style shared across the organization's
projects in one language, cannot be separated here, because each organization-and-language cell
holds one to three projects and the only cross-organization comparison within a language rests on
one Qt Python project.

**This agrees with the separability probe and with RQ1's project contrasts**, both of which put the
signal at the codebase rather than the organization. Three instruments now point the same way.

**What would separate them.** Several projects per organization *in one shared language*, on both
sides. The train and dev windows offer that only for OpenStack Python (starlingx/test, config,
distcloud, swift, nova, neutron, ironic); Qt's Python is pyside alone. A third Gerrit organization
with several Python projects (Wikimedia's hosts pywikibot and many Python tools) would give the
cross-organization, same-language, multi-project cell this design lacks.

### AOSP as RQ2's third organization, and why it can only ever be RQ2's (2026-09-18)

To separate an organization from its codebase family, RQ2 needs several projects per organization
in one shared language on both sides. Qt's C++ libraries have that; a second organization with
several C++ projects on public Gerrit supplies the other side. AOSP (android-review.googlesource.com)
does: seven C++-dominant projects (art, system/core, bionic, frameworks/native, frameworks/av,
external/perfetto, system/netd), about 40% of merged changes carrying inline comments in a sample
of thirty. It answers residential addresses and refuses datacenter ranges, so it is fetched from a
workstation, and `fetch --project` bounds it and records the restricted query in the snapshot.

**Its public review record ends on 2025-03-27.** The fetch shows 547 to 753 merged changes a month
for these projects through 2025-03, then 2 to 9. Google moved Android development to internal
branches that week and made aosp-main read-only (9to5Google, 2025-03-26; Android Authority).
AOSP therefore has no dev or test window under RQ1's registered windows and cannot join RQ1. RQ2's
client design needs no time split, so its months 2024-11 to 2025-03 serve, extended back to 2024-01
for volume.

**The same filters, a different mix of what they drop.** Per month AOSP yields about 220 examples
against OpenStack's 458 and Qt's 880. The drop profile differs in composition rather than in kind:
comments by the change's own author account for 40% of AOSP's drops against 21 to 24% elsewhere,
metadata files for 30% against 39 to 55%, unanchored comments for 19% against 12 to 30%. Android
reviewers and authors work in the review thread more, which the author filter removes on all three
organizations alike.

### The seed main effect, measured: about 0.013, and it is what limits power (2026-09-18, jobs 148199, 148405, 148407)

> **Narrowed later on 2026-09-18.** "What limits power" held for the null at this size only; see
> "RQ1 at three seeds, and the seed effect in the setting that counts" below.

`datasets/results/seed-effect-sym-0.json`, `scripts/seed_effect.py`. The null `sym-0` at seeds 1, 2
and 3, same corpora, split and held-out examples. Per organization half, the contrast at each seed,
and per pair of seeds the shift against the change-clustered noise of the per-example difference
(10,000 resamples), which is what seed-by-change churn alone would produce.

| half | seed 1 | seed 2 | seed 3 |
|---|---|---|---|
| a | -0.0356 | -0.0200 | -0.0067 |
| b | -0.0137 | +0.0252 | +0.0137 |

Pairwise z against churn alone: +0.88, +1.66, +0.76 on a; +2.50, +1.70, -0.75 on b. Between-seed
variance 0.000305, of which churn accounts for 0.000139, leaving **sigma_b^2 = 0.000166, sigma_b =
0.0129**. Three seeds and two halves is little to estimate a variance from, and this is the null at
about 1,800 training examples, not RQ1's windows at 4,327; RQ1's own seeds 2 and 3 (jobs 148404,
148406) give the estimate in the study's setting.

**The registration rule fixed in advance gives five seeds**: the seed effect exceeds 0.01, past which
three seeds under the crossed interval do not hold nominal.

**It also decides power, which the rule did not address.** Conjunctive power at the projected test
window (`conjunctive-power-s*-b*.json`, 300 trials each), for the effects the windowed run showed:

| seeds | sigma_b | crossed interval | median-seed rule |
|---|---|---|---|
| 3 | 0 | 0.790 | 0.770 |
| 3 | 0.005 | 0.600 | 0.670 |
| 3 | 0.01 | 0.387 | 0.573 |
| 5 | 0 | 0.820 | 0.773 |
| 5 | 0.005 | 0.690 | 0.723 |

A seed effect of this size is the size of the organizational effects themselves (+0.011 to +0.034),
so an honest interval must carry it, and power falls with it. The median-seed rule's higher figures
are what ignoring it buys, the same excess its coverage showed. **Seeds, not test changes, are now
the lever on power**: the seed component shrinks only as 1/S. Cells at sigma_b 0.013 for five, seven
and ten seeds are running, and the registered seed count becomes the smallest giving conjunctive
power of 0.80 at the seed effect measured in RQ1's own setting.

**This corrects the morning's correction.** "The run-to-run swing is noise the interval already
carries" was right about the two same-seed reruns, which differ only by GPU nondeterminism. Across
seeds the contrast moves by more than churn explains, so the seed main effect is real, and the
crossed interval is needed for the reason first given, at a size now measured rather than
inferred.

### Review of the RQ2 and power code: one packing flaw, four small ones (2026-09-18)

Commits 38936f3 to 405462b reviewed, every finding reproduced and fixed. The one that touches a
result: `clients.partition` could get stuck behind a client no remaining change completed, losing
every client after it, so client counts depended on the shuffle. The executed run (148513) was
affected in count only, its clients disjoint and exactly sized: starlingx/docs gave 4 where 5 are
possible. The packer is now first-fit decreasing over open clients, which reaches the maximum for
every corpus but starlingx/docs (5 of 6, where very large changes cannot pack exactly). The next
client run, with AOSP added, uses it. The others: a skipped micro-batch now stops a client as a
skipped step does, since it leaves the client short; `conjunctive_power` refuses a seed effect with
one seed instead of recording one it did not simulate; `seed_effect` no longer crashes on a pair
with no noise; adapter geometry skips the zero-norm initial state.

### Organization beyond project, tested with the project as the unit (2026-09-18)

The client-level permutation treated clients as exchangeable, and clients share their project. The
honest test leaves each client's own project out of every class mean, so an organization has to be
recognised from its *other* projects, and permutes organization labels across projects, not
clients (`attribution.group_permutation_p`, exact over all distinct relabelings when few enough).
On the 34 clients of job 148513:

| scope | projects | accuracy | p |
|---|---|---|---|
| all clients | OpenStack 4, Qt 4 | 0.794 | 0.057, exact over 70 relabelings |

Suggestive and not significant, and eight projects cannot give much less than this. No single
content type has two projects on both sides, so the language-controlled version cannot run here.
The AOSP and Qt C++ cell (seven and six projects, 1,716 relabelings) is built for exactly this test.

**The review of the packing fix caught a confound in the fix itself.** First-fit decreasing opens
clients in order of change size, so keeping the first `limit` kept the clients built around each
project's largest changes: one change and one reviewer each for a project with big changes, twenty
small changes for another. The attack could have read the packing instead of the source. Clients
now take at most a quarter of their examples from any one change, and the `limit` kept are a seeded
random draw from all full clients. The executed run predates both packers' flaws only in count;
the next run is the first under the corrected one.

### RQ1 at three seeds, and the seed effect in the setting that counts (2026-09-18, jobs 148198, 148404, 148406)

`datasets/results/rq1-qtfull-seeds.json`, `seed-effect-qtfull.json`. The windowed RQ1 run repeated
at seeds 2 and 3, same corpora, split and held-out examples, read by `crossed_reread`.

| seed | OpenStack | Qt |
|---|---|---|
| 1 | +0.0159 | +0.0337 |
| 2 | +0.0177 | +0.0263 |
| 3 | +0.0177 | +0.0337 |

| reading | OpenStack | Qt | verdict |
|---|---|---|---|
| median seed, pooled (registered) | +0.0177 [-0.0099, +0.0439] | +0.0337 [+0.0089, +0.0600] | mixed |
| crossed, pooled | +0.0171 [-0.0061, +0.0403] | +0.0312 [+0.0080, +0.0565] | mixed |
| median seed, change-averaged | +0.0290 [-0.0131, +0.0724] | +0.0354 [+0.0062, +0.0645] | mixed |
| crossed, change-averaged | +0.0300 [-0.0085, +0.0690] | +0.0312 [+0.0041, +0.0594] | mixed |

**All four readings agree: mixed.** Qt's refinements carry an organization-specific gain that clears
zero on three seeds and both estimands; OpenStack's do not. The dev-window contrast is stable
across seeds, and the earlier single-seed numbers hold.

These are dev-window numbers, and the seal right-censors that window: 39.1% of OpenStack's and
28.8% of Qt's changes in it were still open when collection closed, a 10.3-point differential. The
test window at its registered fetch horizon carries 1.1% and 0.7%, so the confirmatory contrast is
not read under this distortion, and a dev result that depends on slow reviews would not survive
into it.

**The seed main effect in this setting is indistinguishable from zero**: the per-seed contrasts vary
by 0.0008 (OpenStack) and 0.0035 (Qt), every pairwise shift sits within seed-by-change churn (|z| at
most 0.64), and the moment estimate is negative, with a one-sided 95% upper bound of **0.0098** on two
degrees of freedom. Seeds 1 and 3 happen to give identical contrasts, which is coincidence, not a
repeated run: their adapters differ (final losses 0.048 against 0.68, distinct norms) and they share
only 309 of 565 predictions.

**This narrows an earlier claim.** "Seeds are the lever on power" came from the null's sigma_b of
0.013, measured on 1,800 training examples. RQ1 trains on 4,327, where the effect is smaller than
the measurement can see. Longer training converging more consistently is the plausible reason, and
the two settings are now both on record.

**By the rule fixed before any of these runs landed, the registered design takes three seeds**, and
the crossed interval, which costs nothing at this seed effect and holds nominal to 0.01 where the
median-seed rule does not. The power figures computed at sigma_b 0.013 stand as the worst case,
not the expected one.

### Inference numerics registered: fp32 (2026-09-18, jobs 148667, 149196)

`datasets/results/determinism-sym-0-gh-a-081.json`, `-gh-a-003.json`. The base model over the same
150 prompts, four passes a job, two jobs on different nodes.

| comparison | predictions differing, of 150 |
|---|---|
| fp32, the two jobs | **0** |
| bf16, the two jobs | 5 to 7 |
| bf16, repeated inside one job | 0 to 2 |
| bf16, a reloaded model inside one job | 1 to 2 |
| bf16 against fp32 | 17 to 19 |

**bf16 greedy decoding does not reproduce, even within one process**, which is what the two nulls'
disagreement was. **fp32 reproduces exactly across jobs and nodes**, matching Yuan et al.
(arXiv:2506.09501v2, read from the paper): "FP32 precision consistently achieves near-perfect
reproducibility with negligible variance, FP16 shows moderate variability, while BF16 exhibits
substantial instability", and their recommendation, "If using greedy decoding with a single run,
please use FP32 precision to improve the reproducibility of your results". Their LayerCast keeps
weights in bf16 and computes in fp32 to save memory; this upcasts the weights as well, which a
GH200 has room for at 7B, and is the stronger of the two. The earlier reading that
the node was the variable is wrong: a fresh job on the stored run's own node differs from it as much
as a job on another node.

`HFGenerator` now upcasts the bf16 weights to fp32, exactly, before generating, and every result
records `inference_dtype`. This is the rule fixed in the ROADMAP before the jobs ran: fp32 if bf16
differs between nodes and fp32 does not.

### Secure aggregation does not hide which source was in the round (2026-09-18)

`sphragis/measure/aggregate.py`, `scripts/aggregate_attack.py`,
`datasets/results/aggregate-attack.json`. The per-client attack assumes the server sees each
update; secure aggregation shows it only the round's mean, which is what a federated deployment
would claim as its protection. Both detectors below are what an honest-but-curious server could
run with reference updates of its own, computed exactly from the Gram matrix `adapter_geometry`
already recorded, without touching the weights.

| target | rounds of 4 | rounds of 8 | paired difference at 8: own | a stranger's |
|---|---|---|---|---|
| OpenStack | AUC 0.729 | AUC 0.750 | +0.038 | -0.002 |
| Qt | AUC 0.650 | AUC 0.732 | +0.016 | -0.002 |

**Membership**: rounds of one size, half holding exactly one client of the target and half none,
scored by the round's alignment with the attacker's reference updates from that source, the
detected client never among them. 0.5 is no signal.

**Paired difference**: FedAttr's mechanism (arXiv:2605.06596) with the watermark removed, the
average of rounds holding the target minus the average of rounds without it, read against the
source's direction. It recovers the target's own direction and nothing for a client of another
organization, which is the baseline it has to beat.

**Bigger rounds score no worse.** A larger round dilutes the target's share as 1/size, but averages
the other participants' noise away at the same rate, so the alignment holds: 0.729 to 0.750 for
OpenStack, 0.650 to 0.732 for Qt.

**What it does not yet show.** The reference is the rest of the target's clients, which in this
corpus means the rest of its codebase family, so this inherits the per-client result's open
question: the detector may be reading the family rather than the organization. The rounds are drawn
from one source against all others rather than from a realistic mixed cohort, one client of the
target a round, and the client updates are a single initialization and a single local-training
length. What it does establish is the shape of the leak: aggregation over four to sixteen clients
does not remove it, and the mechanism that finds a planted watermark finds a natural source too.

### Mixed rounds, and a detector that was reading its own reference (2026-09-18)

Extends the entry above to the deployment question: not "was this named client in the round" with
the other participants drawn from other organizations, but "did this organization take part" with
the round drawn from every client. The organization's clients are split once into the attacker's
reference and the participants it may contribute, so no round is scored against itself.

Averaged over eight random reference splits, each drawn from a stream independent of the rounds,
with the standard deviation across splits:

| target | round of 4 | round of 8 | round of 16 |
|---|---|---|---|
| OpenStack, 1 of its clients present | AUC 0.659 (sd 0.070) | 0.688 (0.062) | 0.753 (0.086) |
| OpenStack, 2 of its clients present | 0.771 (0.138) | 0.828 (0.090) | 0.887 (0.084) |
| Qt, 1 of its clients present | 0.668 (0.061) | 0.721 (0.051) | not measurable |
| Qt, 2 of its clients present | 0.765 (0.063) | 0.852 (0.075) | not measurable |

Detection rises with how many of the organization's clients are in the round, and rises with the
round rather than falling: a larger round dilutes the target's share and averages the other
participants' noise away at the same rate. Qt's rounds of sixteen are not measurable here, since
with 22 of the 34 clients it leaves too few outsiders to fill one without it.

**The ordering is reliable and the difference is small.** Behind OpenStack's 0.887 the two classes'
mean scores are 0.7151 and 0.7065: one part in a hundred. An aggregate does not shout its
participants; it leans, consistently, and the next entry is what that leaning is worth to an
attacker who watches more than one round.

(The first run of this table read 0.765, 0.726 and 0.725 on OpenStack's one-client row, from a
single reference split taken in listing order; see the correction below.)

**First run of this said AUC 1.000, and that was a defect in the detector.** The two classes were
scored against references of different sizes, eleven clients for rounds holding the target and six
for rounds without, and a larger reference has a more central direction, so the comparison read
reference size rather than membership. One fixed reference for both classes gives the numbers
above. A test now pins the split.

### What the design can detect: a sensitivity analysis, replacing power at an observed effect (2026-09-18)

> **Superseded.** These sizes and bounds belong to the retired organization-against-organization
> gate on corpus v1; the current bounds are the fixed-K simulation's (2026-09-30), and its test
> size is re-projected over twelve months (audit, 2026-09-30).

`datasets/results/sensitivity-b0.0098.json`, `scripts/sensitivity.py`. The test window's size is
fixed by what exists, so the Stage 1 question is not "what is the power" but "what is the smallest
effect this design detects". Power computed from a pilot's own estimate is biased upward, the more
so when the pilot looked promising (Albers and Lakens, JESP 2018; Lakens, Collabra 2022), which is
why the 0.833 figure is withdrawn rather than updated.

Simulated at the projected test-window sizes, under the crossed interval, at the seed main effect's
one-sided 95% upper bound of 0.0098, with marginal power 0.894 per organization so the conjunctive
gate reaches about 0.80:

| organization | changes | three seeds | five seeds |
|---|---|---|---|
| OpenStack | 2,171 | **+0.0235** | +0.0210 |
| Qt | 3,937 | **+0.0211** | +0.0179 |

**The design detects about two exact-match points per organization.** Two more seeds buy 0.002 to
0.003, which is why three is registered: the seed term is already small beside the change term at
these window sizes.

**Bracketed by the seed effect's own uncertainty** (`sensitivity-b0.json`), since three seeds
estimate a variance poorly and the honest statement is a range rather than a figure:

| seed main effect | OpenStack | Qt |
|---|---|---|
| 0.000, the point estimate | +0.0160 | +0.0129 |
| 0.0098, the 95% upper bound | +0.0235 | +0.0211 |

So the design resolves somewhere between 1.3 and 2.4 exact-match points. Qt's dev-window effect
(+0.031) is above the whole range and OpenStack's (+0.017) inside it, which is why one organization
clears zero and the other does not, and why the Stage 1 report should state the range.

**Read against the dev window, this predicts the outcome we have.** Qt's dev-window effect is
+0.031, above its threshold; OpenStack's is +0.017, below its own. The gate came out mixed on
exactly that pattern, and a test window that behaves like the dev window would return mixed again.
That is a statement about what the study can resolve, and it is better made now, in the Stage 1
report, than discovered afterwards.

### Exact match earns its registration: the quieter metrics lose more signal than noise (2026-09-18)

The sensitivity analysis puts the design's resolution at about two exact-match points, which is
where the observed effects are, so the obvious lever is a less noisy outcome. Exact match is
binary and maximally variable; the run already records a normalised exact match and an edit
similarity. Read over the three seeds under the crossed interval, on the same clusters:

| metric | OpenStack: effect, half-width, ratio | Qt: effect, half-width, ratio |
|---|---|---|
| exact match (registered) | +0.0171, 0.0232, **0.74** | +0.0312, 0.0243, **1.28** |
| normalised exact match | +0.0183, 0.0247, 0.74 | +0.0298, 0.0255, 1.17 |
| edit similarity | -0.0003, 0.0117, 0.03 | +0.0059, 0.0092, 0.64 |

**Edit similarity halves the interval and costs five-sixths of the effect.** An adapter trained on
the right organization is not generally closer in string distance to the reference; it is more
often exactly right. The organizational gain lives in the last token as much as the first, which is
what an exact-match criterion is for and what a graded string distance averages away.

So the registered metric is the one the data supports, not merely the one chosen first, and the
resolution limit is a property of the question rather than of the instrument. The change-averaged
estimand does not help either: its Qt interval is wider relative to its effect (0.77 against 1.28).

### A secondary estimate pooled across organizations (2026-09-18)

> **Superseded on 2026-09-23.** The pooled figure rested partly on Qt's lint bot (bot audit), and the
> secondary estimate is not part of the current design.

The conjunctive gate asks whether *each* organization shows the effect, which is what a generality
claim needs and what costs the design its resolution. A pooled estimate answers the weaker question,
whether organizations leave a fingerprint on average, and is the sharpest reading the same data
supports. Over the three seeds, every change from both organizations as one cluster set:

| reading | estimate | interval | effect over half-width |
|---|---|---|---|
| OpenStack alone | +0.0171 | [-0.0057, +0.0407] | 0.74 |
| Qt alone | +0.0312 | [+0.0079, +0.0565] | 1.28 |
| **both pooled, 697 changes** | **+0.0260** | **[+0.0090, +0.0440]** | **1.48** |

**It is a secondary, never the gate.** Pooling treats the two organizations as one population of
changes, so a single organization with a strong effect can carry it, which is the failure mode the
conjunctive rule exists to prevent; and with two organizations there is no way to model
between-organization heterogeneity rather than assume it away. Registered as a secondary estimate,
reported beside the gate, and fixed now while the test window is sealed.

### Why one organization shows the effect and the other does not (2026-09-18, exploratory)

> **Superseded on 2026-09-23.** A post hoc subgroup reading on corpus v1; Qt's side of it rested
> largely on its lint bot (bot audit). Not a finding.

The dev-window contrast broken down by the project each held-out change belongs to, pooled over the
three seeds. Exploratory, on the dev window, with small per-project samples and no multiplicity
correction: a description of where the organizational average comes from, not a test.

| Qt, by project | contrast | examples | | OpenStack, by project | contrast | examples |
|---|---|---|---|---|---|---|
| qt-creator | +0.021 | 291 | | starlingx/docs | +0.041 | 138 |
| qtbase | +0.030 | 135 | | starlingx/test | -0.050 | 47 |
| qtdeclarative | +0.017 | 98 | | starlingx/distcloud | -0.078 | 34 |
| qtdoc | +0.012 | 81 | | openstack/kayobe | +0.027 | 25 |
| qtopenapi | +0.023 | 57 | | starlingx/update | +0.042 | 24 |
| qtmultimedia | +0.000 | 56 | | openstack/ironic | -0.030 | 22 |

**Qt's effect is spread across its projects**; every project with more than fifty examples is at or
above zero. **OpenStack's projects disagree in sign** and average to nothing.

This is the same picture RQ2's client updates gave, from the generative side. OpenStack's Gerrit
hosts a federation of loosely coupled projects, StarlingX and Zuul among them, whose conventions
need not agree; Qt's projects are one house. So "organization" is a useful boundary exactly when
the organization's projects share conventions, and the gate's mixed verdict is not two noisy
measurements of one quantity but two different situations. RQ1's registered claim, that
organizations leave a learnable fingerprint, is therefore too strong as stated for a federation and
about right for a house, which is a finding rather than a failure, and it is what the conjunctive
rule was built to expose.

### The privacy LoRA provides by design is the wrong privacy for an organization (2026-09-18)

Malekmohammadi and Farnadi, "LoRA Provides Differential Privacy by Design via Random Sketching"
(arXiv:2409.17538, revised 2026-02-10), prove that low-rank adaptation is equivalent to training
with noisy batch gradients, the noise decreasing in the rank, and derive an inherent differential
privacy guarantee when the adaptation matrices A are frozen, with the level set by rank and batch
size. They offer it as the reason LoRA-tuned models resist privacy attacks.

**That guarantee is about examples, and RQ2 is about sources.** Differential privacy at the example
level bounds what an adversary learns about whether one training example was used. It does not
bound what an update reveals about *where its data came from*: an organization's conventions are a
property of the distribution, shared across every example, and a mechanism that hides each example
individually can leave the distribution entirely legible. The attacks measured here read exactly
that residue, and they work on updates whose A matrices were trained rather than frozen, so the
paper's regime is not even the one they run in.

**This is the sharpest positioning RQ2 has.** LoRA-Leak (arXiv:2507.18302) attacks membership of
examples; FedAttr (arXiv:2605.06596) attributes a deliberate watermark; Malekmohammadi and Farnadi
bound example-level leakage by design. None of them asks whether an update betrays its source, and
the answer here is that it does, through secure aggregation, without a watermark, at the altitude a
data-governance policy is actually written at.

### Capacity and placement: where the source signal sits agrees with where adapters store things (2026-09-18)

Tan, Du and Feng, "How Many Bits Can an Adapter Write?" (arXiv:2607.21351, 2026-07-23), measure how
much a LoRA adapter can hold: 1.7 to 2.8 bits a trainable parameter against full fine-tuning's 3.6,
with memorization varying nearly twofold by **placement**, MLP against attention, at matched
parameter counts. They measure total information stored, not where it came from, and report that
membership inference "did not resolve the difference between these adapters".

Two things follow for RQ2. Their placement finding matches ours from the other side: per-module
attribution here is highest in late MLP projections (median organization accuracy 0.926 over layers
24 to 27 against 0.794 over layers 0 to 7, the single best module being layer 27's MLP gate
projection). Where an adapter stores most is where its source is most legible, which is one
statement rather than two coincidences.

And their negative result frames ours. Membership inference failed to separate their adapters;
source attribution separates ours. The quantity that survives is not which examples were used but
which distribution they were drawn from, which is also the quantity a data-sharing agreement
between organizations is written about. Their proposed next step, measuring an adapter's capacity
before it is shared rather than after it is attacked, is the same instinct as RQ2's, one altitude
up.

### The reference split was following the order clients arrive in (2026-09-18)

Found by reading the defence curve rather than the code: Qt's detection ran *below* chance and fell
further with noise (0.386 at four times the update norm, 0.336 at sixteen), which no amount of
masking explains. A detector that is anti-correlated is measuring something other than membership.

The attacker's clients were split into reference and participants by taking the first half of a
sorted list. Clients arrive grouped by project, so for an organization spanning several projects,
Qt's C++, documentation and Python, the reference came from different projects than the
participants: the score then measured the distance between two projects, and rounds holding the
target scored lower than rounds without it. The split is now random, seeded, in both the Gram-based
attack and the vector-space defence curve, and a test builds an organization of two projects in
listing order and fails if the detector runs backwards.

The corrected mixed-round figures are in the entry above. What the bug did not touch: the per-client
attribution, which uses every other client rather than a split, and the paired-subset difference,
which holds a target out by name.

### What RQ2 is about, in the words of the people proposing it (2026-09-18)

Federated fine-tuning of code models across organizations is not a hypothetical RQ2 invents. Luo et
al., "When Fine-Tuning LLMs Meets Data Privacy: An Empirical Study of Federated Learning in
LLM-Based Program Repair" (arXiv:2412.01072, in TOSEM), federate program repair over as many as 100
simulated clients with QLoRA and FedAvg, uploading adapter parameters to a central server. Their
motivation is stated plainly: federated learning "facilitates private entities to utilize their data
collaboratively, while addressing the concern of data privacy by learning a model without exposing
the raw data of each client", and "Data privacy is also protected by not exposing local data to each
participating client". They name differential privacy and secure aggregation as possible additions
and implement neither, and they state no adversarial threat model. The same setting appears for
code translation between proprietary entities (arXiv:2501.05724).

**That is the claim RQ2 tests, and the claim is about raw data.** What the server receives is the
adapter, and this log's measurements say an adapter identifies where its data came from, through
secure aggregation, with no watermark, at the altitude a data-sharing agreement is written at. The
gap is not that these papers are wrong about raw data staying home; it is that "the data never
leaves" and "nothing about the data leaves" are different sentences, and only the first is
demonstrated.

### The aggregate betrays the project more clearly than the organization (2026-09-18)

`datasets/results/aggregate-attack-project.json`. The same mixed-round detector, with the target a
project rather than an organization: rounds drawn from every client, half holding one of the
target's clients, scored against the target's other clients, eight reference splits.

| target project | clients | AUC, rounds of 4 | paired difference: own, a stranger's |
|---|---|---|---|
| qt/pyside-setup | 4 | 0.821 | +0.053, +0.006 |
| openstack/starlingx-docs | 4 | 0.814 | +0.059, -0.023 |
| openstack/neutron | 3 | 0.741 | +0.077, +0.012 |
| openstack/nova | 3 | 0.721 | +0.083, +0.014 |
| qt/qtbase | 6 | 0.706 | +0.046, -0.023 |
| qt/qt-creator | 6 | 0.643 | +0.036, +0.037 |
| qt/qtdoc | 6 | 0.627 | +0.036, +0.005 |
| openstack/ironic | 2 | 0.476 | -0.009, +0.022 |

Against the organizations' 0.659 to 0.753 on the same rounds, most projects are detected more
clearly than either organization that contains them, and the two most distinctive, pyside-setup and
starlingx/docs, are the ones whose content sets them apart from their organization's other
projects. ironic, with two clients and so a one-client reference, is at chance.

**This is the per-client result seen through secure aggregation.** What a round leaks is the
codebase; the organization is legible only in so far as its projects resemble each other. A policy
that treats the organization as the unit of disclosure is protecting the wrong boundary in both
directions: it over-promises for a federation whose projects are separately identifiable, and it
under-describes a house whose projects all carry the same hand.

### A fingerprint measured in a moving medium (2026-09-18)

Xu et al., "code_transformed: The Influence of Large Language Models on Code" (arXiv:2506.12014,
revised 2026-02), measure style across more than 20,000 GitHub repositories linked to arXiv papers
from 2020 to 2025 and report conventions shifting toward what models write: snake_case function
names in Python rise from 40.7% in Q1 2023 to 49.8% in Q3 2025. They also measure similarity across
projects; whether they claim convergence is not something the abstract settles and the full text has
not been read.

Two consequences for this study, neither yet a measurement here.

**Timeliness.** If model-written code is spreading through the corpora, an organization's own hand
is being overwritten while the study measures it. That makes the measurement worth making now and
makes any null harder to read: a fingerprint that has faded is indistinguishable from one that was
never there.

**A threat to the train-to-test transfer.** RQ1 trains on 2024-11 to 2025-09 and will test on
2025-11 to 2026-10, a year later, in exactly the period this drift is measured over. An adapter
learns the hand its training window carried; if the test window's hand has moved toward the models',
the contrast is attenuated by drift rather than by an absence of fingerprint. The apparatus can
already say something about this without unsealing anything: the dev window sits between the two,
and the per-project breakdown could be recomputed on the earliest and latest months of the train
window to see whether the contrast is shrinking with time.

### The medium is not visibly moving, at least not the part the probe reads (2026-09-18)

`scripts/separability_over_time.py`, `datasets/results/style-drift.json`. Two readings of whether
the corpus drifts under the study, prompted by the naming-convention shift Xu et al. measure.

**The cross-organization series is not available here, and that is worth stating.** Holding content
fixed needs a suffix both organizations carry, and the only one is Python, which Qt stops writing
during the window: 39 to 122 examples a month in late 2024 against 0 to 31 through 2025, with two
quarters at zero. The accuracies that come out (0.880, then 0.656, then 0.724) track that collapse,
not the organizations' hands, and no other suffix reaches fifteen examples a month on both sides in
more than two months. A time series of organizational separability is simply not measurable on this
corpus.

**Within each organization, its earliest quarter against its latest is at chance**, on its own
dominant suffix, whole changes held out together:

| organization | 2024-10 to 12 against 2025-08 to 10 | changes | accuracy |
|---|---|---|---|
| OpenStack (.py) | ten months apart | 369 | 0.552 [0.466, 0.602] |
| Qt (.cpp) | ten months apart | 986 | 0.510 [0.487, 0.572] |

Both intervals cover 0.5. Over the span that separates RQ1's training window from its test window,
the review text a classifier can read does not identify which end of the year it came from.

**The code half is at chance too** (`style-drift-code.json`). `probe.code_shapes` reads the
refinement itself as convention shapes rather than identifiers, since identifiers name a project's
subject matter while shapes are how it writes them: snake_case, camelCase, PascalCase, SCREAMING
case, dunders, arrows, scope resolution, f-strings, braces, line-final semicolons, each occurrence
one token. On the same quarters:

| organization | changes | accuracy |
|---|---|---|
| OpenStack (.py) | 308 | 0.511 [0.434, 0.562] |
| Qt (.cpp) | 887 | 0.513 [0.453, 0.546] |

So neither the reviewers' words nor the refinements' conventions identify which end of the year
they came from. The drift Xu et al. measure is over three years and across 20,000 repositories with
finer features than ten regular expressions; this says only that within one year, in these two
organizations, on the medium this study actually trains on, the ground is not visibly moving. That
is enough for the train-to-test transfer and not enough to contradict them.

### The calibration survives the change of numerics (2026-09-18, job 149248)

`datasets/results/calibration-marker-0.25-fp32.json`. The condition that produced the gate's
non-monotonicity, rerun under the registered fp32 inference on a different node.

| | bf16 (148090) | fp32 (149248) |
|---|---|---|
| contrast on half a | +0.2138 [+0.1473, +0.2877] | +0.2116 [+0.1455, +0.2851] |
| contrast on half b | -0.0861 [-0.1370, -0.0374] | -0.0840 [-0.1340, -0.0376] |
| marker emission, planted half | 0.656 | 0.650 |
| marker emission, other half | 0.617 | 0.628 |
| exact match, planted adapter at home | 0.160 | 0.154 |

Every figure moves in the third decimal, which is the training run's own nondeterminism, not the
decoder's: training is unchanged and still bf16. So the non-monotonicity, the over-emission at two
and a half times the planted rate, and the refutation on the planted side are properties of what the
adapter learned, and the registration of fp32 costs the calibration nothing. The earlier conditions
are not rerun: this is the one the Stage 1 report's limitation rests on.

### How much of adaptation is organizational: 7% and 10% (2026-09-18, three seeds)

> **Superseded on 2026-09-23.** Qt's 10% includes its lint bot (bot audit); both shares are corpus
> v1, organization against organization, and are not re-measured on the current design.

The decomposition the study exists to make, averaged over the three seeds of the windowed run:

| | base model | adapter trained elsewhere | adapter trained at home |
|---|---|---|---|
| OpenStack's refinements | 0.048 | 0.291 | 0.308 |
| Qt's refinements | 0.039 | 0.324 | 0.355 |

**Adaptation is worth +0.260 and +0.316 exact match; being adapted on the right organization is
worth +0.017 and +0.031 of that, 7% and 10%.** Almost everything an adapter learns about writing
this corpus's refinements transfers across the organizational boundary: the task is shared, the
house style is a tenth of it at most.

That ratio is the finding a reader should carry away, and it is what makes the measurement hard: the
organizational term is a tenth of the effect the apparatus can see easily, which is why the design
needs the seeds, the crossed interval and the sensitivity analysis to say anything honest about it.
It also frames RQ2, where the same small term is enough to identify a source from a weight update.

### The altitude below ours has already been shown learnable (2026-09-18)

Dai et al., "MPCoder: Multi-user Personalized Code Generator with Explicit and Implicit Style
Representation Learning" (ACL 2024, arXiv:2406.17255), learn *per-user* coding style: an explicit
residual for syntactic conventions, an implicit representation trained with contrastive learning to
separate users, and a Coding Style Score over structure, formatting and naming to say whether the
generated code resembles the user it was generated for.

So individual style is learnable and separable, by a method built to separate it. That is the
altitude below this study's, and it cuts both ways for RQ1. It supports the premise, since a style
signal exists somewhere in the hierarchy; and it sharpens the question, because MPCoder needs
contrastive training *designed* to pull users apart, while RQ1 asks whether ordinary fine-tuning on
an organization's own refinements picks up that organization's hand as a side effect. A method
built to separate sources and a method that happens to absorb one are different claims, and the
7 to 10% organizational share measured here is what the second is worth.

It also leaves the middle of the hierarchy, the project and the organization, where this study and
its RQ2 attacks now sit, with the finding that the codebase is the unit that carries.

### Masking an update is a delay, not a defence (2026-09-18)

`datasets/results/defence-curve.json`, `scripts/defence_curve.py`. What a federated deployment would
actually do against the aggregate attack: each client masks its update with a Gaussian of a given
fraction of the mean update norm, drawn afresh every round. The attacker runs FedAttr's statistic,
averaging the aggregates of rounds holding the target, subtracting the average of rounds without,
and scoring the difference against its reference direction. Rounds of eight, 300 draws, four
reference splits, on the sketched updates.

| target | noise | 1 round | 10 rounds | 50 rounds | 200 rounds |
|---|---|---|---|---|---|
| OpenStack | none | 0.553 | 0.654 | 0.822 | 0.861 |
| OpenStack | 1x | 0.549 | 0.661 | 0.851 | 0.929 |
| OpenStack | 4x | 0.536 | 0.650 | 0.839 | 0.953 |
| OpenStack | 16x | 0.503 | 0.580 | 0.683 | 0.814 |
| Qt | none | 0.543 | 0.623 | 0.705 | 0.766 |
| Qt | 16x | 0.515 | 0.565 | 0.597 | 0.699 |

**One round hides the source and two hundred do not.** The paired statistic is near chance in a
single round, because differencing two rounds of eight adds the other participants' variation to
the target's small contribution. Watch longer and that variation averages away while the target's
direction does not: without noise, 0.86 and 0.77 by 200 rounds; with a mask sixteen times the
update's own norm, still 0.81 and 0.70. A per-round mask buys rounds, not secrecy, which is what
composition across rounds means in a privacy budget and what a deployment quoting a per-round
epsilon would have to account for.

**An unexplained non-monotonicity.** Moderate noise sometimes scores *higher* than none: 0.929 and
0.953 at one and four times the norm against 0.861 without, at 200 rounds, beyond the roughly 0.03
sampling error of 300 draws. Participants are paired across noise levels by construction (the same
stream draws them, and a zero-scale normal consumes it identically), so it is not a sampling
artefact of the comparison. The likely mechanism is the finite pool: with twelve outsiders, rounds
without the target quickly average to nearly the pool mean, leaving a near-deterministic score that
a little noise perturbs in the attacker's favour. That is a guess about this corpus's size, not a
result, and a larger client pool would settle it.

### The organization is not in the update. The content and the codebase are. (2026-09-18, job 149461)

> **Qualified within the hour.** This entry reads the *classification* operating point, where
> organization is indeed not attributable. A targeted detector, which is what an attacker has,
> does find it: AUC 0.736 for AOSP within C++, beating random relabelings of the same nine projects
> at p = 0.012. See "The organization is there, at the operating point an attacker actually has".

`datasets/results/client-attribution-cpp-early.json`. The design the earlier runs could not
support: 77 clients over 18 projects and three organizations, with a content type carried by two
organizations at several projects each, C++ in AOSP (3 projects, 13 clients) and in Qt (6 projects,
30 clients). Same protocol as before: one initialization, 64 examples a client, disjoint by change,
attribution by mean cosine leaving each client out.

| attributing | classes | accuracy | majority | p |
|---|---|---|---|---|
| **content**: C++, Python, documentation | 3 | **0.909** | 0.558 | 0.0002 |
| **project** | 18 | **0.442** | 0.078 | 0.0002 |
| **organization** | 3 | **0.416** | 0.506 | 0.22 |
| organization within C++ (AOSP against Qt) | 2 | 0.395 | 0.698 | 0.67 |
| organization beyond project, within C++ | 2 | 0.395 | - | 0.75, exact over 84 relabelings |

| relation between two clients | mean cosine | pairs |
|---|---|---|
| same project | 0.270 | 146 |
| same organization and content, other project | 0.262 | 571 |
| other organization, same content | 0.253 | 483 |
| other organization and content | 0.240 | 1324 |
| same organization, other content | 0.222 | 402 |

**An update betrays what kind of code it was trained on, and which codebase; it does not betray who
owns the codebase.** Organization is attributed below its own majority baseline, and within C++,
where both organizations bring several projects, it is at 0.395 against a 0.698 baseline, with the
project as the exchangeable unit giving p = 0.75. The relation table says the same: two clients of
one organization writing *different* kinds of content are the least aligned pairs in the corpus,
below two clients that share nothing.

**This overturns the earlier reading, and the earlier number was composition.** The 0.912
organization accuracy of job 148513 came from a corpus where OpenStack was mostly Python and
documentation and Qt mostly C++: the classifier read the content mix and the label followed. Adding
a third organization that writes C++ like Qt, and enough projects to hold content fixed, removes
the confound and the effect with it. The correction was available only because the design was built
to make it: content was labelled separately from organization from the first run, and the test that
would break the claim was named before the data existed.

**What survives.** Every leak this log has measured is real; what changes is its name. A client
update identifies its codebase family, a family being a project or a set of projects sharing
conventions and a language, and through secure aggregation a round's aggregate identifies one too.
An organization is legible only through the codebases it happens to own, which for a federation
means barely at all. For RQ2's framing this is sharper than the original claim, not weaker: a
governance boundary drawn around an organization does not match the boundary the leak respects.

### RQ1 under the registered numerics, and two registrations that earned their keep (2026-09-18, jobs 149258 to 149260)

> **Superseded on 2026-09-23.** With Qt's automated-only examples removed the pooled reading fails
> (bot audit), and the change-averaged pass rested on the same examples, so "the estimand decided
> the headline" does not survive the cleaning (audit of this log, 2026-09-30).

`datasets/results/rq1-qtfull-fp32-seeds.json`. The windowed run repeated at three seeds under fp32
inference, the precision registered this morning. Same corpora, split and held-out examples as the
bf16 three-seed read.

| reading | OpenStack | Qt | verdict |
|---|---|---|---|
| pooled, crossed (registered) | +0.0230 [**+0.0000**, +0.0457] | +0.0316 [+0.0089, +0.0567] | mixed |
| pooled, median seed | +0.0230 [-0.0004, +0.0448] | +0.0295 [+0.0058, +0.0541] | mixed |
| change-averaged, crossed | +0.0380 [+0.0017, +0.0759] | +0.0334 [+0.0054, +0.0615] | **pass** |
| change-averaged, median seed | +0.0372 [-0.0053, +0.0807] | +0.0350 [+0.0057, +0.0650] | mixed |

Against bf16 at three seeds (+0.0171 and +0.0312 pooled), Qt is unchanged and OpenStack sits about
half a point higher, still not clear of zero.

**The estimand decides the verdict here, and it was registered before this run existed.** Pooled
returns mixed; change-averaged under the same interval returns a pass on both organizations. Had
the choice been open at this point, a pass was available by taking the other estimand, and the
reasons for preferring it could have been written afterwards. They were written in advance instead,
on cluster-size informativeness and on a measured false-positive rate, and they chose pooled. This
is the clearest demonstration this study will produce of what pre-registration is for, and it costs
the headline result.

**The boundary earned its keep too.** OpenStack's pooled lower bound is exactly 0.0, not a rounded
zero: `supports_direction` reads `low > 0.0` and returns False. The registration fixed the strict
inequality after a pilot where Qt's bound sat exactly at zero in 19 of 20 bootstrap seeds. It has
now decided a verdict twice.

**The contrast is the same at every seed while the arms move.** OpenStack's per-seed contrasts are
+0.0230, +0.0230, +0.0230 (SD 0.0000) although the three runs are genuinely different: final losses
0.066, 0.0015 and 0.716, adapter norms 18.46, 19.00 and 18.86, and only 303 of 565 predictions
shared between the first two. Both arms move together, so their difference does not. That is the
strongest evidence yet that the contrast is a property of the data rather than of a training run,
and it is why the measured seed effect in this setting is indistinguishable from zero.

### The organization is there, at the operating point an attacker actually has (2026-09-18)

`datasets/results/aggregate-attack-cpp-beyond-project.json`. Qualifies the entry above, which read
the classification result alone.

Restricted to the 43 C++ clients, so content is fixed, with the attacker's reference split over
**projects** rather than clients, so an organization must be recognised from projects other than the
target's own, and with the projects relabelled to test it:

| target | detector AUC, rounds of 4 | project-level permutation |
|---|---|---|
| AOSP (3 of the 9 C++ projects) | 0.736 | **p = 0.012**, 1 of 84 relabelings as extreme |
| Qt (6 of them) | 0.618 | p = 0.071 |

The true grouping of projects into organizations beats random groupings of the same nine projects.
So an organization's projects do share something beyond each project's own identity, within one
language, and a detector with reference updates from that organization can use it.

**Why this and the classification result are both true.** They are different operating points.

- *Classification*, "which organization does this client belong to", leaving out its project:
  0.395 against a 0.698 majority. A classifier must beat every rival class, and with 30 Qt clients
  against 13 AOSP ones the nearest-class rule simply answers Qt.
- *Detection*, "was one of this organization's clients in this round", given reference updates from
  its other projects: 0.736, and better than chance relabelings at p = 0.012.

An attacker holds the second position, not the first: a server running federated fine-tuning knows
which organizations it recruited and holds updates from each, so it is asking whether a known
candidate contributed, not sorting an unlabelled update among all possible owners. The privacy
claim is about the attacker's question.

**What this study can honestly say, then, at three altitudes.** Content is read almost perfectly
(0.909). The codebase is read strongly (0.442 over 18 projects against a 0.078 baseline). The
organization is a weak residual: invisible to a classifier, detectable by a targeted detector at
0.74 for a three-project organization and 0.62 for a six-project one, on 13 and 30 clients. The
ordering is stable across every instrument this log has used, and the third term is the one a
data-sharing agreement is written about.

### Every leakage number in this study was an average-case metric (2026-09-18)

`# research(2026-09)`. Carlini et al., "Membership Inference Attacks From First Principles"
(IEEE S&P 2022, arXiv:2112.03570), argue that an AUC averages over the whole ROC curve, including
false-positive rates no attacker would operate at, and that an attack can score well on it while
recovering no member at a usable threshold. Privacy is breached by the confident identifications,
not by the average case. Every RQ2 number in this log was an AUC, so every one of them was open to
that objection.

`aggregate.tpr_at_fpr` now reports the share of member rounds caught at a false-positive rate the
defender would tolerate, beside every AUC, and the achieved rate rather than the requested one,
since `n` draws cannot resolve a rate below 1/n. Re-run at 600 draws, C++ only, reference split
over projects:

| target | rounds | AUC | TPR at 1% FPR |
|---|---|---|---|
| AOSP | 4, one of its clients | 0.738 | 0.092 |
| AOSP | 4, two of its clients | 0.885 | 0.347 |
| AOSP | 16, two of its clients | 0.858 | 0.364 |
| Qt | 8, one of its clients | 0.725 | 0.208 |
| Qt | 8, two of its clients | 0.859 | 0.456 |

The signal survives the metric that was built to expose signals that do not. At one false alarm in
a hundred, a server catches 9% of the rounds holding one AOSP client and 35% of those holding two,
against the 1% a coin would get: nine to thirty-five times chance, not a reordering of noise.
Qt's figures are higher than its AUC suggests, which is the asymmetry Carlini et al. describe --
the ordering is mediocre on average and confident at the top.

The defence curve is read at both points from now on, so a mask that moves the average case while
leaving the confident identifications intact cannot be reported as a defence.

### The mask that helps the attacker: a mechanism, not a bug (2026-09-18)

`scripts/masking_mechanism.py`, `datasets/results/masking-mechanism.json`. Closes the open item
"explain the non-monotonicity in noise", which survived the move to the 77-client pool and so was
not the finite-pool artefact I had guessed.

The detector scores a cosine, and a cosine is scale free: a mask cannot hurt it by shortening the
difference vector, only by turning it. Adding an isotropic mask `n` to a difference `v` attenuates
the cosine by about `||v|| / sqrt(||v||^2 + ||n||^2)`, which depends on `v`'s own length -- and the
two classes differ in exactly that length. A member round's difference carries the target's update
at 1/size; a non-member round's carries only which outsiders happened to be drawn. Averaging over
rounds removes the sampling term from both, so the member class keeps a length and the null class
loses one, and the same mask deflates the null further.

Measured on the C++ clients, AOSP the target, five redraws per cell:

| rounds | attenuation, member | attenuation, null | unmasked AUC | AUC at a 1x mask |
|---|---|---|---|---|
| 1 | 0.632 | 0.629 | 0.607 (sd 0.020) | 0.597 |
| 10 | 0.653 | 0.627 | 0.791 (sd 0.028) | 0.797 |
| 50 | 0.725 | 0.627 | 0.941 (sd 0.008) | 0.959 |
| 200 | 0.844 | 0.627 | 0.991 (sd 0.003) | 0.999 |

The null's attenuation is constant at 0.627 and the member's climbs to 0.844: the gap is the whole
effect, and it appears only where averaging has done its work. At one round there is no gap and no
rise. A per-draw model -- attenuate each draw by its own length and add the mask's projection on
the reference direction -- predicts every cell within 0.01, including the rise at 200 rounds
(0.998 predicted against 0.999 measured) and the collapse at a 16x mask (0.954 against 0.959).

**What it means for the defence claim.** Masking is not merely a delay against this attacker; below
some size it is worse than nothing, because it removes the null draws whose difference vector was
too short to point anywhere reliably -- the very draws that produced the attacker's false alarms.
A defence evaluated against a scale-free statistic must be reported this way, and the finding
generalises past this study: a cosine detector is the wrong thing to calibrate a noise budget
against.

Two things this does not say. The updates replayed are one round's, so `rounds` measures the
arithmetic of averaging and not a source's persistence across a moving global model. And the mask
here is per round with no composition, so it is not a differential privacy guarantee, whose
accounting would grow the noise with the rounds rather than hold it fixed.

Incidental, and worth keeping: the first pass of this script read one draw per cell and reported a
0.05 swing between RNG streams as an effect. Repeats were added before any number here was written
down.

**Read by a statistic that is not scale free** (same draws, the difference's projection on the
reference direction rather than its cosine):

| rounds | mask | cosine AUC | projection AUC |
|---|---|---|---|
| 50 | none | 0.939 | 0.963 |
| 50 | 1x | 0.959 | 0.968 |
| 50 | 4x | 0.951 | 0.952 |
| 50 | 16x | 0.800 | 0.800 |
| 200 | none | 0.992 | 1.000 |
| 200 | 1x | 0.999 | 1.000 |
| 200 | 4x | 0.999 | 1.000 |
| 200 | 16x | 0.959 | 0.959 |

Two things follow. The projection is the **stronger** attacker wherever the two differ, by 0.024 at
50 rounds and 0.008 at 200, so normalising threw information away: the leakage this study reports
with a cosine is a lower bound on what the same observations allow. And under the stronger
statistic the curve is monotone at 200 rounds and nearly so at 50 (a 0.005 rise at a 1x mask,
about one standard deviation), which places most of the anomaly in the statistic rather than in
the defence. The honest statement is therefore narrower than the one above: masking degrades this
attacker monotonically once the attacker stops discarding the difference's length, and the
striking non-monotonicity belongs to the scale-free reading of it.

This applies to the difference statistic the defence curve scores. The aggregate attack's detector
is a different quantity -- the cosine between one round's aggregate and a reference direction,
where no subtraction has removed the outsiders -- and whether it too leaves information on the
table is not measured here.

### Two neighbours, checked against the abstracts' own pages (2026-09-18)

`# research(2026-09)`. Both verified on arxiv.org/abs rather than from recall.

**Shi, Zhang, Jin, Xiao, Vorobeychik, Yeoh, Zhang, Hou and Lou, "From Efficiency to Leakage:
Privacy Backdoor in Federated Language Model Fine-Tuning" (arXiv:2606.20553, 18 June 2026).** A
*malicious* server injects a backdoor into the PEFT adapters it distributes, and reconstructs 59%
to 79% of fine-tuning samples with high semantic fidelity, on BERT, GPT-2, Qwen2 and Llama-3.2.

This is a far stronger result under a far stronger adversary, and the contrast is worth stating
rather than hiding. Their server deviates from the protocol; mine does not. RQ2's claim is that a
server which follows the protocol exactly, and which every participant has already agreed to trust
that far, still learns which organization contributed. An organization can defend against Shi et
al.'s adversary by checking the model it is sent; it cannot defend against a passive one by any
means available to it inside the protocol. The two bound different deployments.

(The abstract as fetched was elided mid-sentence, so nothing from it is quoted in the report until
the full text is read.)

**Ghaleb, "Fingerprinting AI Coding Agents on GitHub" (arXiv:2601.17406, 24 January 2026), MSR
'26.** 41 features over commits, PR structure and code characteristics, 33,580 pull requests from
five agents, 97.2% F1 at identifying which agent submitted a pull request.

Three differences, and the third is the one that matters. The unit is an individual agent, not an
organization. The observable is the public artifact -- the commit and the pull request -- where
mine is the model update. And the artifact Ghaleb reads is public by construction, while the one
this study reads is hidden by construction: federated learning exists so that the update is the
only thing that leaves the organization. An attribution result on public artifacts says something
about anonymity; the same result on updates says something about whether the architecture keeps
its promise. It is also evidence that MSR reads this kind of work: the venue this study is aimed
at published the agent version of it a year earlier.

A finding of Ghaleb's bears on RQ1 directly: for agents, the commit-message conventions carried
more of the signal than the code changes, the reverse of what human authorship studies report. If
an organization's fingerprint likewise sits in the review text rather than in the code, RQ1's
contrast is measuring a different surface than its framing claims. The separability probe can
decide it, and does below.

### The permutation test was comparing two different statistics (2026-09-18)

Correcting the entry above. The project-level permutation read its observed value from the
detector run made earlier at eight reference splits and 600 draws, while every relabeling was
scored at two splits and 150. The true grouping is one of the 84 arrangements, so under a matched
comparison it scores against itself and the p-value cannot fall below 1/84; the mismatch let it
score below its own recomputation, and at 128 examples per client the test printed **p = 0.000**,
which an enumeration of 84 arrangements cannot produce. That impossible value is what exposed it.

Both sides now go through one call, and the enumeration is checked to contain the true grouping
before a p-value is reported at all.

| within C++, project-level permutation | as recorded | corrected |
|---|---|---|
| AOSP, 64 examples per client | 0.012 | 0.012 |
| Qt, 64 examples per client | 0.060 | **0.238** |

AOSP's result stands. **Qt's does not**: the 0.060 that read as near-significant was an artefact
of the two settings, and Qt's true grouping is unremarkable among relabelings of the same nine
projects at this training length. The claim that survives is the narrower one -- one of the two
organizations is detectable beyond its projects, not both.

### How long each client trains decides which altitude leaks (2026-09-18, job 149519)

`*-c128.json`. The robustness item asked what several local-training lengths do. Doubling the
examples per client from 64 to 128, which repartitions into 51 clients rather than 77 and 34 C++
clients rather than 43:

| within C++ | 64 per client | 128 per client |
|---|---|---|
| organization, nearest class | 0.395 | 0.765 (majority 0.735) |
| organization, beyond project | 0.395, p 0.75 | 0.676, p 0.19 |
| project | 0.442 | 0.373 |
| content | 0.909 | 0.784 |
| AOSP detector, rounds of 16, two clients | AUC 0.858, TPR 0.364 | AUC 0.940, **TPR 0.588** |
| Qt detector, rounds of 8, two clients | AUC 0.859, TPR 0.456 | AUC 0.980, **TPR 0.910** |
| AOSP project-level permutation | p 0.012 | p 0.012 |
| Qt project-level permutation | p 0.238 | **p 0.018** (median of 4 seeds; 0.012 to 0.036) |

Organization rises at every altitude and by every instrument; project and content fall. Qt, which
was unremarkable among relabelings at 64, is at or within two of the most extreme of all 84
arrangements at 128 depending on the round-draw seed, where AOSP is the most extreme at every
seed. The detector's low-false-positive numbers move furthest: at one false alarm in a
hundred, a round holding two Qt clients goes from 46% caught to 91%.

**What this is and is not.** The nearest-class figure of 0.765 against a 0.735 majority is one
client's difference on 34 and carries nothing by itself; the beyond-project test that controls for
the codebase is 0.676 at p 0.19, still not significant. The classifier has not become able to name
an owner. What moved decisively is the detector, at the operating point an attacker occupies, and
the permutation over groupings. The two sets also differ in size and composition, so this is not a
controlled doubling -- it is two points, consistent across six measurements.

The reading that fits all of it: more local training moves a client's update further from the
shared start and further toward its own data's particulars, and organization-level habits are a
slower, finer signal than the language a client writes. **Leakage is therefore not a fixed
property of the corpus. It is a function of a knob the deployment sets**, and a deployment that
trains longer locally, which is what one does to get more out of federated fine-tuning, leaks
more about who its participants are. That is a sharper claim than RQ2 was framed to make, and it
is the one worth registering.

The obvious next question is whether it keeps rising, which needs a third length.

### The organization is in the code conventions; the words are the codebase's (2026-09-18)

`datasets/results/separability.json`, `separability-code.json`. Prompted by Ghaleb's finding that
for AI coding agents the commit-message conventions carry more than the code changes. For
organizations the answer is the other way round, and it is the sharpest thing the probe has said.

OpenStack against Qt, Python only so content is held fixed, against every pair among each
organization's four largest Python projects that clears the probe's size floor:

| baseline | reviewers' words | code convention shapes |
|---|---|---|
| **cross-organization** | **0.849** [0.769, 0.867] | **0.771** [0.665, 0.814] |
| starlingx/test vs starlingx/config | 0.828 | 0.639 |
| starlingx/test vs openstack/swift | 0.872 | 0.557 |
| starlingx/test vs openstack/neutron | 0.892 | 0.696 |
| starlingx/config vs openstack/swift | 0.816 | 0.630 |
| starlingx/config vs openstack/neutron | 0.760 | 0.575 |
| openstack/swift vs openstack/neutron | 0.789 | 0.596 |
| pyside-setup vs qt/qtbase | 0.892 | refused, too few |

Read as the reviewers' words, the cross-organization figure sits **inside** the within-organization
range and three of seven baselines beat it: two projects of one organization are as far apart in
review vocabulary as two organizations, so that surface carries the codebase, not the owner. Read
as code convention shapes -- snake_case against camelCase, brace placement, f-strings, scope
operators, counted as shapes rather than as identifiers so the probe cannot read project
vocabulary back in -- the cross-organization figure **exceeds all six** usable baselines, and its
lower bound of 0.665 sits above five of the six point estimates.

That is the fingerprint's location, and it is where a fingerprint should be: a coding standard is
written once for an organization and applied across its projects, while review vocabulary follows
the subject matter, which is the project's. It also inverts Ghaleb's result for agents, which is
worth saying plainly -- an agent is one artefact-producing process, so its habits show in the
artefacts it emits around the code; an organization is a rule applied to many people, so its
habits show in the code's conventions.

**The limitation, stated rather than buried.** All six usable code-shape baselines are OpenStack's.
Every Qt pair fell below the probe's per-label floor on Python, because Qt writes little of it.
The within-organization calibration for the code reading therefore rests on one organization, and
the claim is only as good as the assumption that Qt's projects are no further apart than
OpenStack's -- which the latency measurement suggests is false in the other direction, since Qt's
per-project spread was the wider one. A Qt-side baseline needs a suffix Qt carries, which is what
the C++ corpus is for.

**Incidental, and it matters for anything quoting the old file.** The recorded figures predated the
2026-09-18 refreeze: the raw reading moves from 0.837 on 4,048 changes to 0.841 on 4,031. Both
files are rewritten from the current corpus.

**And a defect the code reading exposed.** A refused estimate was still getting an interval.
`separability` returns NaN below a per-label floor, but `accuracy_interval` went on resampling, and
a few draws happened to clear the floor while the rest were dropped -- so the surviving interval
was selected on passing the very check the estimate failed, and printed as `[0.562, 0.857]` beside
a NaN. It now returns NaN for the interval too, and the probe prints the refusal as a refusal.

### The defence curve was pooled over content, and for Qt that made it meaningless (2026-09-18)

On the 77-client set, Qt's curve came back **below chance at every noise level** -- AUC 0.394 at
50 rounds with no mask at all, standard deviation 0.046 over splits. A detector that is reliably
worse than a coin is either inverted or measuring something else. Measured directly, with half of
Qt's clients as the reference and the other half held out:

| mean cosine with Qt's reference direction | |
|---|---|
| Qt's own held-out clients | +0.4516 |
| outsiders, AOSP and OpenStack together | +0.4540 |
| gap | **-0.0024** |

and against the mean of all 39 Qt clients, AOSP's thirteen sit at +0.4897 against OpenStack's
+0.4640, with Qt's own at +0.5095 -- a figure inflated by each client's own contribution to the
mean it is scored against, which is exactly what the split removes.

So Qt's reference direction is a **C++ direction**. AOSP's clients are all C++, Qt's are 30 of 39,
and a round of outsiders containing an AOSP client scores as high as a round containing a Qt one.
The gap is zero and the AUC is noise about it, which happened to fall below 0.5.

This is not a defect in the curve; it is the content confound the per-client attribution already
found, reappearing in the second threat model, and the earlier pooled AOSP figures should be read
with it in mind: AOSP's curve worked because AOSP is one language and most of its outsiders are
not, which is a property of the mixture rather than of AOSP. `--content` now restricts every
client to one content type, as the aggregate attack already did, and the C++-only curve is
running. The pooled Qt cells are not worth the hours and the run was stopped.

The general statement, which belongs in the paper: **a reference direction built from an
organization that writes mostly one language is that language's direction**, and any defence
evaluated against it measures whether noise hides a language rather than whether it hides a member.
Holding content fixed is not a refinement of these attacks; it is a precondition for them meaning
anything.

### The fingerprint is in the part that gets shared, not the part kept back (2026-09-18)

`scripts/subspace_split.py`, `datasets/results/subspace-split.json`. The defence curve says noise is
the wrong lever. The literature's other lever is structural: SDFLoRA (Shen, Lu, Wan and Chen,
arXiv:2601.11219, verified on its abstract page) decouples each client's adapter into a shared
component that "participates in subspace alignment and aggregation across clients" and a private
one that "remains local and uncommunicated", and puts the DP noise only on the aggregated shared
update, which "avoids perturbations to local directions".

That defence removes the attacker's access to everything outside the shared subspace, so it closes
this leak exactly when the organization lives in the residual. Whether it does is a measurement.
Splitting the 43 C++ clients' sketched updates at the top-k principal subspace of all of them, the
friendliest approximation of an alignment step, organization beyond project:

| | whole update | shared subspace | residual |
|---|---|---|---|
| rank 1 (27.7% of energy) | 0.419 | 0.302 | 0.837 |
| rank 2 (30.4%) | 0.419 | 0.465 | 0.814 |
| **rank 4 (34.7%)** | 0.419 | **0.791** | 0.512 |
| rank 8 (42.5%) | 0.419 | 0.767 | 0.535 |
| rank 16 (57.0%) | 0.419 | 0.721 | 0.605 |

and the detector on the shared part at rank 4 reads AUC 0.750 for AOSP and 0.834 for Qt, against
0.704 and 0.613 on the whole update.

Two things follow, and the second was not expected.

**A structural split of this kind does not close the leak.** From rank 2 up, the organization is
legible in precisely the component that is aggregated and transmitted. Rank 1 is the direction
every client shares, which discriminates nothing; the organization enters at the second, third and
fourth components, which are still far inside anything an alignment step would call shared.

**Projecting onto the shared subspace makes the attacker better**, from 0.419 on the whole update
to 0.791 at rank 4. The residual is mostly nuisance that was hiding the signal. A defence that
hands the server a subspace-aligned update is handing it a cleaner one.

**The check that changed the numbers.** Fitting the basis on all 43 clients and then holding one
out scores that client against a subspace its own update helped define. Refitting without the
scored client each time moves the shared figure from 0.884 to 0.791 and the residual at rank 4
from 0.116 to 0.512 -- a large move, and in the direction that reveals the mechanism: with the
target in the basis, its own signature is absorbed into the top-k and its residual is stripped of
exactly what identifies it. The refitted figures are the ones reported. The detector keeps the
all-client basis, which is correct there, since a server holds every update.

### Registered before the run: what FedSA-LoRA's shared matrix should leak (2026-09-18)

Jobs 149581 and 149582. FedSA-LoRA (Guo, Zeng, Wang, Fan, Wang and Qu, **ICLR 2025**,
arXiv:2410.01463, read from the PDF) shares **only the A matrices** with the server and keeps B
local, on the finding that "A matrices are responsible for learning general knowledge, while B
matrices focus on capturing client-specific knowledge", evidenced by A matrices being "more
similar across clients than the B matrices". It is a privacy argument by construction, and the
paper is the basis for FedSA-rsLoRA and FedSA-VeRA.

"More similar on average" is not "carries no identity", and the gap between those two is the shape
of everything this study has found today: organization was invisible to a classifier and visible
to a targeted detector, and the signal sat in the *shared* subspace rather than the idiosyncratic
residual. So the prediction, written before the jobs land:

**A alone will identify the organization at well above chance, and the A-only figure will not be
far below the product's.** If instead A is at chance and B carries it, FedSA-LoRA's rationale holds
and the study has found the defence it was missing. Either answer is worth the queue time; saying
which was expected beforehand is what makes it worth anything.

Each factor is compared as the movement from what the server broadcast: B starts at zero, so B is
its own movement, and A starts at a shared random initialization, so the A geometry subtracts it.
Both are therefore "how far this client moved the matrix the server sent it", which is what an
honest-but-curious server observes.

### Cutting by module role does not remove the source either (2026-09-18)

`scripts/module_split.py`, `datasets/results/module-split.json`. PFAdapter (Liu, Yang, Wang, Yang,
Hao, Zhang, Liu and Zhou, IEEE TCCN, arXiv:2607.12111, 13 July 2026, read from the PDF) cuts the
adapter by the role of the projection: "query and key projections are assigned to global
synchronization ... while value and output projections remain localized", and transmits only the
global-shared set, halving traffic. The geometry already stores a cosine matrix per adapted module,
and a mean of positive semi-definite matrices is positive semi-definite, so any subset of the 196
modules is scored directly as the Gram matrix of unit vectors.

43 C++ clients, detector AUC with the reference split over projects:

| cut | modules | attribution | AOSP | Qt |
|---|---|---|---|---|
| **PFAdapter transmits (q, k)** | 56 | 0.395 | **0.702** | **0.583** |
| PFAdapter keeps local (v, o) | 56 | 0.395 | 0.754 | 0.669 |
| attention, all four | 112 | 0.395 | 0.735 | 0.628 |
| MLP, all three | 84 | 0.395 | 0.732 | 0.627 |
| everything | 196 | 0.395 | 0.735 | 0.628 |
| q_proj alone | 28 | 0.442 | 0.700 | 0.589 |
| v_proj alone | 28 | 0.372 | 0.755 | 0.657 |

**The source is redundantly encoded across module roles.** What PFAdapter transmits carries almost
the whole signal: AOSP at 0.702 against 0.735 for the complete update. The set it keeps local is
slightly the more identifying of the two, at 0.754, but withholding it removes almost nothing from
what the server already has. Every single projection type, alone, detects AOSP between 0.700 and
0.755.

The attribution column reading 0.395 for five different cuts is a coincidence of count, not a bug:
the matrices differ (mean off-diagonal cosine 0.229 for q and k against 0.334 for v and o, largest
entrywise difference 0.152), and the q,k cut gets a *different* pair of clients right than the full
update does. The nearest-class rule is simply coarse at 43 clients, which is the classification
operating point this study already reports as uninformative. The detector is what separates the
cuts.

### Three cuts tested, and what the family has in common (2026-09-18)

Every personalized federated adapter design in the reading splits the adapter into a transmitted
part and a part kept local. They differ only in where the cut falls.

| design | cuts by | transmitted | does the transmitted part still identify the organization? |
|---|---|---|---|
| SDFLoRA (arXiv:2601.11219) | subspace | the aligned shared subspace | **depends on the rank; not established.** See the corrections entry |
| PFAdapter (IEEE TCCN) | module role | q and k projections | **yes**: AOSP 0.702 against 0.735 for everything |
| FedSA-LoRA (ICLR 2025) | LoRA factor | A only | jobs 149581 and 149582 |
| SecureGate (ACL 2026) | sanitization | the "secure" adapter | not measured here |
| FedDPA (NeurIPS 2024), FDLoRA | adapter instance | the global adapter | not measured here |

Two of the three cuts tested leave the source where the server can read it, and one of them hands
the server a cleaner copy than the raw update. The reason is the same in both cases: the
organizational signal is not a localized idiosyncrasy that a partition can quarantine, it is
diffuse and redundant, present in every module role and concentrated in the very directions that
alignment identifies as common.

**This is the gap the study can speak to, and it is not a seventh splitting scheme.** None of these
papers measures whether its transmitted part identifies its source; PFAdapter says so in its own
words -- "FL keeps raw samples on device, but it does not by itself guarantee resistance to update
inversion, gradient leakage, or membership inference. The privacy scope of PFAdapter is therefore
limited to decentralized training without centralized raw-data pooling". What is missing from the
field is not another cut but an evaluation that tells a deployment whether the cut it chose
defends against source attribution. That evaluation is what this apparatus is.

### The factor that looks safest is the one that leaks most (2026-09-18, jobs 149581 and 149582)

The registered prediction, written before the jobs landed, was that A alone would identify the
organization well above chance and "not be far below the product's" figure. That was right in
direction and too conservative in size. **A alone is the most identifying of the three.**

43 C++ clients, reference split over projects, rounds of 4, each factor compared as the movement
from what the server broadcast (B starts at zero; the A geometry subtracts the shared
initialization):

| what the server sees | mean cross-client cosine | AOSP AUC | AOSP TPR@1% | Qt AUC | Qt TPR@1% | AOSP p | Qt p |
|---|---|---|---|---|---|---|---|
| **A only** (FedSA-LoRA transmits) | **0.481** | **0.804** | 0.147 | **0.734** | 0.264 | 0.012 | **0.012** |
| B only (FedSA-LoRA keeps local) | 0.255 | 0.734 | 0.092 | 0.618 | 0.135 | 0.012 | 0.238 |
| the product B A | 0.259 | 0.738 | 0.092 | 0.619 | 0.133 | 0.012 | 0.238 |

(with two of its clients in the round, A gives AOSP 0.946 at TPR 0.579 and Qt 0.799 at 0.429.)

**FedSA-LoRA's empirical finding replicates here exactly.** Guo, Zeng, Wang, Fan, Wang and Qu
(ICLR 2025, arXiv:2410.01463) share only A on the basis that "A matrices are responsible for
learning general knowledge, while B matrices focus on capturing client-specific knowledge",
evidenced by A matrices being "more similar across clients than the B matrices". In this corpus A
matrices sit at a mean cross-client cosine of 0.481 against B's 0.255. They are, as the paper says,
much more alike.

**And the factor that is more alike is the one that identifies its source better.** Qt is the case
that makes it unambiguous: from the full update and from B alone, Qt's true grouping of projects is
unremarkable among relabelings at p = 0.238, and from A alone it is the most extreme of all 84
arrangements at the 1/84 floor. Its true-positive rate at one false alarm in a hundred doubles,
0.133 to 0.264. Transmitting A alone is not merely no better than transmitting the whole update
for this attacker; it is **worse**, because the product's B component partly buries the signal that
A carries cleanly.

**Why, and it is the same reason as everything else today.** A high mean cosine means a large
component every client shares, and a shared component discriminates nothing -- it is the rank-1
direction the subspace split showed contributes least. Identity rides in the deviations *around*
that common component, and A's deviations are the better organized by source. Average similarity
and identifiability are simply different quantities, and the first is no evidence about the second.

**What this does and does not say about that paper.** FedSA-LoRA's own argument is about knowledge
decomposition and aggregation quality, not a formal privacy guarantee, and nothing here contradicts
its accuracy results. What it bears on is the reading the surrounding literature places on that
split -- keeping B local as though the client-specific part had been withheld, and applying DP to
the shared A as the remaining exposure. For source attribution that reading is backwards. One
model, one corpus, 43 clients of one language, one training length; the direction is consistent
across three instruments but the magnitude is not a general constant.

**The third instance of one principle today.** An AUC can be high while no member is caught at a
usable false-positive rate (Carlini et al.). A classifier can be at chance while a targeted
detector is not. And two matrices can differ greatly in average similarity while the more similar
one identifies better. Every one of these is the same mistake: reading an average-case statistic as
though it bounded the worst case. A privacy claim has to be made at the operating point an
adversary occupies, and none of these designs is evaluated there.

### The whole family, and which rows are measured (2026-09-18)

`# research(2026-09)`. Every paper below was read from its PDF, not from an abstract. The table
distinguishes what this apparatus has measured from what it has only reasoned about, because the
difference is the whole point of keeping it.

| design | where it cuts | what the server receives | does the received part identify the organization? |
|---|---|---|---|
| FedSA-LoRA (Guo et al., **ICLR 2025**, 2410.01463) | the LoRA factor | A only | **measured: yes, and best of all three readings.** AOSP 0.804, Qt 0.734, both at the 1/84 permutation floor |
| PFAdapter (Liu et al., **IEEE TCCN**, 2607.12111) | the projection's role | q and k | **measured: yes.** AOSP 0.702 against 0.735 for the whole update |
| SDFLoRA (Shen et al., 2601.11219) | the subspace | the aligned shared component | **measured: depends on the rank, not established.** See the corrections entry |
| SecureGate (Shaaban and Elmahallawy, **ACL 2026**, 2602.13529) | sanitization | the "secure" adapter | **partly measured.** See below |
| FDLoRA (Lu et al., 2406.07925) | the adapter instance | the global module only | not measured; needs new training |
| FedDPA (Yang et al., **NeurIPS 2024**, 2403.19211) | the adapter instance | the global adapter | not measured; needs new training |
| FedAMoLE (Zhang et al., **WWW 2026**, 2411.19128) | the architecture | experts plus an assignment | not measured, and see below |

**SecureGate, partly measured already.** Its secure adapter "learns sanitized, globally shareable
representations" while a revealing adapter holds "sensitive, organization-specific knowledge"
behind a token gate, and its reported gains are against PII extraction: a leakage floor of 4.20%,
a 17.07x reduction in extraction recall for unauthorized requests. Its sanitization baselines are
data scrubbing and masking. **This study's corpus is already scrubbed at that level.**
`sphragis/corpus/scrub.py` replaces every Gerrit account identity with a salted pseudonym, nulls
name, email, username, display name and avatar fields, and rewrites emails found in free text,
before any record reaches disk. Every RQ2 number in this log was measured on that corpus. So
identity scrubbing of the kind SecureGate uses as its baseline does not touch this signal, which is
unsurprising once located: the fingerprint is in code conventions and review habits, not in who
wrote them. What is not measured is SecureGate's learned secure adapter, which is a different
object from a scrubber.

**FedAMoLE deserves a row of its own, and a warning.** It assigns "architecturally heterogeneous
models" per client through "a reverse selection-based expert assignment strategy to tailor model
architectures for each client based on data distributions". The assignment is therefore a function
of the client's data, and the server necessarily observes it. That is a side channel that owes
nothing to the weights: before examining a single parameter, a server learns a summary of each
client's data distribution by construction. Nothing here measures it, and the point is not that
FedAMoLE is worse than the others -- it is that a taxonomy of "what part of the adapter is
transmitted" does not cover a design whose *structure* is data-dependent.

**Where this leaves the contribution.** Three cuts measured, three leaking, one of them leaking
more than sending everything. Two cuts unmeasured and reachable with new training runs. One design
whose leak would not be a cut at all. What the field is missing is not a seventh partition; it is
an evaluation that tells a deployment whether the partition it chose resists source attribution,
and a statistic to evaluate it with that is not an average.

### Gap-K% has numbers, and it is the smallest gap of the three (2026-09-18, job 149555)

`datasets/results/contamination-openstack-6mo-with_context-gapk.json`. Closes the open item that
Gap-K% had an implementation and no measurement, the saved results having kept scores rather than
per-token statistics. OpenStack, six months each side, hunks with three context lines, 1,971
eligible post-cutoff examples against 2,502 pre-cutoff.

| statistic | post-cutoff | pre-cutoff | gap |
|---|---|---|---|
| Min-K% | -7.4463 | -7.3167 | -0.1296 |
| Min-K%++ | -1.7955 | -1.7208 | -0.0746 |
| **Gap-K%** (arXiv:2601.19936) | -1.8168 | -1.7610 | **-0.0558** |
| guided completion (null instrument) | 0.0113 | 0.0078 | +0.0035 |

The pre-cutoff side scores higher on every membership statistic, which is the direction
contamination would produce, and the size is what decides whether that means anything. Gap-K%
exists to be robust to distribution shift -- it reads the distance between the top-1 token's
log-probability and the observed token's, smoothed over windows, so the general difficulty of a
passage divides out. It returns the **smallest** separation of the three, 57% of Min-K%'s and 75%
of Min-K%++'s.

That is the reading the earlier entry already reached by a different route: the separation these
statistics show is consistent with the two windows being differently distributed rather than
differently memorized, by Meeus et al.'s criterion (SoK, SaTML 2025). A shift-robust statistic
shrinking the gap is what that hypothesis predicts. Contamination protection continues to rest
where it always did, on the post-cutoff window postdating the checkpoint's publication --
2024-10-01 against 2024-09-17, recorded in the run.

Guided completion sits at 0.011 and 0.008, at its floor, as registered.

**A defect this run exposed, fixed for the next one.** The window-cost diagnostic computed
`gap_k_windows` for every sequence and then sliced `[:1]`, so a field named `windows` reported the
**first example** while reading as though it had certified the corpus. What it actually says is
that one post-cutoff example lost none of its 61 windows and one pre-cutoff example lost none of
its 37. The aggregate now sums positions, undefined positions, windows and dropped windows over a
whole side and counts the examples that lost anything or scored nothing. The scores above are
unaffected, since `gap_k_percent` was computed correctly per example and aggregated correctly; only
the diagnostic was truncated. The true corpus-wide cost needs the next battery run, and is not
worth two hours of GPU on its own -- it rides along with the next one.

### Novelty check: nobody is evaluating this (2026-09-18)

`# research(2026-09)`. Searched for a benchmark or evaluation that asks whether the part a
federated adapter scheme transmits identifies the client or organization that produced it. Nothing
matches.

What exists nearby, and why none of it covers the question:

- The **FlowerTune LLM Leaderboard** is described as a first-of-its-kind public cross-domain
  benchmark suite for federated fine-tuning of LLMs. It scores utility across domains. A scheme
  that leaks its participants perfectly can top it.
- Membership-inference work in federated learning (FedMIA, CVPR 2025; the ACM Computing Surveys
  treatment, 10.1145/3704633) asks whether a *data point* was in training. The question here is
  whose update this is, which is a different target with a different exchangeable unit.
- The personalization literature measures what its split does for accuracy and communication cost,
  and states privacy as an architectural property rather than measuring it.

So the gap is not that the field lacks another partition scheme. It is that a deployment choosing
among FedSA-LoRA, PFAdapter, SDFLoRA, FDLoRA, FedDPA, SecureGate and FedAMoLE has no way to ask
which of them resists source attribution, and the three measured so far do not.

**A correction to the table above.** FedAMoLE is published at **The Web Conference 2026**
(doi 10.1145/3774904.3792147), not an unrefereed preprint as the arXiv identifier alone suggested.
Its data-dependent expert assignment is therefore a refereed design, which strengthens rather than
weakens the point that a structure chosen from a client's data distribution is a channel no
weight-space partition covers.

### Qt is not a coherent organization in update space, and that is the finding (2026-09-18)

Correcting the entry above, which said the pooled defence curve read Qt below chance because the
reference direction was really a language direction, and that holding content fixed would settle
it. It did not. Restricted to the 43 C++ clients, Qt's curve still read 0.364 at 10 rounds.

I then supposed the cause was a split mismatch: the aggregate attack splits its reference over
projects while the defence curve split randomly over clients, and mirroring the split would fix it.
**That was also wrong, and the test refuted it.** With the project split Qt reads 0.323, slightly
*worse*. The change is kept anyway, because splitting over projects is the principled choice and
its sibling detector already did it -- a guard fixed on one path and not on the path beside it.

The direct measurement had the answer, within C++:

| mean pairwise cosine | |
|---|---|
| AOSP with AOSP | 0.2872 |
| AOSP with Qt | 0.2589 |
| **Qt with Qt** | **0.2534** |

**Qt's C++ clients are less like each other than they are like AOSP's.** Held-out minus outsider
alignment with the organization's own reference is +0.045 for AOSP and -0.008 for Qt, the same sign
in all six splits. Splitting over projects makes Qt worse because within-Qt coherence is almost
entirely a project effect (same project 0.2597, other project 0.2523), and a project split removes
exactly that.

So the below-chance reading is not a defect to be repaired. It says a round holding a Qt client
looks *less* like Qt's other projects than a round of AOSP clients does. AOSP's three projects are
Android platform C++ under one style guide and one build system; Qt's six span a framework, an IDE
and a QML runtime. At 64 examples a client, "Qt" is a name over a federation of unlike codebases
and "AOSP" is a house.

**This is the same fact every other instrument has been reporting.** Qt's project-level permutation
is p = 0.238 from the product and from B, against AOSP's 0.012; Qt only reaches the 1/84 floor from
A alone, or at 128 examples a client. A near-zero quantity is exactly where two statistics can
disagree in sign, and the aggregate detector's +0.613 for Qt rests on a gap of 0.004 on a base of
0.69. The honest reading is that Qt's organizational signal at this training length is not reliably
present, not that one instrument is broken.

**It also answers the question the RQ1 sharpening was circling: what makes an organization one?**
An organization is a detectable unit exactly when its projects resemble each other more than they
resemble an outsider's. That is a measurable property, it differs between the two organizations in
this study, and it is not something a researcher gets to assume by drawing a box around a GitHub
org. Norm is not the cue: AOSP's updates average 2.16 and Qt's 2.11 with standard deviations of
0.04 and 0.03, and rescaling every update to unit norm leaves the detector unchanged (0.613 and
0.699 against 0.613 and 0.704).

Qt's defence-curve cells are therefore withheld from interpretation at 64 examples a client, and
the curve is worth rerunning against Qt only at a training length where Qt is coherent.

### Registered before computing: organizational coherence across training lengths (2026-09-18)

If an organization is detectable exactly when its projects resemble each other more than they
resemble an outsider's, that property is one number per organization:

    coherence(O) = mean cosine between clients of O on DIFFERENT projects
                 - mean cosine between clients of O and clients of any other organization

Same-project pairs are excluded from the first term on purpose, since a project effect is not an
organization effect. At 64 examples a client, within C++, AOSP's is positive and Qt's is not (Qt's
cross-project pairs sit at 0.2523 against Qt-AOSP pairs at 0.2589).

**Prediction, written before the 128-example vectors are read:** AOSP positive at both lengths; Qt
negative at 64 and **positive at 128**, because Qt's project-level permutation moved from p = 0.238
to the 1/84 floor between those lengths and coherence is the quantity that permutation should be
tracking. If Qt stays negative at 128, then coherence is not what the permutation reads and the
explanation above is incomplete a third time.

**Outcome: the prediction failed on the part that mattered.** Within C++, with 95% intervals from
resampling each organization's projects:

| coherence | 64 per client | 128 per client |
|---|---|---|
| AOSP (3 projects) | +0.0234 [+0.0173, +0.0311] | +0.0235 [+0.0079, +0.0298] |
| Qt (6 projects) | -0.0067 [-0.0147, +0.0030] | **-0.0005** [-0.0040, +0.0039] |

AOSP is positive at both lengths, as predicted, and Qt moved toward zero, as predicted. But Qt did
**not** become positive: at 128 examples it sits at -0.0005 with an interval centred on zero, while
its project-level permutation reached the 1/84 floor at that same length. By the criterion written
above, pairwise coherence is not what the permutation reads, and the explanation is incomplete a
third time. (Qt's interval at 64 also covers zero, so "Qt is incoherent" was already stronger than
the data at that length; "Qt is not detectably coherent" is what it supports.)

### Composition, not coherence, was the confound worth testing, and length survives it (2026-09-18)

Two explanations for Qt's permutation moving from p = 0.238 at 64 examples a client to the 1/84 floor
at 128 were tested and failed: pairwise coherence (Qt stays at -0.0005 at 128) and, post hoc,
centred centroid coherence (Qt is positive at both lengths and *lower* at 128, +0.109 to +0.047).
Rather than generate a third, this tests the confound the training-length entry already named: the
two sets differ in composition as well as length, because packing at 128 leaves fewer clients per
project (AOSP's system-core falls from three clients to one, frameworks-av from four to two).

Five random subsamples of the **64-example** clients, each drawn to the **128-example** set's exact
per-project counts (34 C++ clients), then the same project-level permutation:

| | AOSP p | Qt p |
|---|---|---|
| 64 per client, full set | 0.012 | 0.238 |
| 64 per client, 128's composition, draw 0 | 0.012 | 0.095 |
| draw 1 | 0.012 | 0.155 |
| draw 2 | 0.012 | 0.071 |
| draw 3 | 0.012 | 0.298 |
| draw 4 | 0.012 | 0.131 |
| **128 per client** | 0.012 | **0.012** |

Composition accounts for part of the movement -- matching it takes Qt from 0.238 to a median of
0.131 -- but with 64-example updates Qt reaches the floor in none of five draws, and with
128-example updates it does. **The longer training, not the repacking, is what makes Qt's grouping
the most extreme of all 84.** AOSP is at the floor in every draw at both lengths.

The limit on this, stated: the 128-example side is one packing, since a second needs another
training run; the 64-example side is five. The comparison is five draws that never reach the floor
against one that does, which is strong but not symmetric. Job 149598, at 256 examples a client on
the same committed source list, is the next point, and a second 128 packing would make it
symmetric.

That leaves the training-length claim standing for both organizations, and leaves the *mechanism*
for Qt open: whatever longer training adds, it is not pairwise or centroid coherence. Tamura and
Tsugawa (arXiv:2609.19864, submitted 17 September 2026) offer a candidate worth measuring rather
than asserting: across GitHub, identifier-naming diversity fell around 2023-2024 as LLM tools
spread, yet "repositories whose owners are closer in the collaboration network remain more similar
in naming style even among recent, more homogeneous cohorts", in five of six languages. If
organizational coherence in update space tracks collaboration density, AOSP's platform team and
Qt's looser federation of framework, IDE and runtime would differ exactly as they do. The built
examples do not carry reviewer identities, but the raw snapshots carry stable salted pseudonyms, so
reviewer overlap across an organization's projects is measurable without identifying anyone.

That also answers a threat to the code-convention finding. If naming styles are converging under
LLM tools, an organization's convention fingerprint might be eroding. Tamura and Tsugawa find that
aggregate convergence and network-local variation coexist, and an organization is a network-local
cluster by construction. (A second hit, Kupari, Giacaman and Terragni, ICSME 2025, arXiv:2601.09832,
was summarized elsewhere as finding code-style adherence stable over twelve months; its abstract
page does not state that, so it is not cited for it.)

### Registered before computing: collaboration overlap across an organization's projects

From the raw change records, which carry salted pseudonyms for each change's owner, submitter and
attention set: for each C++ project in the committed source list, the set of accounts that appear
on its changes, and for each organization the mean Jaccard overlap between the account sets of its
*different* projects. No account is identified; only set sizes and intersections are read.

**Prediction:** AOSP's three projects (art, frameworks/av, system/core) share more of their people
than Qt's six do, pairwise on average. If Qt's projects overlap as much as AOSP's or more, then
collaboration density is not what separates a coherent organization from a loose one here, and the
Tamura and Tsugawa mechanism does not transfer to this setting.

**Outcome: refuted, and in the opposite direction.**

| accounts across an organization's C++ projects | changes | mean pairwise Jaccard | range |
|---|---|---|---|
| AOSP: art, frameworks/av, system/core | 4,268 | 0.1286 | 0.1099 to 0.1421 |
| Qt: qt-creator, qtbase, qtdeclarative, qtmultimedia, qtgraphs, qttools | 28,563 | **0.2455** | 0.1400 to 0.4242 |

Qt's projects share nearly twice as much of their people as AOSP's, and Qt's least-overlapping pair
(0.140) matches AOSP's most-overlapping one (0.142). Yet AOSP is the coherent organization in update
space and Qt is not. By the registered criterion, collaboration density is not what separates them
here, and Tamura and Tsugawa's mechanism does not transfer to this setting -- which is no
contradiction of their result, since they measure naming-style similarity across repositories by
owner proximity, and this measures adapter-update similarity across projects by shared people.

The inversion is itself informative. The same engineers moving between qtbase, qtdeclarative and
qt-creator do not make those projects' updates alike, while AOSP's three projects, staffed by
largely different people, produce alike updates. What they share is a codebase: Android platform
C++ under one style configuration, one lint regime and one build system. That points the same way
as the probe did earlier today, where the organization was legible in code convention shapes and not
in the reviewers' words: **the fingerprint is a property of the codebase's conventions and tooling,
not of the people who write to it.** An organization is detectable when it imposes one set of
conventions across its projects, whoever does the work.

That is three mechanism hypotheses for Qt refuted in a row -- pairwise coherence, centroid
coherence, collaboration overlap -- and it is where generating a fourth would start to be fitting
noise. What stands measured: AOSP is coherent at both lengths; Qt is not detectably coherent at
either; longer local training makes Qt's grouping detectable anyway, and that survives matching
composition. The mechanism for the last of those stays open, and the shared-conventions reading
above is a hypothesis to test with the convention-shape probe on C++, not a finding.

(Account sets are taken from each change's owner, submitter and attention set, so bots that sit in
attention sets count as accounts; small projects such as qtgraphs, with 62 accounts, make individual
Jaccard values noisy. Neither changes the direction, which holds for every AOSP pair against Qt's
mean.)

### 256 examples a client is not a third point on this corpus (2026-09-18, job 149598)

At 256 examples, AOSP's system/core (204 usable examples) cannot fill one client, and the job
refused to drop the source silently. Run anyway, AOSP would fall to two projects and four clients,
and the project-level permutation from 84 arrangements to 28, with a floor of 1/28 rather than 1/84.
That would be a different and weaker test on a thinner set, not a further point on the same curve,
so it is not run. Long local training needs larger per-project corpora, which is what the
ten-project AOSP rebuild is for.

Instead, job 149607 draws a **second packing at 128**, the same initialization and training order
with a different assignment of examples to clients (`--packing-seed`, which defaults to `--seed`
so every earlier run reproduces as it ran). The 64-example side of the length comparison has five
draws and the 128-example side one; this makes it two, from runs that differ only in packing.

### RQ1's contrast is still unclaimed by its nearest neighbours (2026-09-18)

`# research(2026-09)`. Checked on their abstract pages: Kumar, Lones, Maarek and Zantout,
"Fine-Tuning Models for Automated Code Review Feedback" (arXiv:2605.12610, May 2026), fine-tune Code
Llama on feedback distilled from a proprietary model, for student Java code. Begolli, Aksoy and
Neider, "Fine-Tuning Multilingual Language Models for Code Review: An Empirical Study on Industrial
C# Projects" (arXiv:2507.19271), pool public benchmarks with industrial repositories into one
training corpus. Neither trains per project or per organization, and neither evaluates an adapter
on another organization's data. The matched-against-mismatched contrast RQ1 registers, which asks
whether an adaptation is specific to the organization it came from rather than to the task, does
not appear in either.

### Registered before computing: do AOSP's projects share conventions that Qt's do not?

The one mechanism for organizational coherence still standing is shared code conventions. It
predicts something the convention-shape probe can measure without any adapter: within an
organization, how separable its C++ projects are from one another when read only as convention
shapes. Separability near 0.5 means the projects write alike; high separability means each project
has its own conventions.

**Prediction:** AOSP's C++ projects are less separable from one another by convention shapes than
Qt's C++ projects are. If Qt's projects are as alike as AOSP's or more, shared conventions do not
explain the coherence gap either, and the mechanism is open with no candidate left.

**Outcome of the shared-conventions prediction: refuted, in the opposite direction again.** Code
convention shapes, `.cpp` only:

| within-organization project pairs | separability |
|---|---|
| AOSP frameworks/av vs system/core (the only pair that clears the size floor) | **0.806** [0.687, 0.872] |
| Qt, six pairs among qtbase, qt-creator, qtdeclarative, qtmultimedia | 0.534 to 0.608 |
| AOSP against Qt, pooled | 0.679 [0.614, 0.723] |

AOSP's two measurable projects differ in their conventions *more* than any pair of Qt's do, so
shared conventions do not explain AOSP's coherence either. That is the fourth candidate refuted
(pairwise coherence, centroid coherence, collaboration overlap, shared conventions), and, as
committed above, the mechanism for why AOSP is a coherent organization in update space and Qt is
not stays open with no candidate left. (AOSP has one scorable pair against Qt's six, which makes
this a weaker test than the others; it is reported because it was registered.)

### Corrections from an adversarial review of today's code (2026-09-18)

Three independent reviews reran today's analyses against the committed data. Findings that change
what this log says, stated here before any is fixed:

**1. The subspace-split headline was overstated, and part of it was wrong.** "0.791 against 0.419
on the whole update" is withdrawn as stated.
- The whole-update 0.419 is a broken baseline, *below chance*: the project-level null has mean
  0.509, and 25 of 30 Qt clients are predicted as AOSP. The rise to 0.791 is against a class-bias
  failure, not a fair reference, so "projecting nearly doubles the attacker" is withdrawn.
- Rank 4 was chosen after looking. Under the exact project-level null (84 relabelings), rank 4's
  shared part is p = 0.036, rank 8's 0.024, but the maximum over the reported ranks is p = 0.071.
- Where the signal sits depends on k. At rank 1 the residual (the part a split keeps local) is the
  strongest cell, 0.837 at the 1/84 floor; at ranks 4 and 8 it is the shared part; at rank 16
  neither is significant (0.119). And rank 1's shared row is degenerate, since every rank-1
  projected cosine is exactly 1.0.
- So "the fingerprint is in the part that gets shared, not the part kept back" is **not
  established**. The defence table's SDFLoRA row changes from "leaks, more than the whole update"
  to "depends on the rank of the shared subspace; not established either way". Two of the three
  cuts, not three, are measured as leaking, pending the review of the factor geometry.

**2. Qt's permutation p is seed-dependent at the draws the test uses.** Rerun over four seeds:

| Qt, project-level permutation | seeds 0 / 1 / 2 / 3 |
|---|---|
| 64 examples, product | 0.238 / 0.262 / 0.167 / 0.333 |
| B factor only | 0.238 / 0.274 / 0.167 / 0.333 |
| 128 examples, product | 0.012 / 0.012 / 0.024 / 0.036 |
| A factor only | 0.012 / 0.024 / 0.012 / 0.012 |

AOSP stays at 1/84 on every seed and geometry. The direction of every Qt comparison survives every
seed tried: 128 examples below 0.04, 64 examples above 0.16, A-only below 0.03, B-only above 0.16.
But the repeated phrase "Qt reaches the 1/84 floor" was true for seed 0 only and is replaced by the
ranges above. The composition-matched test earlier today used seed 0 throughout; its conclusion
(length, not repacking) still holds against these ranges, since no composition-matched draw fell
below 0.071.

**3. A stale figure.** The entry "The organization is there, at the operating point an attacker
actually has" still quotes Qt at p = 0.071. The corrected value is 0.238 at seed 0, and 0.17 to 0.33
across seeds.

Still open from the same review, and not yet fixed: the permutation's tests are text searches that
every mutant tried survives; the enumeration counts arrangements rather than distinct groupings;
the overwrite guard checks at job start while scripts write hours later, so two concurrent jobs
with one output can still replace each other; three further outputs are unguarded or misnamed.

**The factor-geometry review: the A-only result survives, and two statements about it change.**
The third review attacked "A alone identifies the organization better than B or the product" with
every mechanical explanation it could construct, and none held:
- label-shuffled and project-level nulls sit at chance, with the truth ranked first of 84;
- norms are not the cue: a Gram matrix built from A's norms with a common cosine scores *below*
  chance (0.46 and 0.41), and cosines alone reproduce the result (0.791 and 0.733);
- the large shared component *suppresses* the signal rather than creating it: removing the global
  mean raises A's AUC to 0.842 and 0.866;
- equal-weighting the modules keeps A ahead (0.794 and 0.708 against B's 0.735 and 0.618), and A
  matches or beats B for AOSP in every module kind;
- leaving each project out in turn, A beats B for both organizations in all nine runs;
- training order does not explain it (Mantel p 0.26 on A, 0.46 on B), and each client's LoRA state
  is restored and checked, with a fresh optimizer and reseeded generator, before it trains.

Two things change in how it is stated.
1. **The product and B are one geometry, not two.** Their off-diagonal cosines correlate at 0.9998
   (largest difference 0.006), because A barely moves from its near-orthogonal initialization, so
   B A is close to B A0. "A beats B *and* the product" is one comparison.
2. **The claim belongs to the membership detector.** FedAttr's paired-difference statistic runs
   backwards for Qt on both factors (its own clients -0.061 against a stranger's +0.014 on A), and
   on the A geometry the q and k projections alone put Qt below chance. The result is stated for
   the detector that scores a round's aggregate against a reference direction, and not for every
   statistic in the study.

(With content held to C++ there are two organizations, so the AOSP and Qt permutations enumerate
the same groupings as complements. They are two statistics over one null, not two independent
tests.)

### The attack results regenerated, with every seed's p (2026-09-18)

The four committed aggregate-attack results were rerun from a clean tree with the permutation now
in `aggregate.project_permutation`: distinct groupings, the truth checked to reproduce itself, four
round-draw seeds each. Provenance now names the commit that produced them and would list any
uncommitted code; these list none.

| project-level permutation, 84 groupings | AOSP | Qt median | Qt range over 4 seeds |
|---|---|---|---|
| 64 examples, product | 1/84 on every seed | 0.250 | 0.167 to 0.333 |
| 128 examples, product | 1/84 on every seed | 0.018 | 0.012 to 0.036 |
| 64 examples, A only | 1/84 on every seed | 0.012 | 0.012 to 0.024 |
| 64 examples, B only | 1/84 on every seed | 0.256 | 0.167 to 0.333 |

These match the review's independent reruns seed for seed. Every Qt comparison the log draws
survives every seed: 128 examples and A-only never exceed 0.036; 64 examples and B-only never fall
below 0.167. These ranges, not any single seed, are the figures of record.

### The subspace split, redone: it depends on the rank and on the instrument (2026-09-18)

`scripts/subspace_split.py`, rewritten after the review. Every attribution cell now carries its
exact project-level p over the 84 groupings, accuracy is reported beside balanced accuracy, the
basis for each scored client is refitted without its *whole project* (the stricter refit the
review proposed), the degenerate rank-1 shared cell is not scored, and the best cell over ranks is
judged against the null's best over the same ranks.

Attribution, nearest class over other projects (majority rate 0.698):

| | shared | residual (what a split keeps local) |
|---|---|---|
| whole update | 0.419 (p 0.786), balanced 0.583 (p 0.310) | |
| rank 1 (27.7% of energy) | degenerate | **0.837 (p 0.012)**, balanced 0.883 |
| rank 2 | 0.419 (p 0.560) | 0.837 (p 0.024) |
| rank 4 | 0.767 (p 0.048) | 0.721 (p 0.036) |
| rank 8 | 0.767 (p 0.036) | 0.721 (p 0.024) |
| rank 16 | 0.698 (p 0.179) | 0.651 (p 0.095) |
| **best over ranks, family-wise** | 0.767, **p 0.095** | 0.837, **p 0.024** |

The aggregate detector, on the same halves (AOSP, Qt; the whole update reads 0.704, 0.613):

| | shared | residual |
|---|---|---|
| rank 1 | 0.476, 0.486 | 0.643, 0.758 |
| rank 2 | 0.614, 0.668 | 0.448, 0.668 |
| rank 4 | 0.750, 0.834 | 0.282, 0.247 |
| rank 8 | 0.644, 0.757 | 0.412, 0.314 |
| rank 16 | 0.624, 0.708 | 0.435, 0.341 |

**The two instruments disagree about where the organization sits.** Corrected for the search
over ranks, the classifier finds it in the residual (p 0.024) and not in the shared part (p 0.095).
The detector reads it in the shared part from rank 2 up and runs *inverted* on the residual from
rank 4 up, which is information too, in the wrong direction for that detector. Removing the common
directions first sharpens the classifier, which fits the factor review's finding that removing the
global mean raises identifiability.

So the SDFLoRA question stays **not established**, now for a stated reason: neither "a subspace
split protects" nor "it leaks" holds across the ranks and instruments tested, and this data has now
been searched over both. Searching it further for the combination that comes out significant would
be the error the review caught.

**Registered for the ten-project AOSP rebuild, before its adapters exist.** Its seven new projects
are data this analysis has not seen. On clients trained from them beside Qt's, two tests, fixed now:
1. the aggregate detector on the **shared** half at **rank 4**, with the project-level permutation
   over four seeds: "the split leaks" if both organizations' median p is at or below 0.05;
2. the held-out classifier on the **residual** at **rank 1**: "the kept-back part identifies" if its
   project-level p is at or below 0.05.
Neither result will be reinterpreted at another rank or with another instrument.

### The probe's intervals could not contain their own estimates, and now do (2026-09-18)

The review found the raw probe reading 0.841 with an interval of [0.814, 0.836]. The cause was the
procedure, not the interval formula: each bootstrap resample *refitted* the classifier on changes
drawn with replacement, about 63% of them unique, so every refit trained on less and scored lower,
and the resampled accuracies sat below the estimate by more than their own spread. A bias-corrected
(BCa) interval was tried first and made it worse -- [0.839, 0.839] -- because any interval built
from quantiles of the draws cannot contain an estimate that every draw falls below.

`accuracy_interval` now fits the classifier once and resamples changes over the predictions it
made on them. That measures how much the accuracy moves with which changes were observed, and not
with a smaller training set; what it leaves out is the classifier's own refit instability, so it is
the narrower reading, and is labelled `out_of_fold_percentile` in every result. `separability`
itself is unchanged: against the previous code on the real corpus, three cases at two seeds each,
every output is identical to the last digit.

| | estimate | old interval | new interval |
|---|---|---|---|
| raw, reviewers' words | 0.841 | [0.814, 0.836] | [0.831, 0.851] |
| matched .py, reviewers' words | 0.849 | [0.769, 0.867] | [0.807, 0.890] |
| matched .py, code shapes | 0.771 | [0.665, 0.814] | [0.689, 0.817] |

**The code-convention finding survives**, slightly strengthened: the cross-organization code-shape
reading's lower bound rises to 0.689, still above five of the six within-OpenStack baselines (0.557
to 0.696). Point estimates quoted anywhere in this log are unaffected; intervals quoted before this
entry were computed the old way. The drift readings earlier today were not committed as files, so
their intervals are not regenerated; their accuracies stand.

**For AJ, noticed in passing and not changed:** `scripts/separability_over_time.py` reads every built
month, which includes 2025-09 and 2025-10 from the dev window, where `scripts/separability.py`
confines itself to pilot and train. It reads corpus text only and no held-out predictions, so
nothing is spent, but the two probes follow different rules.

### A second review, of the fixes (2026-09-19)

A fresh context reviewed the previous day's corrections without being told why they were written.
Nothing blocking; every committed result it regenerated reproduces from HEAD, and it confirmed the
factor geometry computes A minus the broadcast initial A and records that file's hash. Its serious
finding was about the tests rather than the code: **24 of 59 mutants survived the suite**, among
them the probe fix's own regression test, which could not fail on a mutant that restored the very
behaviour it was written for, because its fixture scored 1.0 and only a label on the result told
the versions apart.

Fixed here:

- **The probe test now counts fits.** One fit per fold, whatever the number of resamples, which
  the restored-refit mutant fails. The fixture now scores about 0.55 so an interval has room on
  both sides, and a second test holds the estimate and the interval to the same predictions.
- **`accuracy_interval` cross-validates once.** It had fitted every fold twice, once for the
  estimate and once for the resampling rows.
- **A rank that spans the held-out clients is no longer scored.** The bases are fitted without a
  whole project, so the largest project sets the limit; past it the shared half is the whole space
  and the residual is numerical noise (largest entry 4e-15 on 34 clients at rank 32) that
  normalises into unit vectors and scores like an ordinary cell. The committed result is
  unaffected, since its smallest held-out fit holds 37 rows, but the registered test on the
  ten-project rebuild would have met it at the default ranks.
- **A third organization is refused** by the subspace null instead of being folded into the
  second, which would have put the truth outside its own null and cost the p-value its floor.
- **`energy_in_shared` is renamed `energy_in_global_shared`**, since it describes the global basis
  the detector uses and not the held-out bases the attribution uses.

Still open from that review, and recorded rather than fixed: a SIGKILLed job leaves a zero-byte
claim that cannot be told from a live one, which a Slurm requeue would refuse; several load-bearing
behaviours have no test (the permutation's split over projects, the family-wise step, the
contamination partial's claimed name, calibration claiming every condition before training).

### Repack the same clients and the detector survives; the classifier does not (2026-09-19)

`*-c128-p2.json`. The 128-example run said leakage is a function of how long each client trains.
It was one packing, so who shared a client with whom was decided once, and the reading rested on
two points that differ in size as well as in length. This is the same 51 clients, the same
training seed, the same 128 examples each, repacked with packing seed 2: the only thing that moves
is which examples group into which client.

| within C++ | 64 | 128, packing 1 | 128, packing 2 |
|---|---|---|---|
| organization, nearest class | 0.395 (majority 0.698) | 0.765 (majority 0.735), p 0.034 | **0.559**, p 0.455 |
| organization, beyond project | 0.395, p 0.75 | 0.676, p 0.19 | **0.529**, p 0.55 |
| project, all clients | 0.442 | 0.373 | 0.412 |
| content, all clients | 0.909 | 0.784 | 0.961 |
| AOSP detector, rounds of 16, two clients | AUC 0.858, TPR 0.364 | AUC 0.940, TPR 0.588 | AUC 0.887, **TPR 0.419** |
| Qt detector, rounds of 8, two clients | AUC 0.859, TPR 0.456 | AUC 0.980, TPR 0.910 | AUC 0.962, **TPR 0.813** |
| AOSP project permutation, median of 4 seeds | 0.012 | 0.012 | 0.012 |
| Qt project permutation, median of 4 seeds | 0.250 | 0.018 | 0.042 |

**The length effect replicates where it was claimed, and only there.** Every detector cell at 128
beats its 64 counterpart under both packings: AOSP 0.364 to 0.588 and 0.419, Qt 0.456 to 0.910 and
0.813. AOSP's permutation sits at the floor in all twelve seed-by-packing cells, and Qt's, which
could not be told from a relabeling at 64, is below 0.05 at the median under both packings.

**The classifier rows were a packing artefact.** Nearest-class attribution within C++ went 0.395
to 0.765 and read as the classifier waking up; repacked it is 0.559, below its own 0.735 majority,
at p 0.455. The beyond-project control moves with it, 0.676 to 0.529. Nothing about the
organizations or the training changed between those two numbers, so the difference is which
examples happened to share a client, and the earlier caveat that 0.765 was one client's difference
on 34 was the right instinct: the resolution was never there.

**What this settles for RQ2.** The registrable claim is the detector's, not the classifier's: at
one false alarm in a hundred, a round holding two Qt clients is caught 81 to 91 percent of the
time when clients train on 128 examples against 46 percent at 64, and the ordering holds under a
repacking that halves the classifier's accuracy. That is the same operating-point distinction the
rest of RQ2 rests on, arriving here from a control rather than from an argument.

The third length, which asks whether the detector keeps climbing, is still the open item. It now
needs two packings to be worth running.

### The interval's own false-positive rate, measured rather than quoted (2026-09-19)

`datasets/results/interval-calibration.json`, `scripts/interval_calibration.py`. Section 7 of the
report states the pairs cluster bootstrap's false-positive rate under a true null. That figure has
been living in a comment in `measure/stats.py` since it was measured, with no artifact behind it,
which is the one thing a registered report cannot do with a number a reviewer will check.

It is now measured by the script, against the same `cluster_bootstrap` the gate calls, with the
dev window's own change sizes and the matched adapter arm's accuracy: 1,500 trials a point, 2,000
resamples, two-sided exclusion of zero against a nominal 5%.

**The rate the null is drawn at decides the answer, and the first run used the wrong one.** At the
base arm's 0.048 the interval excludes zero 2.9% of the time at 19 clusters, which reads as
comfortably conservative. The gate does not contrast base arms; it contrasts two adapter arms near
0.32, where the same interval returns 5.7%. A binary outcome's variance collapses at the extremes,
so calibration measured at an accuracy the study never operates at answers a question nobody asked.
The script now takes its rate from the matched adapter arm and sweeps the dependence explicitly.

### The field states source-hiding as a property and still does not measure it (2026-09-19)

`# research(2026-09)`. A sweep of this year's federated-LoRA privacy work, read for whether anyone
has now measured what RQ2 measures.

- **Fed-DiffLoRA** (IEEE Trans. Image Processing 2026) splits a client's adapter into orthogonal
  content and style subspaces and fuses the style half "while suppressing client-identifiable
  information". It is the first design in this family to name source-hiding as a goal, and it
  offers no attack against which the suppression is shown. Text-to-image, so the apparatus here
  cannot run it; it is the citation for why the measurement is missing.
- **AS-LoRA** (arXiv:2605.05769) picks A or B per layer and per round from a curvature score. Since
  A alone is the best identifier in our factor readings, a cut that moves between rounds is the
  case where leakage is not a property of the design at all.
- **Rethinking LoRA for Privacy-Preserving Federated Learning** (ICLR 2026) is about utility under
  differential privacy: gradient coupling, noise amplification, sharpness. No identifiability
  measurement, which is the pattern.
- **LoRA as Oracle** (arXiv:2601.11207) reads as source attribution in search summaries and is not:
  it audits a received model for backdoors from the geometry of a low-rank update. Recorded because
  the summary is misleading and the title will come up again.

Nothing measures whether a transmitted adapter identifies its source at an operating point an
attacker would use. The claim RQ2 registers is still unoccupied.

### Nine sources read in full, and what reading them changed (2026-09-19)

`# research(2026-09)`. The Stage 1 report carried ten `\needcite` badges because the intake
staged every entry as a search-level characterization. All but one are now cited: each source was
read against arXiv, the ACM Digital Library, the ACL Anthology or Springer, and four of the claims
built on them were wrong in a way a reviewer would have caught.

- **The conditional branch moves from rank 64 to rank 256.** Biderman et al. (TMLR 2024) tested
  ranks 16, 64 and 256 only, on Llama-2-7B with alpha = 2r, and found code instruction tuning
  ordered by rank from the first epoch: HumanEval 0.358, 0.417, 0.498, against 0.497 for full
  fine-tuning. Their recommendation is a rank of 256 "since ranks 16-64 tend not to suffice for
  code tasks". The branch existed to separate a null from insufficient capacity, and at rank 64 it
  would not have. In continued pretraining no rank closes the gap, which is a second reason this
  study's instruction-tuning setting is the one the paper speaks to.
- **`LORA` stays at rank 32, and its comment no longer claims performance flattens there.** The
  gate reads a difference between two adapters at the same rank, and the positive controls show
  this rank adapts. What changes is the justification: rank 32 is a compromise the branch covers,
  not a point the evidence identifies as sufficient.
- **Code2LoRA shows repository conventions by example, not by measurement.** Its quantitative
  results are exact match on assertion completion; conventions appear in an appendix of
  qualitative cases. The background section now says premise where it said finding.
- **Project acceptance history is secondary.** In the 66,329-interaction study the project's own
  acceptance ratio contributes 0.012 accuracy in the ablation, against 0.065 for the developer's
  history and 0.074 for the IDE version. The claim was true and the emphasis was not.
- **The 92.6% authorship figure is a ten-author closed set**, and at 636 authors the same setting
  gives 27.9%. On coursework, 0.2% over 690 authors sits just above its own 0.14% chance baseline;
  only the 812-author open-assignment set is strictly below chance.
- **Gold and Krinke's finding is scoped.** Their Gerrit dataset needed no ethics application under
  their local rules, on accessible data with no profiling, and they note review data carries higher
  risk than version control data because reviewers express opinions about work and its authors.
  The ethics section now carries both halves.
- **The COLING contamination paper does not cover Min-K%++.** It benchmarks five detectors,
  including its own Local Order Quiz, and its finding this study relies on is that contamination
  introduced by instruction fine-tuning escaped every method but one. Min-K%++ belongs to this
  study's battery.
- **CodeReviewer is a model name.** The ESEC/FSE 2022 paper is "Automating Code Review Activities
  by Large-Scale Pre-training"; the other title is the arXiv v1. The task shape and the exact-match
  metric are confirmed, and the paper reports BLEU beside EM.
- **The LLM-as-judge exclusion rests on the right paper.** arXiv:2604.24525 is about judging review
  comments, not about exact match on generated code, which is exactly what that paragraph claims:
  0.44 to 0.62 agreement on 2,604 industrial comments across three frontier models, EASE 2026.

The one badge left is the window assignment rule in section 5, which is a decision rather than a
citation.

### The two probes now differ on purpose, and the seal is enforced where months are read (2026-09-19)

`scripts/separability_over_time.py`. The review noted that this probe reads every built month,
dev included, where `separability.py` stops at train, and left it. The difference is right and was
undocumented: this one asks whether the corpus moves over time, and a drift reading that stops two
months early cannot see the end of its own series. It reads corpus text and no held-out
predictions, so the dev window is described rather than spent. The docstring now says that instead
of implying both probes follow one rule.

What was missing is a guard. The months came from whatever `datasets/gerrit/<org>/examples` holds,
so a test month fetched after acceptance would walk into a descriptive analysis by being on disk.
`by_month` now refuses any month at or past the sealed window and says so, and both readings record
`sealed_from`. Rerun on the committed drift case, the numbers are unchanged: OpenStack 0.552,
Qt 0.510, the same early and late slices.

### Cluster size carries no information about the contrast, measured (2026-09-19)

`scripts/cluster_informativeness.py`, `datasets/results/cluster-informativeness.json`. The
registration binds the gate to the pooled estimand, and one of its two reasons is Kahan et al.'s
condition: pooling over examples is wrong when a change's size carries information about its
outcome. The report quoted a correlation for that, and nothing on disk produced it.

Measured over the three registered seeds on the development window, per organization, between a
change's example count and its own matched-minus-mismatched difference:

| | r, median of 3 seeds | range | pooled minus change-averaged |
|---|---|---|---|
| OpenStack, 235 changes, largest 45 | -0.026 | -0.041 to -0.018 | -0.0142 (-0.0220 to -0.0087) |
| Qt, 462 changes, largest 25 | -0.006 | -0.020 to +0.013 | -0.0024 (-0.0076 to +0.0047) |

Both are indistinguishable from zero and change sign across seeds on Qt, which is the reading the
registration needs: the extra weight pooling gives a large change does not favour either arm. The
figures in the report are now these, with their spans, rather than a single draw.

The pilot is the contrast worth recording beside it: at 18 changes OpenStack's correlation is
-0.214 and the two estimands differ by 0.035, half the effect. Small cluster counts are where this
choice bites, which is why the condition is checked on the window the gate will read.

### FDLoRA and FedDPA read in full: what the adapter-instance cut actually transmits (2026-09-19)

`# research(2026-09)`. The two designs whose cut this apparatus has not measured, read from their
PDFs rather than from their abstracts, to settle what a measurement would have to implement. Four
load-bearing quotes were re-checked against each PDF's own text layer.

**Both send both factors, and nothing else.** FedDPA states it outright: "only the parameters of
the global adapter (LoRA) are transmitted to the server for aggregation", and its figure labels the
client-to-server arrows A and B separately, so it is not a merged product. FDLoRA uploads its
global module's parameters the same way. Neither transmits the thing that makes the design
personal: FDLoRA's fusion weights and FedDPA's instance-wise gate are both computed on the client,
the gate at inference time from locally sampled examples. So there is no gate, coefficient, mask or
statistic on the wire in either, and the attack surface is exactly what this apparatus already
reads.

**Neither claims the transmitted part hides its source, and neither runs an attack.** FedDPA states
the assumption instead: "the framework operates under the assumption that all clients are trusted
and legally entitled to access and utilize data stored on them, and the whole process does not
suffer from any attacks." FDLoRA lists "data privacy protection" among its advantages and supports
it with nothing; its own justification for withholding the personalized module is that it
"[ensures] that LLM adapts to local data", which is an adaptation argument, not a privacy one.

**The two cuts differ in whether the withheld tensor was ever separate.** FedDPA's local adapter
trains on top of a frozen global one and is never communicated, so the uploaded tensor is what is
left after the local adapter absorbs the residual. FDLoRA's boundary closes and reopens: its global
module is seeded by "the average of all clients' [personalized modules]", and every H rounds the
personalized module is overwritten by the uploaded one, so on a sync round the withheld adapter and
the transmitted adapter are the same numbers. FDLoRA also names the knob that decides how much
local signal the transmitted tensor carries: more inner steps give "more attention to local
knowledge", default three. That is the same shape as this study's own finding that leakage is a
function of how long a client trains locally.

**Recorded and not resolved:** FDLoRA's prose says stage two updates the personalized module while
its pseudocode updates the global one, and the paper does not say where the average of the
personalized modules is computed. Both matter for what an implementation would send, so a
measurement registers its reading rather than inferring one.

**What a measurement needs**, and why it is more than a new flag: clients that train two adapters
per round under two schedules, uploads recorded as A and B separately so factor-level and
product-level attacks both run, and a sweep over FDLoRA's inner steps and sync period, whose
endpoints are the sharpest test of whether its boundary exists in the numbers at all. The
attribution question is already answerable here, since every client carries one source.

### An adversarial review of today's measurement code, and what it changed (2026-09-19)

An independent reviewer was given the three pieces of code whose numbers reach the report and told
to reproduce rather than read: the interval calibration, the informativeness reading, and the
harvest that asserts every quoted figure. It ran its own implementations and its own mutants. What
it found, and what each one cost:

- **A sentence in section 7 was false.** "The median-seed rule reaches 0.122 two-sided where the
  crossed interval holds nominal" is true of the median-seed half only: at the seed effect that
  produces 0.122, sigma_b 0.02, the crossed interval is 0.073, not nominal. The honest cell is
  0.01, where the two are 0.062 and 0.046, and that is the regime this study's measured seed effect
  puts the gate in. Both cells are now stated and both are harvested.
- **The harvest could not fail on three of its own claims.** The prose check was a substring test,
  so the literal `0.0` for the Jaccard 0.8 leakage rate matched inside `0.075` and the claim was
  vacuous on both sides. A JSON boolean resolved as a number, so `false` verified the exactly-zero
  bound the verdict hangs on. And that bound passed at +0.00003, which flips the verdict while
  still printing +0.0000. Matching is now bounded and counted per claim, booleans are refused, the
  bound is asserted exactly, and the verdict word itself is asserted. Each was reproduced as a
  mutant and each now fails.
- **The calibration's decimals were one draw each.** At 1,500 trials the standard error is about
  0.6 points, the size of the differences between adjacent ladder points, and the reviewer's
  independent recomputation at fifteen times the budget found the true curve declines monotonically
  where our draws wobbled. The budget is now 6,000 and the report states the range and the regime
  rather than a sequence.
- **The gate's own error rate was asserted rather than measured.** The artifact recorded the
  two-sided rate while the gate reads one side; the report said these "roughly halve". The
  one-sided rate is now counted in the same loop.
- **Zero correlation was also the value for "no variance".** `cluster_informativeness` returned 0.0
  whenever a side did not vary, which is exactly the value that reads as maximal support for the
  registered estimand. It returns NaN, and the summary refuses a run that contributes no row, a
  duplicate run, or a seed count other than the one the report claims.
- **Stale ladder rows could survive a merge** under a provenance block describing only the last
  process. A row measured under another window, arm, rate or budget is dropped with a line saying
  what it was.

**Recorded, not changed:** OpenStack's pooled contrast is exactly 13/565 at all three seeds. The
underlying runs genuinely differ, with 44 to 47 per-example flips between seeds and distinct losses
and adapter norms, but the net change is identical in both arms all three times. Qt shows no such
lockstep. Under near-independence that is on the order of one in a thousand, and it is the reason
OpenStack's seed component carries no spread. It deserves a sentence before a reviewer asks.

### The Qt result was the null's size, not Qt (2026-09-19, jobs 149957, 150085)

`*-cpp-rebuilt-c128.json`. The ten-project AOSP rebuild gives seven C++ projects that can fill a
client at 128 examples, against Qt's six, so the project-level permutation enumerates
C(13, 7) = 1,716 distinct groupings where every earlier run had 84. Same training length, same
initialization, a larger and better-balanced project set.

| within C++, 128 examples a client | 3 AOSP projects, 84 groupings | 7 AOSP projects, 1,716 groupings |
|---|---|---|
| AOSP detector, rounds of 16, two clients | AUC 0.940, TPR 0.588 | **AUC 0.972, TPR 0.787** |
| Qt detector, rounds of 16, two clients | not measured at 16 | AUC 0.928, TPR 0.564 |
| AOSP project permutation | p 0.012 at the floor, all seeds | **p 0.0006 at the floor, all seeds** |
| Qt project permutation | p 0.018 median (0.012 to 0.036) | **p 0.070 median (0.028 to 0.143)** |
| organization within C++, nearest class | 0.765 against a 0.735 majority | 0.646 against a 0.521 majority, p 0.030 |
| organization beyond project, C++ | 0.676, p 0.19 | 0.583, p 0.30 |

**AOSP's result strengthens by a factor of twenty in the null it survives.** A p of 0.0006 is the
floor of 1,716 groupings: no relabeling of which projects belong to which organization scores as
well as the true one, at any of four round-draw seeds. The detector reads 0.787 at one false alarm
in a hundred.

**Qt's does not survive.** At 84 groupings and this training length Qt sat near the floor, and the
second packing had already softened that to a median 0.042. With thirteen projects and a null
twenty times larger it is 0.070, and two of four seeds are above 0.10. The earlier reading came
from the small null and the three-project AOSP set it was built against, not from Qt.

**What this costs and what it buys.** The claim that both organizations become detectable at 128
examples a client is withdrawn. What replaces it is stronger where it holds: one organization is
detectable from projects other than the target's, at the floor of a null that enumerates every way
its projects could have been relabelled, and the detectability rises with local training length.
The asymmetry between the two organizations is now the finding rather than an inconvenience, and it
is the same asymmetry the RQ1 side sees, where AOSP behaves as one unit and Qt does not.

The classifier is unchanged by the rebuild: 0.583 beyond project at p 0.30, with classes nearly
balanced at 23 against 25, so the operating-point distinction that the rest of RQ2 rests on holds.

### The third length: at 256 examples a client the classifier stops failing (2026-09-19, jobs 149971, 150086)

`*-cpp-256-c256.json`. Thirty-six clients, thirty-two of them C++, over five AOSP projects and four
of Qt's: the largest set this corpus supports at this size, since a project needs 256 usable
examples after deduplication to fill even one client.

| within C++ | 64 | 128, 3 AOSP projects | 128, 7 AOSP projects | 256, 5 AOSP projects |
|---|---|---|---|---|
| organization, nearest class | 0.395 (maj 0.698) | 0.765 (maj 0.735) | 0.646 (maj 0.521) | **1.000 (maj 0.531)**, p 0.0001 |
| organization, beyond project | 0.395, p 0.75 | 0.676, p 0.19 | 0.583, p 0.30 | **1.000, p 0.0079** at the floor |
| AOSP detector, rounds of 16, two clients | AUC 0.858, TPR 0.364 | AUC 0.940, TPR 0.588 | AUC 0.972, TPR 0.787 | **AUC 0.995, TPR 0.985** |
| Qt detector, rounds of 8, two clients | AUC 0.859, TPR 0.456 | AUC 0.980, TPR 0.910 | AUC 0.855, TPR 0.281 | **AUC 0.972, TPR 0.763** |
| AOSP project permutation, median of 4 seeds | 0.012 (floor) | 0.012 (floor) | 0.0006 (floor) | 0.016 (floor 0.008) |
| Qt project permutation, median of 4 seeds | 0.250 | 0.018 | 0.070 | 0.016 (floor 0.008) |

**The control that had held the classifier back stops holding.** Beyond-project attribution splits
the attacker's reference over projects, so an organization must be recognised from projects other
than the target's own. It read 0.395 at 64 examples, 0.583 at 128 on the rebuilt set, and it reads
1.000 at 256, at the floor of its null. Every earlier statement that organization is not a class a
classifier can assign was true of the training lengths it was measured at, and is false here.

**The detector saturates.** AOSP catches 98.5% of rounds holding two of its clients at one false
alarm in a hundred, at an achieved false-positive rate of zero. There is no headroom left in this
instrument at this length, which is itself the result: the question "how much does a deployment
leak" has an answer that depends on a knob the deployment sets, and at the top of the range
measured here the answer is nearly everything the attacker asked for.

**What this is not.** Only the largest projects survive at 256 examples a client, so composition
moves with length and this is a third point on a ladder rather than a controlled doubling. The null
is 126 groupings against the rebuild's 1,716, so a permutation at the floor here is weaker evidence
than the same statement there. And both organizations' permutations sit at 0.016 median, which is
below 0.05 but not at the floor at every seed.

**The registrable claim is now about the knob rather than the organization.** Leakage is a function
of how long each client trains locally: at 64 examples neither instrument identifies an
organization beyond its projects, at 128 one of the two does under a detector, and at 256 both do
under a detector and a classifier does as well. A deployment that trains longer locally, which is
what one does to get more out of federated fine-tuning, leaks more about who its participants are.

### The registered subspace tests pass, and the cut is what makes the source readable (2026-09-19, job 150123)

`datasets/results/subspace-split-cpp-rebuilt-c128.json`. Two tests were registered for the
ten-project rebuild before it existed: the detector on the shared half at rank 4, and the
classifier on the residual at rank 1. Both are now run on 48 C++ clients over thirteen projects,
with the attribution basis fitted without the scored client's whole project and the null the same
1,716 groupings the detector uses.

| | accuracy, held out by project | p, corrected over the rank sweep |
|---|---|---|
| the whole update | 0.542 | 0.39 |
| shared half, best cell (rank 4) | **0.917** | **0.0012** |
| residual, best cell (rank 1) | **1.000** | **0.0006**, the floor |

Per rank, the shared half identifies at 2 and 4 and falls to chance from 8 upward, while the
residual identifies at every rank to 16 and fades by 32. The detector reverses the roles: on the
shared half it reaches AUC 0.974 with 77% of two-client rounds caught at one false alarm in a
hundred at rank 2, and on the residual it runs inverted, AUC 0.274, as it did on the smaller
corpus. So each half has its instrument, and the study reads each half with the one that works.

**The finding is the cut itself.** The intact update identifies nothing here: 0.542 against a 0.521
majority at p 0.39. Split it along the subspace SDFLoRA aligns across clients, and both pieces
identify the organization, the transmitted piece at 0.917. Removing the directions that clients
share does not remove what distinguishes them; it removes what dilutes the distinction. A defence
that keeps the residual local therefore transmits a half that is more readable than the whole it
came from, which is the opposite of the property it is offered for.

This supersedes the "not established, rank- and instrument-dependent" reading from the nine-project
corpus, where the baseline was below chance and the rank was chosen after the fact. Here the ranks
were registered, the sweep is corrected for, and the baseline is the whole update measured the same
way.

### A alone is still the leak, and on the rebuilt corpus it is the only reading that finds Qt (2026-09-19, jobs 150133, 150134)

`aggregate-attack-cpp-rebuilt-c128-{a,b}.json`. FedSA-LoRA shares A and keeps B local, and its
reason is that A is the more similar factor across clients. The same 48 C++ clients over thirteen
projects, read three ways, at rounds of sixteen holding two of the target's clients:

| reading | AOSP AUC | AOSP TPR at 1% | AOSP p | Qt AUC | Qt TPR at 1% | Qt p |
|---|---|---|---|---|---|---|
| the update, B A | 0.972 | 0.787 | 0.0006 | 0.928 | 0.564 | 0.100 |
| **A alone**, transmitted | **0.983** | **0.839** | **0.0006** | **0.986** | **0.863** | **0.023** |
| B alone, kept local | 0.970 | 0.773 | 0.0006 | 0.923 | 0.541 | 0.106 |

**A beats the product and B on every cell**, which is what the nine-project corpus said and what an
adversarial review could not break there. The new thing is Qt: the product leaves it unremarkable
among relabelings (0.100) and so does B (0.106), while A finds it at 0.023. The organization this
apparatus could not identify from its whole update is identifiable from the half the design
transmits.

That is now the second design whose transmitted half is more readable than the whole update it came
from, after SDFLoRA's shared subspace. The pattern in both is the same: the part chosen for being
common across clients is the part where what is not common stands out.

### The subspace cut at the third length: still a leak, no longer a revelation (2026-09-19, job 150124)

`subspace-split-cpp-256-c256.json`. The same registered split at 256 examples a client, on 32 C++
clients over nine projects, against 126 groupings.

| | 128 examples, 48 clients, 1,716 groupings | 256 examples, 32 clients, 126 groupings |
|---|---|---|
| the whole update | 0.542, p 0.39 | **0.906, p 0.040** |
| shared half, best cell | 0.917, family-wise p 0.0012 | 0.906, family-wise p 0.032 |
| residual, best cell | 1.000, family-wise p 0.0006 | 1.000, family-wise p 0.008, the floor |

Both halves still identify the organization, and the residual is still perfect at rank 1. What
changes is what they are being compared against: at 128 examples the intact update identified
nothing, so cutting it was what made the source readable; at 256 the intact update identifies too.

**So the cut's effect is regime-dependent, and the sharper claim belongs to the shorter length.**
At the training length where a whole update hides its source, splitting it along the subspace
clients share exposes that source. At the length where everything is exposed, the split neither
helps nor hides. A defence evaluated only at long local training would therefore report that its
cut costs nothing, and be right about the wrong regime.

### Masking still helps this detector, in both organizations, and one row says why the first attempt missed it (2026-09-19)

`defence-curve-cpp-rebuilt-c128-mid.json`. The masking result was measured on the nine-project
corpus at 64 examples a client. This repeats it on the rebuilt corpus at 128, content held to C++,
48 clients, at rounds 10, 30 and 50 with six mask sizes.

Read as distance from chance, which is what an attacker who knows the sign obtains, five of the six
rows peak at a 1x mask rather than at no mask at all:

| | none | 0.5x | 1x | 2x | 4x | 8x |
|---|---|---|---|---|---|---|
| AOSP, 10 rounds | 0.379 | 0.383 | **0.385** | 0.377 | 0.342 | 0.263 |
| AOSP, 30 rounds | 0.466 | 0.471 | **0.475** | 0.474 | 0.457 | 0.391 |
| AOSP, 50 rounds | 0.484 | 0.487 | **0.489** | 0.488 | 0.477 | 0.430 |
| Qt, 10 rounds | **0.127** | 0.127 | 0.124 | 0.115 | 0.091 | 0.053 |
| Qt, 30 rounds | 0.216 | 0.222 | **0.225** | 0.218 | 0.186 | 0.129 |
| Qt, 50 rounds | 0.266 | 0.280 | **0.290** | 0.290 | 0.258 | 0.185 |

**At the operating point the gain is larger than the area suggests.** AOSP's true-positive rate at
one false alarm in a hundred goes 0.312 to 0.352 at 10 rounds, 0.637 to 0.711 at 30, and 0.794 to
0.885 at 50, all peaking at a 1x mask. The AUC moves by five thousandths over the same cells. A
defence tuned on the area would call a nine-point gain in catch rate a rounding error, which is the
Carlini point arriving from the defender's side.

**Qt's detector runs inverted here**, AUC 0.21 to 0.37 across its rows, so a round holding two of
its clients looks less like Qt's reference direction than a round without them. That is usable
signal once the rule is flipped, and the TPR column reads near zero for Qt only because it assumes
the unflipped rule. The inversion is not the content-pooling artefact recorded earlier: content is
held fixed here. It fits the rest of the picture, where AOSP's projects share a direction and Qt's
do not.

**Why the first attempt looked like a null.** The script's default rounds are 1, 10 and 100. On
this corpus AOSP's detector reaches 0.997 with 94% of rounds caught by 100 rounds, so a mask has no
room to raise it, and at 1 round averaging has not yet opened the gap the effect depends on. The
informative band is in between, which is why this run uses 10, 30 and 50. A defence evaluation that
takes the defaults would report no effect and be wrong about the regime rather than about the
mechanism.

### The two items the reviews left open, closed (2026-09-21)

The three adversarial reviews on 2026-09-18 and 2026-09-19 each ended with a list recorded rather
than fixed. Re-reading those lists against the code, most had been overtaken: the permutation now
has behavioural tests rather than text searches, the enumeration counts distinct groupings, the
overwrite guard claims exclusively at job start, and the contamination battery's partial output is
claimed under its own name. Two were still standing, and both are closed here.

**The family-wise step had no test, and it carries a quoted number.** Choosing the rank after
seeing the table is a search, so `subspace_split.py` compares the family's best cell to the null's
best cell over the same ranks, taken per relabeling. That was ten lines inside `main()`, unreachable
from a test, and it produces the 0.0012 that the report gives for SDFLoRA's shared half. It is now
`max_over_ranks(cells, null_size)`, and five mutants that the previous suite would have accepted
each fail: taking the minimum over relabelings rather than the maximum, scoring the best cell
against its own null instead of the family's, pooling every cell's null draws into one maximum,
counting degenerate cells as part of the family, and comparing strictly so the truth no longer ties
itself and the p-value loses its floor. All six committed family-wise values re-derive from the
extracted function unchanged, the rebuilt corpus's 0.001166 among them.

**A killed job's claim could not be told from a live one.** `claim_result` creates the result path
exclusively and fills it later, and an EXIT trap releases it if the job never writes. Bash runs that
trap even when a fatal signal takes it, so a cancel or a time limit releases cleanly; SIGKILL does
not, and the empty file it strands is byte for byte what a running job's fresh claim looks like. A
requeue of that same job then refused its own leftover. The claim now records the job that made it
in a `.claim` beside the result, and an empty claim is treated as abandoned only on evidence: its
owner is this job, which a requeue keeps, or Slurm no longer lists that job. A claim with a result
in it is never reclaimed, nor is an empty one whose owner cannot be read or whose owner is still
queued, since that is exactly what a live claim looks like. Eight tests hold those cases, four of
them driving a real job to its claim and killing the process group.

**What an independent review of the claim found, and it was worse than the bug it fixed.** A
reviewer given the claim functions and told to reproduce rather than read built the input matrix
and broke the fix twice, both times by remembering that TIGRIS and SPORC are two Slurm
installations over one `$HOME`. `squeue` answers for the cluster it runs on, so a foreign job id
comes back unknown, which the fix read as "gone" and reclaimed: a job genuinely running on the
other cluster loses its claim, and whichever finishes last overwrites the other's measurement with
no error and no OVERWRITE. Worse, the two clusters run independent id counters, so a job whose own
id happens to equal the record's took the shorter path and reclaimed without asking Slurm at all.
The owner is now a cluster and an id, both branches require the cluster to match, and a claim from
the other cluster is refused with a message naming it rather than guessed at. A record from before
the cluster was written names nobody and is refused too.

Two smaller things from the same review, both fixed: sourcing the environment twice reset the
claims list, so a claim made before the second source outlived the exit that should have released
it; and a script that sets its own `trap ... EXIT` silently replaces the release, which no job does
today and none may, so the suite now refuses one that does.

**What an independent review of that extraction added.** A reviewer given the function and the
committed results, and told to reproduce rather than read, confirmed the six values and killed
eleven mutants of its own, including the five above. It found one the suite could not see: the
`null_size` argument was unconstrained, so a cell carrying fewer relabelings than the caller
claimed truncated the family silently and read as more significant, while one carrying more raised
an IndexError. The k-th entry has to mean the same relabeling in every cell for the maximum to be
a correction at all, so the function now refuses a family whose cells disagree with the declared
null, and refuses an empty null rather than returning a NaN p that `f"{p:.3f}"` prints as "nan".
The same review confirmed the relabelings do line up: `main()` builds the null once, before the
rank loop, and passes that one list into every cell.

**Recorded, not changed:** `balanced_accuracy` is reported beside `accuracy` at every rank and is
not family-wise corrected, because `scored()` keeps only the accuracy column of the null. Nothing
quotes a family-wise p for it, so no number is wrong, but the asymmetry should be either closed or
stated before the report goes out.

One thing found on the way and left alone: a `trap 'exit 143' TERM` added to carry a cancel to the
release turned out to be redundant, since bash already runs the EXIT trap on a fatal signal. It was
removed rather than kept as insurance, and the test written for it now states the behaviour bash
actually has.

### The adapter-instance cut transmits the source, and its own schedule sharpens it (2026-09-21, jobs 150272 and 150904)

`*-dual-cpp-rebuilt-c128-t2.json`. FedDPA's iterative variant on the rebuilt corpus, 128 examples
a client, two rounds: each client holds a global adapter that is communicated and a local adapter
that never is. What the server receives is the global half, and that is what the two instruments
read here. Neither FedDPA nor FDLoRA attacks the half that leaves; FedDPA states the assumption
instead, that "all clients are trusted ... and the whole process does not suffer from any attacks".

**The detector loses a little and keeps everything that matters.** Against the single-adapter run
on the same corpus at the same client size:

| | single AUC | transmitted AUC | single TPR at 1% FPR | transmitted TPR |
|---|---|---|---|---|
| AOSP, rounds of 16, 2 clients | 0.972 | 0.965 | 0.787 | 0.732 |
| AOSP, rounds of 8, 2 clients | 0.963 | 0.944 | 0.716 | 0.600 |
| AOSP, rounds of 4, 2 clients | 0.966 | 0.952 | 0.698 | 0.624 |
| Qt, rounds of 16, 2 clients | 0.928 | 0.907 | 0.564 | 0.493 |

The project-level permutation is unmoved: AOSP sits at the floor of 1,716 groupings at every seed
in both runs (p = 0.0006), and Qt is found by neither, at a median of 0.070 both times. Withholding
a personal adapter costs the attacker five to twelve points of catch rate and no significance.

**The classifier reads the transmitted half better than the whole single adapter.** Nearest-class
attribution beyond the target's own projects goes from 0.583 at p 0.30 on the single adapter to
0.750 at p 0.036 on the transmitted half, over the same 1,716 relabelings. That is the opposite of
what the cut is for, and the reason is the cut's own schedule: the iterative variant trains the
global adapter once per round, so at two rounds the communicated adapter has had two passes over
the client's data against the single-adapter run's one. Leakage is a function of how long each
client trains locally, which this study measured before touching FedDPA, and the personalization
schedule buys its personalization with exactly that. The comparison is therefore not cut against
no cut; it is a cut that costs the detector a little while handing the classifier the extra local
training it needs.

What this cannot say yet is what the withheld half holds, which is the comparison the papers never
make. That geometry is job 162578.

### The nearest neighbour now shares our venue and our retired word, for a different unit (2026-09-21)

`# research(2026-09)`. Two papers by the same author attribute *agents* from pull requests, and
both are close enough to RQ1 that a reviewer will raise them.

**Fingerprinting AI Coding Agents on GitHub** (Ghaleb, MSR '26, arXiv:2601.17406) reads 33,580 PRs
from Codex, Copilot, Devin, Cursor and Claude Code, builds 41 features over commit messages, PR
structure and code characteristics, and reports 97.2% macro F1 from XGBoost for "identifying the
submitting agent". **AgenTag** (arXiv:2608.00966) extends the same unit to an open-world setting,
"a multimodal, learned, open-world problem rather than a closed-set classification task", at
weighted F1 0.96 and AUC 0.84 for unseen agents.

**What they are not.** The unit is the tool that wrote the change, never the organization that
reviewed it. The first paper's only use of our unit is as a threat: "We do not test generalizability
to private repositories or other platforms (e.g., GitLab), where agent behavior may differ due to
stricter style guides or organizational practices." Organizational practice is the confound they
cannot control, which is the thing this study measures. Their evidence is hand-built features over
commit and PR metadata read by a tree ensemble, not what a model learns from review content, and
neither paper reports a true-positive rate at a fixed false-positive rate: macro precision, recall
and F1 in the first, F1 and AUC in the second. The first reports Claude Code at 57% recall with 82%
precision and does not say what the operating point costs, which is the reading this study refuses
to leave out.

**What this changes here.** Nothing in the design, three things in how it is written.

1. The related-work section gains these two as the nearest neighbours in our own venue, and the
   contrast is stated as unit, evidence and operating point rather than as novelty by absence.
2. Retiring "fingerprint" was decided on other grounds and is now also forced: in MSR '26 the word
   names agent attribution, and using it for organizational house style would collide with a paper
   the same readers have just seen.
3. AgenTag's future work names the closest anyone comes to our question and leaves it open:
   "quantify how repository-specific instruction files (e.g., CLAUDE.md, AGENTS.md) affect
   behavioral fingerprints and attribution accuracy." Project-level configuration as a modifier of
   attribution is one step from organizational convention as the thing attributed, and nobody has
   taken it.

### What FedDPA withholds is the half that identifies best (2026-09-21, job 162578)

`*-dual-cpp-rebuilt-c128-t2-local.json`. The same run, the same clients, the same two rounds: the
local adapter each client keeps, read by the two instruments that read the global one it sends.
Both halves had two training passes over the same 128 examples, so this comparison carries none of
the length confound that separates the dual run from the single-adapter one. Neither FedDPA nor
FDLoRA makes it.

**The classifier finds the organization perfectly in the half that never leaves.** Nearest-class
attribution beyond the target's own projects, within C++:

| | accuracy | p over 1,716 relabelings |
|---|---|---|
| single adapter | 0.583 | 0.302 |
| the half FedDPA transmits | 0.750 | 0.036 |
| the half FedDPA withholds | **1.000** | **0.0006**, the floor |

**The detector swaps which organization it can see.** On the transmitted half AOSP sits at the
permutation floor and Qt does not; on the withheld half that reverses.

| rounds of 16, two of its clients | transmitted AUC / TPR | withheld AUC / TPR |
|---|---|---|
| AOSP | 0.965 / 0.732 | 0.659 / 0.094 |
| Qt | 0.907 / 0.493 | 0.822 / 0.329 |

| project permutation, median p | transmitted | withheld |
|---|---|---|
| AOSP | 0.0006 (floor) | 0.115 |
| Qt | 0.070 | 0.009 |

**What this says about the defence.** The adapter-instance cut is the only one of the four splits
read here that holds back more than it sends. It is still not source-hiding: the transmitted half
alone puts AOSP at the floor of 1,716 groupings at every seed and catches 73% of two-client rounds
at one false alarm in a hundred. But the half kept local is where the organization is most legible,
1.000 against 0.750, and for Qt it is the only half a detector can read at all. A cut that leaves
the source readable in the part it transmits is the pattern for the other three; this one leaves
the source *more* readable in the part it does not, which is a different statement and a better one
for the defence.

The mechanism is the schedule rather than the instance. The local adapter trains alongside the
frozen global one, so it fits what the global adapter has not already explained, and what is left
over is the client's own. That is exactly the quantity personalization is for, and it is the
quantity an attacker wants. The defence works here because the two coincide, not because the
instance boundary hides anything.

### Registered before computing: how we read FDLoRA's algorithm, and the step it does not account for (2026-09-21)

`# research(2026-09)`. FDLoRA (Lu et al., arXiv:2406.07925) is the remaining half of the
adapter-instance cut. Its paper leaves three things a measurement must decide, so the reading is
registered here, before any of it is implemented or run.

**The paper's own claim.** "The personalized LoRA primarily focuses on acquiring knowledge from
local data and remains uninvolved in the federated learning process. The global LoRA aggregates
knowledge from diverse clients." Privacy is asserted twice and measured nowhere: the framing
paragraph credits FL with "mitigating privacy risks associated with transmitting private data to
central servers", and the conclusion lists "data privacy protection" among FDLoRA's benefits.

**1. The personalized module does leave the client, once, and the paper does not say so.**
Algorithm 1 line 7 initializes the shared module from the personalized ones:
`theta_s(0) <- (1/N) sum_i theta_p(i)`, described as "the average of all clients theta_p(i) is used
to initialize the global LoRA parameters theta_s for the subsequent federated learning process".
An average over N clients is computed where all N are visible, so either the personalized modules
are uploaded once or their average is, and in both cases the tensor the design promises never
participates is the seed of the one that does. The paper states no mechanism, secure aggregation or
otherwise, and its "remains uninvolved" sentence is written as though line 7 were not there. **Our
reading:** the server receives each client's personalized module at initialization, because that is
what the pseudocode's placement outside the per-client loop describes and it is the only reading
that needs no unstated machinery. This is registered as a *finding about the design*, not a
modelling convenience: our attacks read the personalized modules at round 0 as transmitted, and the
measurement reports what that one round costs.

**2. Prose and pseudocode disagree about what the inner loop trains.** The prose says each client
"updates its personalized LoRA module parameters (Algorithm 1, line 12)"; line 12 reads
`theta_s(i)(t) <- InnerOpt(theta_s(i)(t), D(i), K)`, which updates the global module. **Our
reading: the pseudocode.** The outer step at line 17 differences the global module against the
dispatched one, so an inner loop that trained the personalized module would send a zero update and
the federation would learn nothing. The prose is the error.

**3. The sync test is written so that it fires when it should not.** Line 9 is
`is_sync <- t % H` and line 14 overwrites the personalized module with the locally optimized global
one. As written, `t % H` is true whenever `t` is *not* a multiple of `H`, so the personalized module
would be overwritten on every round except the periodic one. **Our reading: `t % H == 0`**, the
only reading consistent with "update the personalized LoRA module every H communication rounds" in
the comment directly above it, and with calling `H` the asynchronous update frequency.

**What this predicts, registered before it is run.** Our FedDPA result says the leak lives in the
residue the local adapter fits once the frozen global one has explained what it can. FDLoRA's
boundary closes and reopens: every `H` rounds the personalized module is overwritten by the global
one, so the residue is destroyed and rebuilt rather than accumulated. If the residue account is
right, then as `H` falls the two halves should converge and the transmitted half should carry more
of the source, with `H = 1` the endpoint where the withheld half is a copy of what was just sent.
`K`, the inner steps, moves it the other way, by the paper's own words: "Increasing K will give
more attention to local knowledge", default 3. A sweep whose endpoints are `H = 1` against large
`H`, and `K = 1` against `K` well above 3, is therefore a test between the residue account and an
account where the instance boundary itself does the work. We predict the residue account: the
withheld half's advantage should shrink monotonically with `H`.

### Registered before computing: the placebo gate, and how it will be read (2026-09-21)

The registered gate compares an adapter trained on one organization against one trained on
another, on the first organization's held-out refinements. It cannot say on its own that the
*organization* is what the adapters learned. A project, a codebase family or a document type would
all produce the same reading, and this study's own separability probe already reports that two
projects inside one organization separate as well as two organizations do (0.828 and 0.872 within,
against 0.849 across, on matched Python).

**The control.** One organization's projects are split into two halves and each half is written as
its own pseudo-organization, then the registered runner is pointed at the result with nothing else
changed: same windows, same equalisation, same three seeds, same fp32, same crossed interval. The
split is deterministic and unseeded, projects sorted by training-window example count and each
assigned to whichever side is smaller so far, so the partition is a function of the corpus and
cannot be reshuffled until the control behaves. Built: Qt 38 and 36 projects at 4,539 and 4,538
train examples, evaluating on 601 and 415; OpenStack 122 and 124 projects at 2,346 each,
evaluating on 338 and 264.

**How it will be read, fixed here rather than after the numbers land.** The placebo arms evaluate
on roughly half the examples the real arms do, so a placebo interval that covers zero is weaker
evidence than a real interval that excludes it, and "the placebo did not pass" is not by itself the
result. The comparison is between *point estimates at comparable precision*: we report the placebo
contrast beside the cross-organization contrast with both intervals, and read

- a placebo point estimate of the same order as the cross-organization one as evidence that the
  gate responds to any project boundary and the organization is not the unit, whatever either
  interval does;
- a placebo near zero with the cross-organization contrast clearly above it as evidence that the
  organizational boundary is carrying the effect;
- a placebo interval so wide that both readings sit inside it as an underpowered control, reported
  as such, with the pooled dev size the reason.

**What it does not settle.** Within one organization both halves write the same languages, so the
placebo removes the language difference along with the organizational one. It therefore separates
"organization" from "any project boundary" and says nothing about language. The language confound
needs a cross-organization pair that shares a language, which the current two do not: the Qt dev
window holds eight Python examples against OpenStack's 243, so a matched arm is not evaluable on
this pair at all.

### AOSP stopped reviewing in public, and it takes the language-matched arm with it (2026-09-21)

`# research(2026-09)`. The gate compares an OpenStack adapter against a Qt one. The two
organizations barely share a file type, so an adapter that learned nothing but the language would
beat the other's on its own held-out data and pass. The window reports now carry the histogram the
variables table promised: OpenStack's training window is 2,054 Python and 1,184 reStructuredText
of 4,327; Qt's is 4,211 C++, 1,427 qdoc and 807 headers of 8,442. In the dev window Qt holds
**eight** Python examples against OpenStack's 243, so the matched arm cannot be evaluated on this
pair at all.

AOSP was the obvious fix, already fetched, C++ like Qt. It is not available, and the reason is
upstream rather than ours.

| months | merged changes fetched per month | examples built |
|---|---|---|
| 2024-11 to 2025-03 | 684 to 964 | 207 to 450 |
| 2025-04 to 2025-10 | 26 to 63 | 0 to 6 |

`aosp-main` became read-only on **2025-03-27** and all Android development moved to Google's
internal branches; external contributions still reach the public Gerrit, which is the residue the
later months show. The cliff in our own corpus sits exactly there, and it was measured before the
cause was looked up.

**What it costs, in three places.**

1. **RQ1 cannot use AOSP as a third arm.** Its dev window holds three examples. No widening of the
   project list fixes a review process that stopped: the ten projects fetched average one to six
   examples a month since April 2025.
2. **RQ2's AOSP results rest entirely on the period before the change.** They were built with
   `--window all` and are unaffected as measurements, but the organization they describe no longer
   reviews in public at that volume, and the study should say so rather than let a reader assume
   the corpus could be extended.
3. **The sealed test window would be nearly empty for AOSP**, so this is permanent, not a gap to
   wait out.

**What is still available.** Probed directly, three public Gerrit hosts answer and are busy in the
dev window's own months, each returning a full page of merged changes with more behind it where
AOSP returned 43 for the month: Chromium (`chromium/src` dominant, C++), Fuchsia (C++) and Go. Of
the three, Chromium is the natural language-matched partner for Qt on size and language. Whether a
review culture yields *anchored* inline comments at a usable rate is a separate question that only
a build answers, and AOSP's own drop counts are the warning: 15,880 author comments and 7,305
unanchored hunks against 5,133 usable examples. Adding a host is also a corpus-scope decision that
touches the ethics determination, so it is recorded here rather than taken.

### Chromium yields reviewer comments at Qt's rate, and the two live organizations are stable to the seal (2026-09-21)

`# research(2026-09)`. Two measurements, both taken because the AOSP collapse made them necessary.

**The yield a candidate host actually delivers.** Volume is not the quantity the corpus is built
from: AOSP produced 5,133 usable examples while dropping 15,880 author comments and 7,305
unanchored hunks. What matters is inline comments that carry a line anchor and were written by
somebody other than the change owner. Measured directly against the Gerrit API over 2025-10,
nothing written into the corpus:

| host | changes read | anchored comments | by a reviewer | per change |
|---|---|---|---|---|
| chromium-review, `chromium/src` | 25 | 33 | 17 | 0.7 |
| codereview.qt-project.org | 10 | 8 | 5 | 0.5 |

Chromium's review culture yields at least as well as Qt's, and `chromium/src` alone merges
hundreds of changes a month, so a Chromium arm is not volume-limited. Two caveats stand. The
design refuses an organization of one project, since it could not then be told apart from that
project, so a Chromium arm means several of its projects rather than `chromium/src` alone. And
adding a host is a corpus-scope decision that touches the ethics determination, which the report
says is initiated through the institution rather than asserted by the plan.

**The two organizations the study already has are not going the way AOSP went.** Merged changes a
month, from the fetch records, through the last month before the seal:

| | 2024-10 to 2025-03 | 2025-04 to 2025-10 |
|---|---|---|
| Qt | 3,681 to 4,923 | 3,321 to 4,814 |
| OpenStack | 1,175 to 2,480 | 1,746 to 2,771 |

Neither trends down, and neither shows anything like AOSP's ninety-five percent drop. This is a
check on the *sealed* window that does not spend it: the test window cannot be inspected, so the
best available evidence that it will carry data is that change volume is steady right up to its
boundary. It bounds volume only. Whether the content of those months resembles the training
window is a separate question, and the drift probes are what answer it.

### The placebo fires, and rank 256 does not rescue the null arm (2026-09-22, jobs 164557, 164558, 164573)

Registered before these ran: a placebo point estimate of the same order as the cross-organization
one is evidence that the gate responds to any project boundary and the organization is not the
unit, whatever either interval does. It is.

| boundary | contrast | interval |
|---|---|---|
| Qt against OpenStack, three seeds (registered) | +0.0316 | [+0.0089, +0.0567] |
| **Qt's own projects, split in half** | **+0.030** | **[+0.002, +0.060]** |
| the other half of that split | -0.005 | [-0.041, +0.030] |
| OpenStack against Qt, three seeds (registered) | +0.0230 | [+0.0000, +0.0457] |
| **OpenStack's own projects, split in half** | **+0.026** | [-0.021, +0.068] |
| the other half of that split | +0.004 | [-0.040, +0.048] |

A boundary with no organizational meaning reproduces the organizational effect, on both
organizations, at the same magnitude. The outcome-neutral tests pass in every arm, so this is the
apparatus working rather than failing: positive control, manipulation and leakage all hold on each
pseudo-organization.

**Rank 256 answers the capacity objection, and the answer is no.** OpenStack's arm goes from
+0.0230 at the registered rank to +0.007 [-0.019, +0.031]; Qt's holds at +0.033 [+0.005, +0.061]
against +0.0316. Insufficient adapter capacity is not why OpenStack returns no gain, which is the
one legitimate reason to have reached for a larger rank.

**What these are not.** All three ran at a single seed. `SEEDS=1,2,3` in `--export` is parsed by
Slurm as `SEEDS=1` plus two further export items, so the seed list never reached the runner, and
the result files record `seeds: [1]`. Seeds 2 and 3 for all three are queued as their own jobs
(165607 to 165612), and the registered crossed interval needs them before any of this is quotable
as a three-seed reading. The reading rule keys on point estimates and those are already
unambiguous, but the intervals above are single-seed cluster bootstraps, not the registered
crossed ones.

**Triangulation, which is why this is credible now rather than after the reruns.** Three
instruments with no mechanism in common agree. The placebo puts an arbitrary project split at the
organizational effect's magnitude. The separability probe reads two projects inside one
organization as separable as two organizations, 0.828 and 0.872 within against 0.849 across. The
project contrast has qt-creator's adapter beating qtbase's on qt-creator's own refinements by
+0.079, about four times the organizational effect. Style is learnable and it attaches to
codebases; an organization is a bundle of codebases whose coherence varies.

### The placebo at three seeds: it fires on Qt and not on OpenStack (2026-09-22, jobs 165607 to 165611)

The single-seed reading entered above was reported as firing on both organizations. At the
registered three seeds it does not, and the entry above stands as written rather than being
edited, with this as its correction.

Registered rule throughout: pooled estimand, crossed interval, three seeds. Generated with
`scripts/reading.py --registered --markdown` rather than transcribed.

| run | estimand | rule | arm | estimate | interval |
|---|---|---|---|---|---|
| rq1-placebo-qt-seeds.json | pooled | crossed | qt-a | +0.0305 | [+0.0037, +0.0565] |
| rq1-placebo-qt-seeds.json | pooled | crossed | qt-b | +0.0045 | [-0.0350, +0.0438] |
| rq1-placebo-openstack-seeds.json | pooled | crossed | openstack-a | +0.0099 | [-0.0273, +0.0463] |
| rq1-placebo-openstack-seeds.json | pooled | crossed | openstack-b | +0.0013 | [-0.0375, +0.0402] |
| rq1-qtfull-fp32-seeds.json | pooled | crossed | openstack | +0.0230 | [+0.0000, +0.0457] |
| rq1-qtfull-fp32-seeds.json | pooled | crossed | qt | +0.0316 | [+0.0089, +0.0567] |

**Qt's placebo and Qt's organizational effect are indistinguishable.** An arbitrary half of Qt's
own projects reads +0.0305 [+0.0037, +0.0565] where Qt against OpenStack reads +0.0316 [+0.0089,
+0.0567]. Same point estimate to a thousandth, near-coincident intervals, both excluding zero. The
rule registered before the run says a placebo of the same order as the cross-organization contrast
is evidence that the gate responds to any project boundary. For Qt it does.

**OpenStack's placebo does not reproduce.** +0.0099 covering zero, against an organizational
contrast of +0.0230 whose lower bound is exactly 0.0000. Both arms of the placebo cover zero and
the gate verdict is a fail.

**So the two organizations fail the unit assumption differently**, which fits everything else
measured. Qt's projects are separate codebases under one name, so any split of them behaves like
the real boundary. OpenStack's projects are independent enough that splitting them yields nothing,
and its own organizational contrast only just clears zero to begin with. Neither supports the
organization as the unit; only Qt supports "any project boundary would do".

**How the single-seed claim survived long enough to be reported.** The per-seed pooled contrasts
on openstack-a were +0.0265, -0.0166 and +0.0199, a standard deviation of 0.019 on an effect of
0.01. One seed of that is noise reported as signal, which is what the three-seed rule exists to
prevent and why it is registered.

**Recorded about the reporting rather than the result.** The correction above was itself stated
wrongly twice before this entry, both times by reading a truncated console tail and attributing a
rule to numbers whose position in the output was guessed: the change-averaged median-seed figures
were quoted as though they were the registered ones. The artifacts were on disk throughout.
`scripts/reading.py` exists because of it, printing estimand, rule, arm and run beside every
figure and refusing a filter that matches no cell, since empty output reads as no effect rather
than no such cell.

### Rank 256 at three seeds: capacity is not why the null arm is null (2026-09-22, jobs 164573, 165609, 165612)

The conditional analysis pre-commits to rerunning both adapters at rank 256 when an arm returns no
gain, on the argument that LoRA learns less than full fine-tuning and a null at rank 32 is equally
consistent with insufficient capacity. That branch is now executed, at the registered three seeds.
Read with `scripts/reading.py --registered --markdown`.

| run | estimand | rule | arm | estimate | interval |
|---|---|---|---|---|---|
| rq1-r256-seeds.json | pooled | crossed | openstack | +0.0136 | [-0.0100, +0.0360] |
| rq1-r256-seeds.json | pooled | crossed | qt | +0.0309 | [+0.0068, +0.0567] |
| rq1-qtfull-fp32-seeds.json | pooled | crossed | openstack | +0.0230 | [+0.0000, +0.0457] |
| rq1-qtfull-fp32-seeds.json | pooled | crossed | qt | +0.0316 | [+0.0089, +0.0567] |

Eight times the adapter capacity moves Qt by seven ten-thousandths and moves OpenStack the wrong
way, from a lower bound of exactly zero to one below it. The capacity explanation does not hold,
and the branch closes on evidence rather than on argument.

**The seed spread says the same thing from another angle.** At rank 256, Qt's per-seed pooled
contrasts are +0.0326, +0.0284 and +0.0316, a standard deviation of 0.0018; OpenStack's are
+0.0071, +0.0159 and +0.0177, a standard deviation of 0.0046 on an effect of 0.014. Qt is stable
across seeds at both ranks and OpenStack is not, which is the same asymmetry the placebo found by
a different route.

**Where this leaves the decision tree.** The registered branch fires only when *neither* interval
excludes zero, and the dev reading is mixed, so on the letter of the protocol this rerun was not
required. It was run anyway because the capacity objection applies per arm rather than to the
gate, and a reviewer asking whether OpenStack's null is a capacity artefact deserves a measurement
rather than a reading of the tree. Making the branch per-arm is a protocol amendment that is
legitimate while the test window is sealed and indefensible afterwards; it is recorded here as
open rather than taken.

**Three hardening results now point the same way.** The placebo says an arbitrary project boundary
does what the organizational one does, in Qt. Rank 256 says OpenStack's null is not capacity. The
language histogram says the two organizations barely share a file type and the pair cannot supply
a matched arm. None of them is about the apparatus; all three are about the unit.

### Chromium scoped: five C++ projects clear the rule, and no split of them meets the criteria (2026-09-22)

`datasets/results/host-scoping-chromium.json`, written by `scripts/host_scoping.py` from the raw
counts committed beside it; about 1,050 requests at one a second, nothing written into the corpus.
The selection rule (`host-scoping-chromium/selection-rule.txt`) was written at 21:58 EDT, before any
per-project yield was read: C++ the dominant file type among what sampled human changes touch, and
at least 256 projected examples over the train and dev months (2024-11 to 2025-10, cutoff
2024-11-01). Projected examples are human changes times reviewer-anchored comments per sampled
change times 0.42, which is Qt's 0.219 examples per fetched change over those months (its
examples and fetch records on disk) against its 0.5 comments a change of 2026-09-21. The 0.5
comes from ten changes, so the projections give orders of magnitude and nothing finer.

| project | merged a month | human a month | sampled | reviewer comments a change | C++ share of files | projected train examples |
|---|---|---|---|---|---|---|
| chromium/src | 18,509 | 9,780 | 40 | 1.35 | 0.557 | 55,453 |
| v8/v8 | 818 | 504 | 40 | 1.18 | 0.791 | 2,387 |
| angle/angle | 190 | 140 | 40 | 2.02 | 0.78 | 1,145 |
| chromiumos/platform2 | 247 | 217 | 40 | 0.47 | 0.778 | 467 |
| crashpad/crashpad | 8 | 8 | 4 | 11.0 | 0.933 | 425 |
| openscreen | 4 | 4 | 5 | 0.0 | 0.833 | 0 |

The other eight candidates are not C++ and the rule stops there: devtools-frontend (TypeScript),
catapult and depot_tools (Python), luci-go (Go and TypeScript), crosvm (Rust), and the ChromiumOS
C trees (kernel, ec, depthcharge). A two-week tally of the rest of the host found only small C++
projects (libyuv, libchrome, breakpad, under 30 human changes a month each). chromium/src's row
averages three months (2024-11, 2025-04, 2025-10) counted in sub-month ranges; the others count
all twelve. Human here means an owner that is no service account or roller, which is scoping only:
the pipeline filters no owners, and a roller's change yields nothing once the author filter and the
anchor requirement have run. 47% of chromium/src's merged changes are a roller's.

**The rule admits five projects and the split criteria admit none.** Under `placebo_corpus.py`'s
greedy rule, chromium/src takes a half alone (1 project, 100% of its half's 55,453) and the other
four make 4,424 with v8 at 54%. Without chromium/src, v8 takes a half alone and the other half is
three projects at 2,037, short of OpenStack's smaller half (2,163, from its frozen train split).
No subset of the five passes, and admitting the C trees does not rescue it: the kernel would hold
74% of its half. chromium/src projects twenty-three times the next largest, so every set containing it
fails on share, and every set without it fails on volume. A qualifying Chromium arm needs
chromium/src cut below the project, by directory or component, and that is a design decision
rather than a scoping result.

**chromium/src cannot be fetched by month as the CLI stands.** The host serves at most 10,000
results for one query and then drops `_more_changes` instead of refusing: 2024-11 ended at exactly
10,000, the last updated on the 13th, and a probe past it returns `Cannot go beyond page 100`. A
fetch would have written a month missing its first half and reported success. `fetch_changes` now
asks for anything the query matches at or before the oldest second it received, reading past every
change it was already served at that second, and raises on one it was not (checked live: v8/v8
2025-10 passes, chromium/src 2024-11 raises; the same-second case is tested offline). Collecting chromium/src needs
sub-month queries merged into one snapshot, which waits on the directory decision.

**The collection would be the largest the study has made.** From the same table: the five projects
merge about 237,000 changes over the window, one comments request each, and about 169,000 diff
requests follow from their reviewer comments, about 410,000 requests or nearly five days at one a
second. Without chromium/src it is about 28,000, under eight hours. The design's pacing docstring
treats 70,000 as a full corpus.

**robots.txt, read the same day.** chromium-review serves `User-Agent: * / Disallow: /`, as
android-review does; codereview.qt-project.org serves `Disallow: /` with `Crawl-Delay: 3`, and
review.opendev.org `Crawl-delay: 2`. The pipeline paces all four at one request a second. What this
means for collection is recorded in the re-registration entry of 2026-09-22, not here.
(Noted 2026-11-03: this scoping ran overnight, from the selection rule written on the evening of
2026-09-22 to its artifact stamped early on 2026-09-23, so these reads are the ones the 2026-09-23
entries date to that day.)

**One matching trap for later analyses.** Chromium writes C++ as `.cc` and Qt as `.cpp`; they share
only `.h`. The separability probe and `--content` restrict by suffix, so a Chromium-Qt C++ cell
would match headers alone unless suffixes are mapped to a language first.

Chromium is added to `GERRIT` and `scripts/fetch_chromium.sh` is the resumable driver. It takes the
project set explicitly and refuses to resume a month fetched under a different set. No collection
has started: there is no qualifying project set, and chromium/src cannot be fetched by month. All 1,050 scoping requests were answered, from a workstation.

### RQ1 re-registered around granularity, and Chromium added as a third organization (2026-09-22)

**Decided by AJ.** Of the two framings the hardening results left open, keep the organization and
report three controls against it, or ask at what boundary adaptation transfers, AJ chose the
second, and added Chromium. This entry records the decision and the design; it adds no figure.

**Why the second framing uses every measurement.** The placebo, rank 256 and the language
histogram are each an embarrassment to an organization-level hypothesis and each a datum for a
granularity one. A single-level test cannot tell a project effect from an organization effect,
because an organization's projects are where its adapter's training data comes from. So the
contrast is decomposed: each organization is split in half by the placebo's own rule, and on a
refinement from one half three adapters are scored on the identical example, its own half's, its
sibling half's, and a foreign organization's halves. Own minus sibling is H1; sibling minus
foreign is H2. Neither adapter in H2 has seen the evaluated projects.

**Why Chromium.** H2 is only an organizational test when the two organizations write the same
language, and OpenStack and Qt do not. Qt and Chromium do, so H2 is confirmatory on that pair
alone, with a supplementary estimand on C++ hunks because "both C++" is measured, not assumed. Human-subjects
review is not specific to Chromium: it was deferred for every host on 2026-09-14 and is still due
before submission. **A terms-of-use question found the same day is host-specific and stops
collection.** robots.txt reads `Disallow: /` for all agents on chromium-review, android-review and
codereview.qt-project.org (fetched 2026-09-23); review.opendev.org allows access with
`Crawl-delay: 2`. Google's Terms of Service (effective 2026-07-30) prohibit "using automated means
to access content from any of our services in violation of the machine-readable instructions on
our web pages (for example, robots.txt files that disallow crawling, training, or other
activities)", which reaches the AOSP corpus already collected as well as a Chromium one. No host is
fetched again until AJ decides; nothing collected is deleted. The pipeline's pacing, one request a
second to every host, is also faster than the two and three seconds OpenDev and Qt ask for.

**An independent adversarial review of the first draft returned eleven findings, four blocking,
and all were taken.** The ones that changed the design:

- The pilot predicts the decomposition is underpowered at half-organization size, and a
  non-significant cell cannot carry "an organization adds nothing". So a smallest effect of
  interest is registered (0.01 exact match, the seed-effect bound, fixed before any contrast), and
  a cell is supported, absent (inside the band, two one-sided tests) or inconclusive. Only absence
  supports a negative reading.
- Half-organization adapters train near the 1,800-example setting where the seed effect measured
  0.013, above the 0.01 at which three seeds stop holding nominal, so the registered seed rule
  itself calls for five seeds unless the effect at the half size is bounded below 0.01.
- The pooled estimand would let a difference in how well each half's data teaches survive the
  symmetric design; the halves are now weighted equally and resampled within themselves.
- Chromium could collapse the split: if `chromium/src` holds most of its examples, one half is one
  project. The split now has to qualify (three projects a half, no project over half its half,
  each half at least OpenStack's smaller half), by 2026-10-23, or H2 has no confirmatory cell and
  is reported as exploratory.
- Bonferroni was replaced by Holm, which dominates it, and the family-wise level stated in the
  draft was wrong: two tests at one-sided 0.0125 hold 0.025, not 0.05.
- The two hypotheses share the sibling adapter with opposite signs, so they are bootstrapped on
  the same draws and the share of draws in each reading is reported.

**The rank branch is amended in the same change.** It fired only when neither organization
excluded zero, so a per-arm capacity artefact was never checked, and "if rank 256 also produces no
gain" left open a second look that could turn a fail into a pass. Rank 256 now runs on the whole
grid, is a supplementary analysis in ICH E9(R1)'s sense (a different estimand, "given lower
priority"), never changes a verdict, and a negative reading needs absence at both ranks.

**Recorded rather than taken:** `crossed_bootstrap` draws one seed index for every adapter in a
contrast although the adapters are independent training runs. That was already true of the
registered gate; it is to be measured against the coverage simulation before Stage 1.

Design of record: `docs/superpowers/specs/2026-09-22-granularity-redesign.md`. The gate as code:
`sphragis/experiment/decomposition.py`, beside the unchanged `walk.gate`.

### The seed effect at the half size is above 0.01, so the decomposition runs at five seeds (2026-09-23)

The registered seed rule says three seeds up to a seed main effect of 0.01 and five above it. It
was measured at 0.000 on the full organizations and 0.013 at about 1,800 examples; the
re-registration trains on halves, so the rule has to be read at the half size. The three-seed
placebo runs already are that measurement: OpenStack's halves trained on 2,157 and 2,159 examples,
at the size every half-adapter will train on, and Qt's on 4,205 and 4,206. Read with
`scripts/seed_effect.py` over each placebo's three single-seed runs.

| placebo | sigma_b | one-sided 95% upper bound | artifact |
|---|---|---|---|
| OpenStack halves | 0.0106 | 0.086 | `seed-effect-placebo-openstack.json` |
| Qt halves | 0.0148 | 0.084 | `seed-effect-placebo-qt.json` |

Both point estimates are above 0.01, so **five seeds**, by the rule fixed before either run. The
upper bounds are wide because two contrasts of three seeds each give two degrees of freedom, which
is itself the reason not to rest a three-seed decision on them. This is the case the spec named:
three seeds only if the effect at the half size is bounded below 0.01, and it is not.

### Sibling-half leakage is below the registered threshold on the dev window (2026-09-23)

H2 would credit the organization with shared boilerplate if a sibling half's training data
already held near-copies of the evaluated half's refinements. `scripts/sibling_leakage.py`
assigns halves exactly as the placebo does and measures, for each half's dev window, the share of
examples whose closest training example reaches a Jaccard threshold: from its own half's train
window, its sibling's, and the foreign organization's. Generated from
`datasets/results/sibling-leakage.json`.

| evaluated half | dev examples | own J>=0.7 | sibling J>=0.7 | foreign J>=0.7 | own J>=0.5 | sibling J>=0.5 | foreign J>=0.5 |
|---|---|---|---|---|---|---|---|
| openstack-a | 300 | 0.0033 | 0.0000 | 0.0033 | 0.0133 | 0.0000 | 0.0033 |
| openstack-b | 251 | 0.0159 | 0.0080 | 0.0000 | 0.0239 | 0.0159 | 0.0000 |
| qt-a | 568 | 0.0018 | 0.0018 | 0.0000 | 0.0070 | 0.0035 | 0.0000 |
| qt-b | 372 | 0.0081 | 0.0000 | 0.0000 | 0.0296 | 0.0054 | 0.0000 |

Every sibling rate is at or below the same half's own rate, and all are below the registered 2%
at Jaccard 0.7, so shared boilerplate is not what a sibling adapter would be credited with on the
dev window. The check is registered for the test window and runs again there.

### The gate's stratified interval holds nominal at both Holm levels, in H2's regime (2026-09-23)

`scripts/crossed_coverage.py --strata 2` simulates the interval the decomposition gate reads: two
equally weighted strata, changes resampled within each, five seeds, 4,000 trials a cell (Monte
Carlo error about 0.002 at the 0.0125 level). One-sided false-positive rate, the lower bound above
zero under a true null, beside the unstratified crossed interval on the same runs. Generated from
`stratified-coverage-0.975.json` and `stratified-coverage-0.95.json`.

| level | nominal | sigma_b | stratified | crossed |
|---|---|---|---|---|
| 0.975 | 0.0125 | 0.0 | 0.0105 | 0.0100 |
| 0.975 | 0.0125 | 0.005 | 0.0112 | 0.0110 |
| 0.975 | 0.0125 | 0.01 | 0.0145 | 0.0150 |
| 0.975 | 0.0125 | 0.02 | 0.0132 | 0.0130 |
| 0.95 | 0.025 | 0.0 | 0.0222 | 0.0208 |
| 0.95 | 0.025 | 0.005 | 0.0230 | 0.0222 |
| 0.95 | 0.025 | 0.01 | 0.0238 | 0.0230 |
| 0.95 | 0.025 | 0.02 | 0.0260 | 0.0257 |

Within Monte Carlo error of nominal at both levels up to a seed effect of 0.02. **These runs are
H2's regime** (equal halves, the same treatment arm in both), as the re-review pointed out. H1's
second half swaps treatment and control, so an adapter-level seed shift enters the two halves
with opposite signs; that regime (`--flip-second`) is measured next, before the report states a
coverage for H1.

### At the test window's size each H1 cell detects about three exact-match points, and absence is out of reach (2026-09-23)

`scripts/decomposition_sensitivity.py` simulates one H1 cell as the gate reads it: the placebo's
own-against-sibling contrast on each half as the variance model, the test window's projected
changes split between the halves in their dev-window proportion, five seeds at each
organization's half-size seed effect, and the stratified crossed interval. Marginal power
0.928 per cell, so three independent cells pass together about four
times in five. Generated from `decomposition-sensitivity.json` (100 trials a step,
1000 resamples).

| cell | planned changes (halves) | sigma_b | level | detectable effect | null reads absent |
|---|---|---|---|---|---|
| openstack | 814 + 995 | 0.0106 | 0.975 | +0.0273 | 0.000 |
| openstack | 814 + 995 | 0.0106 | 0.95 | +0.0257 | 0.000 |
| qt | 1784 + 1497 | 0.0148 | 0.975 | +0.0283 | 0.000 |
| qt | 1784 + 1497 | 0.0148 | 0.95 | +0.0235 | 0.000 |

**The detectable effect is two to three times the smallest effect of interest, and no null study
in the simulation read absent**: the interval at the test window's size is wider than the
(-0.01, +0.01) band, so a cell can pass or be inconclusive and cannot be absent. The spec named
this case and committed to stating it before the test rather than discovering it after. Every
pre-committed negative reading ("an organization adds nothing", "no transferable style") rests on
absence, so as registered those readings could never be reached. What replaces them is the next
entry. One caveat on the variance model: Qt's placebo halves trained on about 4,200 examples each,
twice the half size every adapter will train at, so Qt's row describes a better-trained adapter's
variance than the design will have.

**H1's own regime holds nominal.** The coverage runs with the second half's arms swapped
(`--flip-second`), as H1 swaps them, so a seed shift enters the halves with opposite signs.
Generated from `stratified-coverage-h1-0.975.json` and `stratified-coverage-h1-0.95.json`.

| level | nominal | sigma_b | stratified |
|---|---|---|---|
| 0.975 | 0.0125 | 0.0 | 0.0155 |
| 0.975 | 0.0125 | 0.005 | 0.0100 |
| 0.975 | 0.0125 | 0.01 | 0.0120 |
| 0.975 | 0.0125 | 0.02 | 0.0107 |
| 0.95 | 0.025 | 0.0 | 0.0257 |
| 0.95 | 0.025 | 0.005 | 0.0245 |
| 0.95 | 0.025 | 0.01 | 0.0205 |
| 0.95 | 0.025 | 0.02 | 0.0213 |

Within Monte Carlo error of nominal at both levels, in both regimes now measured.

### Pooling does not make absence reachable either (2026-09-23)

The registered pooled estimate is sharper than any one cell, so it was the natural home for the
negative readings. Simulated the same way, H1 pooled over openstack, qt with
every half one equally weighted stratum (planned changes [814, 995, 1784, 1497]): a true
null reads absent 0.040 of the time at 97.5% and
0.145 at 95% (`decomposition-sensitivity-pooled.json`). Chromium
would add a third organization and narrow the interval by roughly a further fifth, which does not
change the picture. At this test window, 0.01 is not a resolvable equivalence bound.

**Proposed, not yet registered:** anchor the negative readings to the design's own resolution.
A cell is *bounded* when its interval's upper bound lies below the effect the sensitivity
analysis says that cell detects, a number fixed now, before any test data (Lakens, Scheel and
Isager 2018 list "the effect the study was designed to detect" among the justifications for an
equivalence bound). The substantive SESOI stays reported beside it. A null then reads "no effect as
large as this design was built to detect", which is what the design can actually support.

### A data audit: nearly half of Qt's organizational effect was its lint bot (2026-09-23)

Stage 1's labels were audited before anything else is built on them, in three parts.

**Are the labels real?** A stratified sample of 120 examples (15 per organization, window and placebo
half, one per change, `scripts/label_audit_sample.py`, seed 20260923) was labelled against a
five-class rubric drawn from the refinement-noise literature (Too Noisy To Learn, MSR 2025;
"Rethinking Training Data for Generating Code Review Comments", arXiv 2607.25851): valid, comment
not actionable, rewrite unrelated to the comment, partial, or context-dependent (the right rewrite
needs information the prompt does not carry). **Model-assisted labels, disclosed as such**; a blind
subset goes to AJ for a human agreement figure before any of this is quoted. 92 of 120 valid, 77%
(Wilson 95% [68, 83]); OpenStack 42 of 60 and Qt 50 of 60. The dominant non-valid class is
context-dependent (16), then partial (7), unrelated (4), not actionable (1). CodeReviewer-derived
data measured about 64% valid under a comparable rubric, so the pipeline's existing filters earn
their keep. Because every adapter is scored on the identical examples, noise in held-out labels can
dilute a contrast and cannot manufacture one; noise that differs between training halves is what
the equally weighted two-half design cancels to first order.

**Does the pipeline treat the organizations alike?** Two filters do not.

- *Automated reviewers.* Qt's Sanity Bot posts templated inline comments ("Hint: Trailing
  whitespace", "Hint: Leading tabs", "Hint: WS-only change", "Hint: Flow control keywords must be
  followed by a single space", about 900 of them), which the build keeps as reviewer comments.
  8.1% of Qt's built examples rest on automated comments alone, and none of OpenStack's. A bot
  enforces written rules, the opposite of what the study measures, and it runs on one organization.
- *Rebases.* The label is the hunk that changed from patch set n to n+1, and the build never reads
  the diff's `due_to_rebase` flag. Where the successor revision's `kind` is a rebase or a message
  edit with no code change, the label can only be what the rebase swept in: 0.34% of OpenStack's
  kept examples and 1.65% of Qt's. How many reworked successors also carry rebase edits the REST
  snapshots cannot say; the git route can, and measures it.
- The acknowledgement list misses Gerrit's one-click "Acknowledged" (13 and 6 examples rest on it
  alone).

**What the bot did to the pilot.** Every registered dev-window reading re-read with the examples
whose comments are all automated removed (`scripts/bot_sensitivity.py`, fixed prefix list, same
rows, same crossed interval and pooled estimand):

| run | cell | registered | automated-only removed | share removed |
|---|---|---|---|---|
| organization, rank 32 | openstack | +0.0230 [+0.0000, +0.0458] | +0.0230 [+0.0000, +0.0458] | 0.000 |
| organization, rank 32 | qt | +0.0316 [+0.0089, +0.0562] | +0.0173 [-0.0022, +0.0373] | 0.049 |
| organization, rank 256 | openstack | +0.0136 [-0.0097, +0.0361] | +0.0136 [-0.0097, +0.0361] | 0.000 |
| organization, rank 256 | qt | +0.0309 [+0.0067, +0.0565] | +0.0170 [-0.0044, +0.0384] | 0.049 |
| Qt split in half | qt-a | +0.0305 [+0.0046, +0.0573] | +0.0288 [+0.0019, +0.0555] | 0.044 |
| Qt split in half | qt-b | +0.0045 [-0.0349, +0.0432] | +0.0038 [-0.0363, +0.0429] | 0.056 |
| OpenStack split in half | openstack-a | +0.0099 [-0.0287, +0.0467] | +0.0099 [-0.0287, +0.0467] | 0.000 |
| OpenStack split in half | openstack-b | +0.0013 [-0.0364, +0.0397] | +0.0013 [-0.0364, +0.0397] | 0.000 |

Verdicts: organization, rank 32: mixed → fail; organization, rank 256: mixed → fail; Qt split in half: mixed → mixed; OpenStack split in half: fail → fail.

**Qt's organizational contrast falls from +0.0316 to +0.0173 and no longer excludes zero, at both
ranks, from removing 4.9% of its held-out examples.** An adapter trained on Qt had learned Qt's bot,
which an OpenStack adapter never saw. The placebo barely moves (+0.0305 to +0.0288), because the bot
runs across all of Qt and both halves learned it. So once the artifact is out, **the within-Qt
half-split effect is larger than Qt's cross-organization effect**, which is the granularity
hypothesis read directly off the data. OpenStack has no bot and does not move.

**Consequences, all taken before any test data exists:** automated-reviewer comments are excluded
from the corpus by a registered rule (account type where the host exposes it, the prefix list
otherwise, both reported), successors that are not reworks are dropped, "Acknowledged" joins the
acknowledgement list, and every pilot figure quoted in the Stage 1 report is re-read on the cleaned
corpus. The registered dev-window verdict under the organization gate was already superseded; this
says the part of it that looked strongest was partly an instrument artefact.

### Corpus v2: the audit's rules, applied at the source and to what was already built (2026-09-23)

The fixes are in the builder, so every corpus collected from here on is clean at collection, and in
a new `refine` stage that brings corpora built before them to the same rules from their own
examples and raw snapshots, with nothing refetched.

**Bots are recognised from their source, not from a guessed list.** Identity first: Gerrit tags
service accounts `SERVICE_USER`, and the scrub used to replace every account object with its
pseudonym alone, discarding that tag at ingestion; it now keeps it. Where a host does not expose
the tag, and for corpora collected before, the fallback is each bot's own message templates:
`sphragis/corpus/automated/qt-sanity-bot.json` holds all 101 complaints
`git-hooks/sanitize-commit` posts, extracted from qt/qtrepotools at `309df8d5eefb` by
`scripts/extract_bot_templates.py` (spelling complaints pinned to the exact shape the code writes,
so a reviewer's "a -> b?" is not taken for the bot); Qt's QUIP-23 integration posts one fixed
message on files carrying a `Qt-Security` header; and flake8 output is posted inline on
pyside/pyside-setup. The earlier prefix scan had missed the last two and most of the spelling
complaints. Recognised in Qt's built examples: Qt Sanity Bot 1,347, flake8 lint output 338, Qt QUIP-23 security review integration 54; in OpenStack's, none. Templates match whole
comments. Every recognised string was inspected, and a repeated-text queue of the rest, which a new
bot would surface in, holds only reviewer language.

| organization | built | bot comments removed | examples resting only on bots | rebase-only successor | acknowledgement only | refined |
|---|---|---|---|---|---|---|
| openstack | 5,959 | 0 | 0 | 20 | 13 | 5,926 |
| qt | 11,448 | 1,672 | 1,240 | 189 | 6 | 10,013 |

Refrozen as corpus v2 (the v1 manifests stay in git history, and every earlier result cites them):

| organization | pilot | train | dev |
|---|---|---|---|
| openstack | 600 | 4,304 | 565 |
| qt | 1,134 | 7,456 | 897 |

**Re-read under the registry** rather than the prefix list: Qt's organizational contrast is
+0.0182 [-0.0022, +0.0388] with
0.055 of its held-out examples removed, the same reading as before.

**What else changed with it.** Everything that trains or measures now reads refined examples
through one loader (`sphragis/corpus/load.py`) that refuses a refinement made from other examples
or under other rules; nine scripts had read the built files directly, and a fix that reached only
the CLI would have left them on the old data. A placebo's halves are derived corpora carrying the
rules version they were cut under. The rules version is a digest of the registries and the
acknowledgement list, so it cannot fall behind them. `make data-audit` re-runs this audit on any
corpus and writes `data-audit-<org>.json`. The scrub treats a chained address as one.

**Not yet done:** the pilot adapters were trained on v1, including the bot examples; retraining on
v2 waits on Qt's answer about access, since training is where the Qt data is used again. RQ2's
project corpora are rebuilt from v2 by `project_corpora.py` before its next run.

**Leakage re-measured on v2** (`sibling-leakage.json`, `window-report-*.json` regenerated). OpenStack
train into dev at Jaccard 0.7 is 0.0106, unchanged. Sibling-half rates at Jaccard 0.7:

| evaluated half | own | sibling | foreign |
|---|---|---|---|
| openstack-a | 0.0030 | 0.0060 | qt 0.0000 |
| openstack-b | 0.0137 | 0.0046 | qt 0.0000 |
| qt-a | 0.0055 | 0.0018 | openstack 0.0000 |
| qt-b | 0.0030 | 0.0000 | openstack 0.0000 |

All below 2%. openstack-a's sibling rate exceeds its own half's, so the threshold, not an
ordering between the own half and the sibling, is the property to rely on.

### Correction: every successor is a rework, and corpus v2 is refrozen under the corrected rules (2026-09-23)

**Retracted: the rebase-only-successor finding** in the two entries above (0.34% of OpenStack's
kept examples and 1.65% of Qt's in the audit, 20 and 189 in the v2 table). It was an artifact of
the audit's own lookup, which keyed a change's revisions on its Change-Id. A cherry-pick carries
the Change-Id to another branch, so a stable-branch copy that was only rebased lent its kind to
the original. Resolved per change (by number, else by Change-Id, project and creation time
together), every OpenStack successor and 11,444 of Qt's 11,448 are reworks; the other 4 are
changes that cannot be told apart and are kept and counted. The rule stays as a guard, and now
removes nothing. A review of the v2 branch caught it. Rebase edits carried inside a
reworked successor remain the open question the audit entry names.

**Two more corrections from that review.** A comment is automated only when every paragraph of it
matches a template, since the Sanity Bot joins its complaints for one line with a blank line;
and the Sanity Bot's templates are the union over every version of its hook in effect across the
corpus span, not the current version alone.

| organization | built | bot comments removed | examples resting only on bots | acknowledgement only | refined |
|---|---|---|---|---|---|
| openstack | 5,959 | 0 | 0 | 13 | 5,946 |
| qt | 11,448 | 1,747 | 1,304 | 6 | 10,138 |

Recognised in Qt: Qt Sanity Bot 1,355, flake8 lint output 338, Qt QUIP-23 security review
integration 54 (`data-audit-qt.json`).

Refrozen as corpus v2 under these rules; the manifests of the entry above are replaced, and each
manifest now records the build and label rule digests, which `verify` checks:

| organization | pilot | train | dev |
|---|---|---|---|
| openstack | 600 | 4,322 | 565 |
| qt | 1,146 | 7,563 | 897 |

**Re-read.** Qt's organizational contrast without automated examples is +0.0171
[-0.0034, +0.0374] (5.7% of its held-out examples removed), against +0.0316 [+0.0089, +0.0562]
as registered; at rank 256, +0.0164 [-0.0051, +0.0384]. Qt's firing placebo half, qt-a, is
+0.0288 [+0.0019, +0.0555] without them. The finding of the audit entry stands: nearly half of
Qt's organizational effect was its lint bot, and the half-split survives
(`bot-sensitivity-*.json`). OpenStack train into dev at Jaccard 0.7 is 1.06%, unchanged
(`window-report-openstack.json`).

**Leakage re-measured** (`sibling-leakage.json`), Jaccard 0.7:

| evaluated half | own | sibling | foreign |
|---|---|---|---|
| openstack-a | 0.0031 | 0.0031 | qt 0.0000 |
| openstack-b | 0.0132 | 0.0088 | qt 0.0000 |
| qt-a | 0.0020 | 0.0020 | openstack 0.0000 |
| qt-b | 0.0079 | 0.0000 | openstack 0.0000 |

All below 2%. The v2 entry's remark that openstack-a's sibling rate exceeded its
own was read from the refinement that dropped the 20 examples in error, and does not survive:
the two are equal. The threshold remains the property to rely on, not the ordering.

**AOSP audited the same way** before RQ2 trains on it (`data-audit-aosp.json`): 5,133 built,
no comment matching a registered bot, every successor a rework, and a repeated-text queue holding
only reviewer language (a one-word typo note on 25 changes, a year on 24). 5,130 refined.

**The build and the label rules are now separate stages with separate digests.** Review of the
fixes found that the build applied the bot templates and the successor rule that `refine` applies
too, and that a change to the build's own rules moved one rules version while `refine` re-ran
only the label rules: a refreeze would have certified the old build's output, a new bot template
would have meant refetching every organization, and `refine`, which only removes, could not undo a
build that had removed too much. The build now keeps only what needs the network or the comment's
author (the author, service-account and acknowledgement filters, well-posedness, the scrub) and
records the build rules each month was built under; every label rule is `refine`'s, and a change
to one is a re-refine from disk. The loader refuses a month built under other build rules, and
each manifest records both digests for `verify`.

The months on disk were built before the build recorded anything, so they were accepted once
without a rebuild (`python -m sphragis.corpus stamp`, limited to the 54 snapshots listed in
`sphragis/corpus/stamped-months.json` and to the build rules named there), on this evidence:
every month's drop profile carries exactly the drop reasons of the build that added the
well-posedness filter, and that filter and the fetchers are unchanged since; that build applied
neither the bot templates nor the successor rule, so `refine` applies both to what it kept, and
its acknowledgement list lacks only "Acknowledged", which `refine` adds; the build's other later
additions are the service-account filter, which the raw snapshots give nothing to act on (they hold no account
tags), and the change number, which names a change and removes none; and the scrub's one change,
chained addresses, is reapplied by `refine` as a sweep of domains left behind a pseudonym (one
AOSP comment). One month differs: Qt's 2024-10 was built before prompt context was added, and its
582 examples carry none. They are the same examples with the same text; context is in no prompt;
the month is the pilot window, which no contrast trains or evaluates on; the contamination
battery refuses a row without context and the label-audit sample draws from train and dev. The
stamp records the count in that month's build record.

**Files handed to a job by path now fail closed.** Project, client, contamination and planted
corpora are cut with a record of the rules, their hash and the sources they came from beside each
file, and every job that reads one (the client runs, the project and calibration contrasts, the
contamination battery, the pilot replay and the prompt probe) refuses a file without a matching
record, or one whose source has since moved or gone stale; `--legacy-corpus` (`LEGACY_CORPUS=1`
in the sbatch scripts) reads an older one to reproduce an earlier result, and the output records
it. Every corpus root's files are now ignored by an
allowlist, manifests and seals excepted, so a later stage's text cannot be committed by omission.

**Open.** The committed contamination results carry the scored half of each example's rewrite as
`reference` text, so code from the corpus is in git; it predates these rules and stays until the
battery can be re-read from example ids and hashes, which it must before the repository is public.

### Label audit v2: two blind model raters agree at kappa 0.56, and validity does not differ between the units a contrast compares (2026-09-23)

The first audit's context-dependent class folded two questions together: whether the request can
be understood from what the example shows, and whether the rewrite uses names the example does not
show. A clear request answered with a project's own constant is a valid label that no prompt alone
reproduces, which is house-style knowledge an adapter can learn, not label noise. Rubric version 2
asks the two separately (`scripts/label_audit/rubric.md`).

A fresh sample of 384 refined v2 examples, 48 per organization, window and placebo half, one per
change (`label_audit_sample.py`, seed 20260923), was blinded under neutral ids in a seeded order
with the organization, project, window and half removed (`label_audit_blind.py`). Two model raters
labelled every item alone, blind to each other: rater A on Claude Opus 5.5, rater B on Claude
Sonnet 5 (`scripts/label_audit/rater-prompt.md`). The rubric's worked example is item-001, which is
excluded from every figure. A first run of rater B split its batches across copies of itself and
was lost before it was committed; it is not reported, and the run below was one rater under an
added rule against delegation.

Over 383 items (`label-audit-v2.json`): the label agrees on 86.4% of items, Cohen's kappa 0.557
[0.454, 0.652]; the outside-names question on 94.8%, kappa 0.825 [0.745, 0.894]. The main
disagreement is one boundary: 19 items rater A read as partial and rater B as valid, against 5 the
other way. For comparison, two human raters reached 0.758 on 383 comment-generation pairs
(arXiv 2607.25851) and 0.56 independently on a nine-label taxonomy (arXiv 2604.23667).

Validity does not differ between the units a contrast compares. Share valid, 95% Wilson interval:

| rater | openstack | qt | openstack-a | openstack-b | qt-a | qt-b |
|---|---|---|---|---|---|---|
| A | 0.827 [0.767, 0.874] | 0.797 [0.734, 0.848] | 0.802 | 0.853 | 0.802 | 0.792 |
| B | 0.848 [0.790, 0.892] | 0.839 [0.780, 0.884] | 0.854 | 0.842 | 0.875 | 0.802 |

Every interval overlaps every other, so label noise is no route by which an organization or a half
would read as having a style it does not have. A human's blind check of rater A is in progress;
the human-to-model kappa is what decides how far these model labels can be relied on.

### The audit's kappa is the prevalence paradox: AC1 0.853, and the raters part mostly on whether an item is valid (2026-09-23)

Rater A calls 311 of 383 items valid and rater B 323, so both raters' marginals sit on one label
and chance agreement under kappa is high. That depresses kappa at high raw agreement (Feinstein and
Cicchetti 1990), which is why kappa is reported beside raw agreement and a paradox-resistant
coefficient rather than alone (James, LREC 2026, arXiv 2603.06865). Gwet's AC1 takes chance
agreement over the whole five-label scale (Gwet 2008). Same items, same bootstrap seed, so the
kappa intervals reproduce byte for byte (`label-audit-v2.json`, regenerated):

| question | raw | kappa | AC1 |
|---|---|---|---|
| label | 0.864 | 0.557 [0.454, 0.652] | 0.853 [0.813, 0.890] |
| outside names | 0.948 | 0.825 [0.745, 0.894] | 0.926 [0.890, 0.956] |

Specific agreement per label, 2 n_kk / (n_k by A + n_k by B), says where the raters part:

| label | A | B | specific agreement |
|---|---|---|---|
| valid | 311 | 323 | 0.937 |
| non_actionable | 6 | 9 | 0.800 |
| unrelated_rewrite | 10 | 11 | 0.476 |
| partial | 42 | 20 | 0.484 |
| context_dependent | 14 | 20 | 0.471 |

Most disagreements are valid against some other label, the partial-against-valid boundary
above most of all, and the non-valid labels rarely trade among themselves. Collapsed to the
question the corpus depends on, valid or not, the raters reach kappa 0.635 [0.525, 0.730] and AC1
0.854 [0.804, 0.897] (`valid_vs_rest` in the artifact). The human check is read with all three
coefficients, the collapse and specific agreement, and the Stage 1 report quotes AC1 beside kappa.
Model raters with a human check are a design MSR has seen: Ahmed et al. (MSR 2025,
arXiv 2408.05534) found model-model agreement predicts human-model agreement and used it to
decide whether a task suits model raters; their further step, choosing items by model
confidence, is not used here.

### Both corpus v2 manifests reproduce from the refined examples (2026-09-23)

The build and refine rule digests make a month built or refined under other code unreadable, but
dedup and split sit under neither, so a change to either would leave the frozen windows intact and
`verify` clean: the failure that let Qt verify at 10,695 while the pipeline yielded 10,692.
`verify --reproduce` reruns dedup and split in memory from the refined examples and compares every
window byte for byte with its frozen split file, over every window either side names, and the
dedup counts with the manifest. Comparing ids alone would pass a dedup that kept a different copy
of an id, and comparing only the rerun's windows would pass one dropped from the bounds (both
found in review). On the corpus v2 data, OpenStack and Qt both reproduce byte for byte. The check takes minutes on Qt, so it is a flag rather than the default.

### A rebased test reached chromium-review; the suite is now offline and REST refuses unpermitted hosts (2026-09-23)

**What happened.** #35 gave Chromium a REST host. #39's test that an organization without one is
not fetched over REST (`fetch --org chromium`) therefore stopped being refused once #39 was rebased
onto #35, and ran a real fetch. Two local `make verify` runs in #39's worktree each sent at least
one request for `status:merged after:2025-10-01 before:2025-11-01` to
`chromium-review.googlesource.com/changes/`. How many attempts each made, and what came back, was
not recorded and cannot be reconstructed: the retry budget bounds one URL's attempts, not a
run's, and the second run held a connection for about eleven minutes before it was killed. No snapshot from the test
survives: pytest keeps its recent runs' temporary directories, and none holds one (checked). Writing
the guard's own test first then opened one TCP connection to a Google address (no request sent)
and made one DNS lookup. The rebased branch was never pushed, so CI sent nothing. This is a breach
of the collection stop of 2026-09-22, caused by an unfaked network path in a test.

Review of the fix found two more departures from the hosts' terms. `scripts/resume_when_allowed.sh
qt` probes codereview.qt-project.org with curl outside the transport; it was not running (checked:
no process, crontab or tmux session). And the REST transport paced review.opendev.org at the CLI's
1 s default, below the Crawl-delay of 2 its robots.txt asks for; the earlier builds this log
records ran at about 20 and then 5 requests a second (2026-09-15), so the OpenStack corpus was
collected well above the requested rate throughout.

**What changed.** The test suite refuses connections, datagrams and messages to any address but
loopback, and forward and reverse name lookups of remote hosts, from collection onward
(`tests/conftest.py`). It raises an error the transport cannot mistake for a retryable 503, fails
the test that tried even when its code catches the refusal, and fails the run when a refusal is
caught outside any test. Subprocesses and raw `_socket` calls are outside that guard; the suite
passes under `unshare -n`. The REST transport refuses any host not in
`REST_PERMITTED`, before a connection opens, and names the reason each permitted host may be
called: only review.opendev.org, whose robots.txt allows `/changes/`. android-review,
chromium-review and codereview.qt-project.org are refused, which enforces in code the stop that was
until now a decision in this log. `fetch`, `build` and the Chromium scoping script all go through
that transport; the resume script refuses the same three organizations before its first request.
Each permitted host records its crawl delay, and the transport paces by host name, retries
included, never faster than it.

### FDLoRA's implementation, corrected before it ran: what job 183579 would have measured wrong (2026-09-23)

An independent review of PR #36 found the round-0 average (Algorithm 1, line 7) was computed
per source rather than over every client the plan builds, before job 183579 reached its queue
slot. The paper's N is every client the server sees; this repository's `sources` name separate
simulated federations for the attack scripts, and the two are not the same population. Fixed by
flattening `plan` into one list before Stage 1 runs and averaging over all of it, so `theta_s0` is
one value shared across every client regardless of source. Job 183579 was cancelled as invalid
before it produced a result; nothing from it is quoted anywhere.

**Registered before the next job: when the withheld half is read.** `-local` is saved as of a
client's most recent sync, or its Stage 1 value if `--sync-period` never fired. When the final
round is itself a sync round, that value is identical to the transmitted global by construction --
correct and intended only at the deliberate synchronous `--sync-period 1` endpoint, where every
round syncs and the collision is the point. The default job's first choice, `ROUNDS=6
SYNC_PERIOD=3`, hit the same construction by coincidence (6 is a multiple of 3), which would have
made its withheld/transmitted comparison vacuous without saying so. `scripts/fdlora_schedule.py`
now refuses any `rounds`/`sync_period` pair where the last round syncs unless `--allow-final-sync`
states the collision is intended, and the default `SYNC_PERIOD` moves to 5 -- the paper's own
tested value that does not divide 6, so the withheld half is read one round after its last sync
rather than the round it was just overwritten in.

**Recorded as a limitation rather than resolved by a claim the code does not support.** The
docstring previously called training each client's global module independently across rounds,
rather than simulating the paper's real per-round outer aggregation (Nesterov momentum over every
client's change, Algorithm 1 lines 17-18), "the conservative direction... it can only overstate
what a real, further-averaged deployment would leak." That claim does not hold: in the real
algorithm the server can subtract its previous global from what it receives and recover each
client's K-epoch change, T times over, so the paper's own per-client contribution is bounded by
roughly `inner_steps` epochs from a shared seed. This script's saved global module instead carries
roughly `rounds * inner_steps` continuous epochs, uninterrupted by any outer step. A difference in
measured leakage against FedDPA may therefore reflect this length gap rather than the schedule,
and the comparison is not compute-matched. The docstring now calls it what it is -- an upper bound
confounded by training length -- and drops "conservative": overstating leakage is not a safe
direction for a measurement that is looking for leakage, it is a bias toward the hypothesis.
Implementing the real outer step (rounds outer, clients inner, one Nesterov update a round over
every client's change, each round's upload saved) is the fix that removes the confound; it is not
done here.

**Also fixed, found by the same review:** the adapter-shape naming guard in
`sphragis/experiment/cluster-env.sh` classified a selector by testing it as a glob pattern against
a synthetic placeholder name (`a-c0`, `a-c0-local`, `a-c0-p0`), which a selector spelled without
the assumed hyphen (`*local`, `*-local*`) or scoped to an organization prefix (`aosp-*`) could
defeat: `*local` matched none of the placeholders' suffix-based case arms, so it fell through to
the unsuffixed transmitted name while actually selecting only the withheld adapters -- a silent
mislabeling where `main`'s original two-shape version had refused the same pattern outright. The
guard now globs the real client directories the selector resolves to and classifies each match by
its own suffix, so the result depends on what is actually on disk rather than on the selector's
spelling.

### The review UIs are closed to crawlers and the git hosts are not: a NoteDb route, checked against the REST corpus (2026-09-23, rerun 2026-09-25)

`# research(2026-09)`. `scripts/notedb_parity.py` fetches every change NoteDb records as submitted
in 2024-11 and 2025-01 on AOSP's `platform/hardware/interfaces`, over git and on every branch,
builds them with the same `build_from_change` as the REST corpus, and compares the two into
`datasets/results/notedb-parity-aosp.json`. The artifact was regenerated on 2026-09-25 from the
branch as reviewed: the enumeration, field, example, rebase and timing figures below are from that
run, and figures from earlier runs are dated where they appear. The first run's (2026-09-23, `main`
only) are superseded.

**Why a second route.** The robots.txt of android-review, chromium-review and
codereview.qt-project.org is `Disallow: /` as read on 2026-09-23, and Google's terms forbid
automated access that violates robots.txt, so REST collection from those three hosts stopped. The
git hosts behind the first two, android.googlesource.com and chromium.googlesource.com, disallow
only some gitiles web views (`+log`, `+blame`, `+archive`, `?format=JSON` and `TEXT`); the git fetch
paths are allowed. Gerrit 3.x keeps the review record in the repository as NoteDb:
`refs/changes/NN/<n>/meta` is a commit chain whose footers carry status, patch sets and votes, and
whose tip tree is a notes map of per-patch-set JSON holding the inline comments with their ranges,
authors and patch sets. `GIT_PERMITTED` lists the git hosts the route may contact: AOSP's is
permitted; Chromium's is not until its maintainers answer.

**Probes.** `ls-remote` on hardware/interfaces lists change 2923712's patch sets and meta ref, and
its fetched notes carry the comment our REST-built example holds. v8/v8 serves meta refs too. A
wildcard `ls-remote` over chromium/src timed out, so Chromium changes are found from its branch
history instead: the one commit fetched from chromium/src (`refs/branch-heads/6099`, committed
2024-10-01, depth 1, no trees) carries `Reviewed-on:
https://chromium-review.googlesource.com/c/chromium/src/+/5901656`. AOSP's commits carry no such
trailer, so every AOSP candidate is mapped to its change through the patch-set refs.

**How a month is enumerated.** The REST query (`status:merged` with a date range) has no branch
filter, so the git route reads every branch too: `refs/heads/*`, and `refs/branch-heads/*` for
Chromium. Each branch's tip is read first, in a throwaway repository; a branch whose tip predates
the month's slack cannot hold a candidate and is not walked (461 of the 516 listed, leaving 55).
Candidates are the walked branches' commits whose committer date falls from `SLACK_DAYS` before the
month to its end. They map to changes by `Reviewed-on:` (Chromium) or by joining their ids against a
`refs/changes/*` listing (AOSP). A change belongs to the month in which NoteDb records its
submission. Commit dates cannot decide that, because AOSP merges the uploaded commit unchanged, so
its date is the upload's. Of the 9,645 `main` changes in the AOSP REST corpus, 191 merged more than
14 days after their final upload and 26 more than 90, so AOSP's slack is 90 days.

**The seal.** A change is collected only if its whole review record predates the test window.
Before anything else about a candidate is fetched, the tip of its meta ref is fetched alone
(depth 1, commit only), and a change last updated at or after 2025-11-01 is dropped and counted
(`touches_test_window`: 1 on this sample). The full record is then fetched by that probed commit
id, never by ref name, and checked again after it is read, so a change updated between the probe
and the fetch, or a rerun over a kept repository, cannot bring window-dated text in. This mirrors
REST, whose month query filters by last update and so never returns a change updated in a sealed
month.

**Diffs are Gerrit's, reproduced.** The REST build cut hunks from Gerrit's `/diff`, whose default
whitespace mode is `IGNORE_LEADING_AND_TRAILING` (JGit's `WS_IGNORE_CHANGE`) and whose algorithm is
JGit's HistogramDiff with a Myers fallback. Git's own histogram diff split one change's hunks
differently from Gerrit on this sample, and no combination of git's options reproduced Gerrit's, so
`sphragis/corpus/gerrit_diff.py` ports JGit's diff and Gerrit's content blocks. It reproduces the
captured review.opendev.org payload block for block. `tests/fixtures/jgit_edits.json` holds 73
cases, 28 through the Myers fallback, and `scripts/jgit_fixtures.py` rederives every one from
JGit 7.8.0 (jar sha256 recorded; `--check` reproduces the file). Three of them are cases where JGit
agrees with the port's Myers bounds handling and not with the idiomatic variant, which the first 70
could not tell apart.

**Successor kind, computed.** REST rows carry each revision's `kind`, and `refine` drops an example
whose next patch set is not a rework. The git route computes `kind` with Gerrit's definitions:
NO_CHANGE and NO_CODE_CHANGE when the trees match over parents with the same trees, and a trivial
rebase when replaying the predecessor onto the successor's parent (`git merge-tree`) reproduces the
successor's tree. A replay the objects cannot support is counted (`kind_unverified`, none on this
sample) and read as REWORK, which keeps the example. Gerrit compares the parents' trees, not their
ids. Before that fix, an earlier rerun the same day read 12 revisions that REST records as
NO_CHANGE (10) or NO_CODE_CHANGE (2) as trivial rebases; that run's artifact was overwritten.
MERGE_FIRST_PARENT_UPDATE is not attempted.

**Parity, from the artifact.**

| | REST | git | both | REST only | git only |
|---|---|---|---|---|---|
| 2024-11 | 113 | 116 | 113 | 0 | 3 |
| 2025-01 | 158 | 152 | 151 | 7 | 1 |

Each difference has one explanation:

- 3 REST-only changes merged in another month and were last updated in this one.
- 4 REST-only changes were merged into temporary branches (`snap-temp-*`, `sparse-*`) that the host
  no longer lists, so no git route can reach them; REST keeps their review records. The artifact
  labels them `branch_not_read`.
- The 4 git-only changes are the converse of the first: REST filed them under their later update's
  month.

Reading `main` alone had missed 63 of the 271 REST changes in this sample (the 2026-09-23 run).

On the 264 changes both hold, every field REST stored and NoteDb can state agrees: 17 change fields,
and 831 revisions' number, creation time, uploader, ref, branch and kind, with owners and submitters
as the same salted pseudonyms. Hashtags agree as a set: REST returns them in hash-set order, which
differs between changes with identical footers. `files`, counted with git's histogram algorithm
because its default Myers counts disagreed with REST, matches REST's `insertions`/`deletions` on 181
changes. Of the other 83, 79 are changes whose own commit is a merge, and 4 differ for a reason the
comparison does not classify.

Examples, 164 on each side with the same ids:

- Against the REST examples as built, 160 are identical. The other 4 each keep a one-click
  "Acknowledged" the build now drops: the REST examples were built before that rule and stamped
  once, and `refine` removes it.
- Against the refined corpora, the ones that train, 163 are identical. The last differs only in one
  @-mention's pseudonym: the REST corpus's came from the older scrub, which hashed part of a
  chained address, and `refine` removes the leftover domain but cannot rehash without the raw text.

**Fields NoteDb cannot supply** (`notedb.GAPS`, carried in every snapshot record):

- the change-level `insertions`/`deletions`, replaced by `files`;
- attention set and comment counts;
- `change_message_id` on comments;
- account tags, so the build's service-user rule cannot fire on git rows; the bot templates in
  `refine` still apply.

Nothing under `sphragis/` or `scripts/` reads any of them. Diffs are stored with the change, so a
NoteDb build makes no request. Two fields exist for the component mapping stage:

- `merged_commit`, the commit on the branch that carries the change;
- `files`, path to `lines_inserted`/`lines_deleted` against its first parent.

Each revision also records `parents`. A git-route month records the digest of the fetch code
(`FETCH_RULES`), and the loader refuses one fetched under other code. An organization's months are
all fetched by one route unless `--allow-mixed-routes` says otherwise, since REST files a change by
its last update and the git route by its submission.

**Rebase edits.** Between patch sets n and n+1 a rebase can sweep upstream edits into the diff that
labels an example. Gerrit marks such edits `due_to_rebase` and `hunks_from_diff` ignores the flag.
The port reproduces Gerrit's attribution: an edit is due to the rebase when it equals one of the
parents' own edits, carried into each patch set's coordinates, where a parent edit the change's own
edits touch is left unattributed. On the sample:

- 60 of the 164 examples sit on a rebase step (the two patch sets have different parents).
- None of their hunks is attributed to the rebase. One overlaps an upstream edit under a looser
  test.
- 27 of 813 edit blocks in these diffs are marked. In the 35 rebased file steps, 38 of the parents'
  53 edits were placed and 15 collided with the author's own.
- Every successor is REWORK, by REST's `kind` and by the git route's.

The build reads the flag on neither route. Dropping a marked hunk only where the git route built a
month would build two organizations under different rules, the asymmetry the data audit exists to
remove, and would change the build rules every month on disk was built and stamped under. On this
sample such a drop would remove nothing (`with_rebase_edit_drop` in the artifact). Whether rebase
edits leave the label is a rule for every organization at once, and the REST snapshots do not hold
the diffs to apply it.

**What the route changes about windows.** Windows are assigned by creation time on both routes, so
a change lands in the same window either way. Only the month a change is filed under differs: 322
of 12,145 merged AOSP changes (2.65%) were last updated in a later month than they merged.
`scripts/censoring.py` models the creation-to-last-update lag and would need the submission time
for an organization fetched this way. Exposures REST did not have, all into a scratch repository
that is deleted with the run:

- The history fetch transfers every walked branch's commits up to its tip, merges after the month
  included; enumeration parses only the commits inside the month's range.
- The seal's probe transfers the newest meta commit of a change updated in the window (its latest
  change message), read for its date and discarded.
- AOSP's ref listing names every change number in the project.

**Found while building it.** Each of these failures was silent or looked like a host problem, and
each is now a test:

- A filtered fetch records its filter as the remote default, so the meta fetch silently arrived
  without note blobs. The route now clears the recorded filter after each fetch.
- A depth fetch into a shallow repository marks a held parent shallow, which cut 107 commits out of
  every later walk of `main` and a rerun's changes from 536 to 430. Marks whose parents are held
  are now removed.
- `git cat-file --batch` reports a missing object as a line rather than an error, and the reader
  had skipped it. It now raises.
- A bare repository reads `HEAD:.mailmap` for a log and `.gitattributes` from HEAD's tree for a
  diff. Reading every branch fetched the one HEAD named, commits only, so every such command failed
  on a lazy fetch. HEAD now names a ref no fetch writes, and no command reads a mailmap.
- A shallow-since fetch over every branch at once was refused by the host when dormant branches
  were included, and probing the tips inside the walked repository left shallow marks a later walk
  tripped on. The tips are now read in a throwaway repository and dormant branches are not walked.

**Requests.** All paced at one a second or the host's crawl delay, whichever is longer; a git fetch
is several HTTP requests and is billed for all of them. A command that fails for a transient reason
(a connection that never opened or dropped, a 5xx server error) is retried twice, after 30 s and
120 s, each try paced and ledgered; a 403 or 429 refusal is never retried. By the local run
ledgers, three of the day's runs needed a retry for blob or history fetches.

- 2026-09-23, first run: android.googlesource.com, 20 fetches and 66 HTTP requests, 3 of them
  entered by hand for one untraced lazy fetch during manual inspection, plus 7 fetches and 21
  requests for one end-to-end run of `fetch --via git` and `build` over 2024-11 (a check, not kept
  as an artifact); chromium.googlesource.com, 1 fetch, 3 requests.
  (Noted 2026-11-03: the two ref listings under **Probes**, on v8/v8 and on chromium/src, also
  reached chromium.googlesource.com and are not counted here.)
- 2026-09-25, rerun: android.googlesource.com only. The artifact's run made 26 operations and 62
  HTTP requests. Counting the attempts that failed on the bugs above and the diagnostic runs, the
  day's run ledgers (kept locally, not committed: they are per-run scratch output) hold 155
  operations and 411 HTTP requests; the first failed attempt's ledger was
  deleted with its scratch directory before ledgers were kept, and it made one ref listing and one
  refused history fetch.
- Nothing else was contacted by the route. Separately, at about 15:05 EDT on 2026-09-25 a review
  subagent, meaning to print a command, ran `git ls-remote` on an scp-style address naming
  chromium-review.googlesource.com: git read it as ssh, so there was a DNS lookup and one ssh
  connection attempt to port 22, which hung about two minutes and was killed. No git request could
  have been sent (no ssh identity or host key for that host; `~/.ssh/known_hosts` unchanged).
  Review prompts now forbid running git against any non-`file://` URL.

### Registered before the human's figures: a reported slip stays as locked (2026-09-24)

The check page locks the human's label and outside-names answer before it reveals rater A's. A
checker can notice a mis-click only after the reveal, and a correction made after seeing the rater
is no longer blind, so it does not replace the locked answer. The rule, fixed before any human
agreement is computed: every human figure is read on the answers as locked, and each pair a
reported slip touches is also reported without that item (`human_slips` and the `without slips`
pairs). Slips are marked on the page beside the locked answer and saved with the check;
`label_audit_agreement.py` reads them from there, and `--slip ITEM:FIELD` adds one by hand.

### Registered: negative readings are bounded by each cell's detectable effect, and rebase edits get a sensitivity analysis (2026-09-24)

**Negative readings.** The proposal of 2026-09-23 is adopted. A cell reads *bounded* when its
interval's upper bound lies below the effect the sensitivity analysis says that cell detects at
the Holm level it is read at; the gate reads the bounds from `decomposition-sensitivity.json`
(`detectable_effects`) and refuses a confirmatory cell without one at every level. The SESOI band
is reported beside every cell and decides nothing. Justification: Lakens, Scheel and Isager (2018)
list the effect a study was designed to detect among the bases for an equivalence bound, and
Lakens (2022) asks a design to say which effects it is informative about when it cannot resolve
the SESOI. The bound is reachable where absence was not: the regenerated sensitivity artifact
records `null_reads_bounded` per cell and level beside `null_reads_absent`: a true null reads
bounded 0.97 of the time in three of the four H1 cells and 0.94 in Qt's at 95%, against 0.000
absent in all four; every other figure in the artifact reproduced exactly. The bounds are
recomputed at `N` on corpus v2 before the seal opens. A reversed effect now reads bounded, since
H1 is directional.

**Rebase edits.** Kept in the primary label on every organization. The stored REST snapshots
hold neither Gerrit's `due_to_rebase` flag (the build fetches each diff and keeps its hunks) nor
patch-set parents, so a drop could reach no held REST corpus without refetching, which robots.txt
forbids on Qt. The test window is collected fresh, so its collection records the flag per hunk
beside the build output, and H1 and H2 are re-read with flagged hunks removed as a registered
sensitivity analysis. Paixão and Maia (SCAM 2019) find rebasing in 75% of Gerrit reviews and ask
review-mining studies to handle it rather than filter reviews out.

### Registered before the next job: under our reading, FDLoRA's personalized module is always something the server has received (2026-09-24)

A second review of PR #36 ran the script against a fake model stack and found that the saved
`-local` module is never a withheld tensor. This follows from the reading registered on
2026-09-21, not from the code.

**Why.** Under reading 2, the pseudocode's, the personalized module trains only in Stage 1
(Algorithm 1, lines 1 to 6). Stage 2 trains the global module (line 12), and on a sync round line
14 sets the personalized module to the client's own locally optimized global, `theta_s(i)(t)`,
which is the upload that round: line 17 averages its difference from the dispatched global.
After Stage 1, then, a client's personalized module is one of two things:

- its Stage 1 module, which reading 1 already counts as transmitted at initialization (line 7);
- its upload from the most recent sync round.

**What that means for each schedule.**

- `H <= T`: `-local` is the upload of the last sync round. At the default `ROUNDS=6 SYNC_PERIOD=5`
  it is the round-5 upload.
- `H > T`, including the paper's `H = 10` and `H = infinity` at `T = 6`: no sync fires and
  `-local` equals `-p0`.
- `H` dividing `T`, including `H = T`, which the paper tests: `-local` equals the final upload, the
  case the final-sync refusal already excludes.

The 2026-09-23 entry's reason for `SYNC_PERIOD=5` is corrected here. Reading the withheld half "one
round after its last sync" keeps it from equalling the final upload. It does not keep it from being
an upload.

**Consequence, registered before any job.** Read by its pseudocode, FDLoRA's split withholds no
parameters, and "remains uninvolved in the federated learning process" holds for no schedule. The
script records what `-local` equals in its output (`local_equals`), and an attack that reads
`-local` is reported as reading a past transmission. The 2026-09-21 prediction is restated: `H`
changes how many rounds old that copy is when the run ends, not whether it was sent.

The prose reading, where the inner loop trains the personalized module, would make it a withheld
tensor between syncs. It was rejected on 2026-09-21 because the outer step would then receive a
zero update. This finding rests on that choice, and the report says so.

**Implementation choices the registration did not state**, disclosed here before any run:

- `K` is read as epochs. The paper calls `K` inner "steps" (Section 3.4) and "the local update
  epochs K = 3" (Section 4.2).
- Stage 1 trains for the same two epochs as every other adapter here (`TRAINING`).
- Each round restarts AdamW and its warmup and cosine schedule under the same seed, so a client
  sees its data in the same order every round.

**Also fixed, found by the same review.**

- The script read client corpora without the loader, so it would have trained on v1 client corpora
  (which still hold Qt's bot comments) without noticing. It now reads through `derived_file_rows`
  like every other training script and records `legacy_corpus`. `scripts/preflight_pilot.py` had
  the same gap. A test now requires every script that builds training items to read through
  `sphragis.corpus.load`.
- The schedule's refusals (`validate_schedule`), the round-0 average over every client
  (`round0_seed`) and what `-local` equals (`local_provenance`) are pure, tested functions in
  `sphragis/experiment/fdlora.py`. A reintroduced per-source average now fails the suite, and a bad
  `K` or `T` is refused before Stage 1 writes anything.
- Two source specs that map to one client label are refused; before, the second silently replaced
  the first and the round-0 average lost a client.
- `fdlora_schedule.sbatch` tags results with the packing seed, so two draws no longer collide, and
  only `ALLOW_FINAL_SYNC=1` enables the override.

### Registered before the human's figures: the check stops at 152 items, and its halves are read apart (2026-09-26)

The human checked `item-002` to `item-153` between 2026-09-24 and 2026-09-26, 152 items past the
rubric's worked example. The check stops there, fixed before any human-to-model figure is
computed. The page shows items in the batches' seeded order, so the 152 are a random sample of
the 383, and a stop chosen after seeing agreement would be optional stopping.

Why 152 and not 383:

- The question the corpus depends on is valid or not, and 152 items estimate it. Per-label
  specific agreement on the rare labels, and human valid rates per organization (75 and 77 items)
  and per half (35 to 40 items), are underpowered at this size and are reported as descriptive
  only. (Corrected after review: this line first said about 19 items a cell.)
- Each lock reveals rater A's label, so the checker is calibrated toward rater A as the check
  goes on. Later items are less independent of the rater they are compared with, and more of
  them would raise the agreement for that reason alone.

Two readings added now, before the figures:

- Human-to-rater-A agreement is also reported on the first 76 items and the last 76 apart. A
  rise from the first half to the second is read as calibration toward rater A, not as
  agreement.
- Human-to-rater-B agreement is reported on the same 152 items. The human never saw rater B's
  labels, so this pair carries no reveal.

The checker is the first author, a first-year PhD student who is not a maintainer of either
organization's projects. During the check he reported that rater A often read the reviewer's
request and the code change more fully than he did. A human-to-model disagreement is therefore
not taken to be the model's error by default.

### The human check: 77% raw agreement with rater A, below the model pair, and outside names is where the human and the raters part (2026-09-26)

Read under the rules registered above and on 2026-09-24, on the answers as locked
(`label-audit-v2.json`, regenerated; the model raters' labels and all-item pairs reproduce
unchanged). Every human pair a reported slip touches is also read without that item. The model
pair is re-read on the 152 checked items, the comparator for every human row:

| pair | items | raw | kappa | AC1 |
|---|---|---|---|---|
| A~B, label, all items | 383 | 0.864 | 0.557 [0.454, 0.652] | 0.853 [0.813, 0.890] |
| A~B, label, checked items | 152 | 0.888 | 0.654 [0.512, 0.782] | 0.878 [0.818, 0.930] |
| human~A, label | 152 | 0.770 | 0.300 [0.154, 0.440] | 0.749 [0.669, 0.823] |
| human~A, label, without slips | 143 | 0.818 | 0.368 [0.194, 0.530] | 0.804 [0.731, 0.874] |
| human~A, valid or not | 152 | 0.822 | 0.417 [0.226, 0.590] | 0.745 [0.637, 0.837] |
| human~A, valid or not, without slips | 143 | 0.860 | 0.482 [0.274, 0.669] | 0.808 [0.716, 0.889] |
| human~A, outside names | 152 | 0.816 | 0.092 [-0.072, 0.280] | 0.770 [0.670, 0.855] |
| human~A, outside names, without slips | 139 | 0.892 | 0.229 [-0.052, 0.492] | 0.875 [0.802, 0.935] |
| human~B, label | 152 | 0.783 | 0.341 [0.172, 0.499] | 0.763 [0.687, 0.835] |
| human~B, label, without slips | 143 | 0.818 | 0.381 [0.190, 0.553] | 0.804 [0.732, 0.872] |
| human~B, valid or not | 152 | 0.809 | 0.374 [0.180, 0.550] | 0.726 [0.613, 0.821] |
| human~B, valid or not, without slips | 143 | 0.839 | 0.414 [0.199, 0.605] | 0.778 [0.677, 0.865] |
| human~B, outside names | 152 | 0.789 | 0.112 [-0.048, 0.283] | 0.727 [0.614, 0.819] |
| human~B, outside names, without slips | 139 | 0.856 | 0.217 [-0.008, 0.435] | 0.824 [0.733, 0.897] |
| human~A, label, first half | 76 | 0.763 | 0.270 [0.069, 0.471] | 0.742 [0.632, 0.846] |
| human~A, label, second half | 76 | 0.776 | 0.330 [0.117, 0.533] | 0.756 [0.646, 0.860] |

- **Below the model pair.** On the same items the two models reach AC1 0.878; the human reaches
  0.749 with rater A and 0.763 with rater B, and the intervals barely overlap. Kappa sits
  lower throughout because one label dominates (the prevalence paradox, 2026-09-23).
- **No detectable rise toward rater A, at low power.** Human~A does not rise from the first half to
  the second beyond noise, but each half's interval is wide. Agreeing with rater B as often as with
  rater A is weak evidence on its own, since the two models agree on 88.8% of these items. On the
  17 items where they disagree, the human sides with A on 4, with B on 6 and with neither on 7;
  by half, 3, 6 and 1 of 10, then 1, 0 and 6 of 7. Too few items to read a trend.
- **The valid share is consistent across readers.** On the checked items the human calls
  123 of 152 valid, rater A 124 and rater B 124, while the item-level agreement on valid or not is
  only moderate. The disagreements run both ways: 10 items the human called valid and rater A
  partial, 8 the human called context-dependent and rater A valid.
- **Outside names is the weak question.** The human flags 10 items, rater A 24 and rater B
  30, and kappa on this question does not exclude zero, with or without slips. It carries
  13 of the checker's reported slips against 9 on the label.

What this supports: the valid share the corpus reports is consistent with a human reading, within
a 152-item subsample checked after each reveal. It does not support substituting the model labels
for a human's item by item, on the finer labels or on outside names. The checker reported finding
the reviewer's request and the code change harder to follow than rater A did; which reader is
right on a disputed item is not measured here.

### Registered before Stage 1: the confirmatory design rests only on hosts that permit automated access (2026-09-26)

The test window is collected fresh after in-principle acceptance, on every organization. On
2026-09-26 neither permission request had an answer: Qt's ticket QTQAINFRA-8064 is open with no
comment, and nothing has come back from Chromium's infra-dev list. codereview.qt-project.org and
code.qt.io both serve `Disallow: /`, so the fallback registered on 2026-09-22 (H1 on OpenStack and
Qt) still depends on a permission that may not come: Qt's test window cannot be collected without
it. The Chromium deadline covered H2 and left that dependency unstated.

A registered report whose data depends on an unanswered request is a feasibility risk the Stage 1
review is entitled to weigh, so the design of record is now built on hosts that grant automated
access in writing:

- **OpenStack** (review.opendev.org): robots.txt allows `/changes/`, `Crawl-delay: 2`.
- **Wikimedia** (gerrit.wikimedia.org), a candidate for Qt's place in H1: robots.txt disallows
  the query UI (`/r/q/`), the authenticated prefix (`/r/a/`) and patch and archive downloads, not
  the changes REST endpoints; Wikimedia's Robot policy (Wikitech, last modified 2026-03-16)
  governs Gerrit under "other resources": concurrency at most 1, at least 1 second between
  requests, a 15-minute pause on any 5xx, and an accurate User-Agent. It qualifies only under the
  split criteria Chromium was held to (at least three projects a half, no project above 50% of its
  half's training examples, each half at least OpenStack's smaller half), checked on feasibility
  before any contrast is computed.

Qt and Chromium stay in the design as organizations admitted if permission arrives before the
Stage 1 report is submitted (2026-11-20): Qt then keeps its H1 place and Chromium its H2 pair. Without
permission, the report registers them as not collected and says why. Held Qt, AOSP and Chromium
data are kept and not used in any confirmatory cell.

Ruled out: collecting from a disallowed host under a human's name or through a browser. The
robots.txt on these hosts addresses every automated client (`User-agent: *`), not AI crawlers,
and a script is automated whoever starts it. Google's terms prohibit exactly this for
googlesource and chromium-review.

Next: Wikimedia added to `REST_PERMITTED` with its policy recorded, paced at its limits; train
and dev windows collected under the pinned build rules and refined; the split criteria checked;
the dev-window pilot rerun on OpenStack and Wikimedia before 2026-11-20.

### Wikimedia collected under its robot policy, as a candidate for Qt's place (2026-09-26)

Collected now, whatever Qt and Chromium answer, so the dev-window pilot can run on it before
2026-11-20. If both grant permission, the study has four organizations.

The REST transport enforces the host's terms rather than leaving them to the operator:

- paths matching gerrit.wikimedia.org's robots.txt `Disallow` lines are refused before a
  connection opens (`robots_disallows`, RFC 9309 prefix, `*` and `$` matching);
- any 5xx, or a connection failure reported as one, holds the host 15 minutes, and the deadline is
  written to the host's lock file, so the next process waits it out too;
- one process at a time may fetch from the host (`claim_host`, an exclusive lock at a fixed path
  under the home directory), so two stages in two terminals cannot together exceed a concurrency
  of 1; transports in one process share the claim;
- the next request starts at least 2 s after the previous one started and at least 1 s after its
  response ended, so a slow response cannot shorten the silence the policy asks for;
- every REST request carries an identifying User-Agent (the git route is not used for this host).

None of this is build code, so `BUILD_RULES`, `RULES_VERSION` and `FETCH_RULES` are unchanged and
the corpus v2 months stay valid.

**Found in review, and fixed before the collection resumed.** The first version kept the 15-minute
hold in memory, so a loop that starts a fresh process per month would have lost it, and paced
start to start only, which leaves under a second of silence after a response slower than one
second. Listings for 2024-10 to 2025-02 were fetched under that version: every snapshot records 0
retries, so no 5xx occurred and no hold was lost; listing pages averaged about 2 s a request, so
some gaps after slow pages were likely under 1 s. The collection was stopped, fixed, and resumed
from 2025-03.

The listings: 2024-10 has 8,109 merged changes, 7,479 kept after the creation cutoff, across 643
repositories, 1,498 of them with a nonzero `total_comment_count`. 2024-11 returned 12,997 in one
query and passed the truncation probe, so this host does not stop at 10,000 as chromium-review
does. The largest repositories are operations/puppet and mediawiki/core, and MediaWiki extensions
hold most changes, which is what the split criteria (three projects a half, none above 50%) need.
The build fetches comments for every kept change, about 9,300 a month over the first three, so a
13-month build is at least 120,000 comment requests plus the diffs, several days at this pace. It
runs unattended; the bot audit that found Qt's lint bot follows once it is built.

### Registered before Stage 1: the confirmatory cells are a rule over the admitted organizations (2026-09-27)

The granularity design had two fixed cell sets, with and without Chromium, and both put Qt in H1.
Since 2026-09-26 an organization enters a confirmatory cell only from a host permitting automated
access in writing, so Qt, Chromium and Wikimedia are each admitted or not independently, and two
fixed sets no longer cover the cases. The cells are now built by one rule from the admitted set
(`design()` in `sphragis/experiment/decomposition.py`), fixed here before any Wikimedia contrast
exists:

- OpenStack is always admitted; Wikimedia if its split meets the criteria Chromium was held to,
  frozen by 2026-10-23; Qt if permission arrives before 2026-11-20; Chromium if permission arrives
  and its corpus is frozen by 2026-10-23 and meets the criteria.
- H1's confirmatory cells are every admitted organization. H2's are Qt against Chromium and back,
  only when both are admitted, since that remains the only pair writing one language.
- An organization without a confirmatory H2 cell is read against the first other admitted
  organization in the order OpenStack, Wikimedia, Qt, Chromium, as exploratory.
- The gate takes the admitted set, never a list of cells, and refuses an organization outside the
  four or a set without OpenStack. A confirmatory cell still needs its registered detectable effect,
  so Wikimedia's cells cannot be read until the sensitivity analysis is rerun on its corpus.

As of today neither permission request has an answer (QTQAINFRA-8064 has no comment; the
infra-dev thread has only an automatic reply), and Wikimedia's build has completed two of its
thirteen months.

**Added after an independent review, still before any Wikimedia contrast.**

- H1's "why" had been measured for OpenStack and Qt and only assumed for a new organization. The
  split rule puts the two largest projects in opposite halves, and Wikimedia's two largest
  (operations/puppet and mediawiki/core) write different languages. So the split criteria gain
  one: the two halves' file-type mix over training hunks may differ by no more than OpenStack's
  halves do, by total variation distance over file suffixes.
- Marginal power stays 0.928 per cell, so the joint power of the intersection over admitted H1
  cells is about 0.93, 0.86, 0.80 and 0.74 for one to four cells, stated for the count admitted.
- Admission is fixed at Stage 1 submission. An admitted organization whose test window cannot be
  collected after acceptance is reported as not collected and as a deviation, and each hypothesis
  is read over its remaining cells at the registered Holm levels.

### The language-mix ceiling, fixed on OpenStack before Wikimedia is measured: its own halves split docs from code (2026-09-27)

`scripts/split_criteria.py` checks an organization's registered split against OpenStack's, each
half deduplicated and split on its own as the runner reads a placebo half (it reproduces the
runner's 2,158 and 2,182 training examples on corpus v2). Generated from
`split-criteria-openstack.json`, OpenStack against itself:

| half | projects | train examples | largest project | its share | top suffixes |
|---|---|---|---|---|---|
| openstack-a | 119 | 2,158 | starlingx/docs | 0.208 | .rst 871, .py 692, .yaml 237 |
| openstack-b | 123 | 2,182 | starlingx/test | 0.148 | .py 1,362, .rst 313, .yaml 231 |

The halves' suffix mix differs by a total variation of 0.357, which is now the ceiling a
Wikimedia or Chromium split must not exceed, and 2,158 the size floor. The ceiling is fixed here,
before any Wikimedia split is computed.

**What this says about H1 itself.** H1's rationale, that both halves of one organization share
its language mix, does not hold closely for OpenStack: one half is 40% reStructuredText, the
other 62% Python. OpenStack's half-split contrast therefore carries a document-type difference
alongside the project boundary, the confound the separability probe already named (a document
type separates as well as an organization). The criterion only keeps a new organization from
being worse on this than OpenStack. Whether H1 should carry a supplementary estimand restricted to
a matched file type, as H2 carries one restricted to C++, is recorded as open and decided before
Stage 1.

### OpenStack on corpus v2 at the half size: the seed effect holds five seeds, and the dev-window H1 pilot is inconclusive at +0.013 (2026-09-27)

The first GPU runs on corpus v2. The v2 OpenStack corpus was copied to TIGRIS
(`corpus-v2/openstack`, every file's sha256 matched) and the placebo run at the half size under
`RUN_TAG=v2`, five single-seed jobs (206166, 206171 to 206174), each building its halves into its
own root so concurrent builds could not overwrite one another. The five roots are byte-identical,
checked on the cluster with `find . -type f ! -name '*.source.json' ! -name placebo.json -print0 |
sort -z | xargs -0 sha256sum | sha256sum` in each root: every one gives `f49b745cfbde62c0`.
`--corpus-digest` records that value when the runs are merged; it is the caller's assertion and
the merge does not recompute it. `merge` otherwise refuses runs whose corpus sources differ, and
with the digest compares them with only the root removed, mode, windows and every count still
compared. The halves equalize at 2,158 examples, of which 2,155 trained (three refused by the
trainer), and are scored on 116 and 113 development changes.

**Seed effect** (`seed-effect-placebo-openstack-v2.json`): 0.0116 at five seeds, one-sided 95%
upper bound 0.0426 on 4 degrees of freedom. On corpus v1 it was 0.0106 at three seeds with an
upper bound of 0.0865. Still above 0.01, so the registered five seeds stand.

**Sensitivity at the half size on v2** (`decomposition-sensitivity-v2.json`, 100 trials a step,
1,000 resamples). Built as the v1 artifact was: seed 1's placebo run as the variance model and
the five-seed point estimate of the seed effect. The planned test total, 1,809 changes, is the
v1 projection carried over rather than recomputed (the v2 development window holds the same 229
changes as v1); v2's development proportions split it 916 and 893:

| level | detectable effect at power 0.928 | null reads bounded | null false positive |
|---|---|---|---|
| 0.975 | +0.0266 | 0.950 | 0.01 |
| 0.95 | +0.0250 | 0.970 | 0.01 |

The v1 figures were +0.0273 and +0.0257: one bisection step apart, which at 100 trials a step is
indistinguishable at this simulation's resolution. Qt is not rerun: it is not admitted.

**The decomposition gate on the development window, as a pilot**
(`decomposition-pilot-openstack-v2.json`, `scripts/decomposition_pilot.py`, OpenStack admitted
alone, so H1 is read at one level): the half-split contrast is **+0.0134 [-0.0091, +0.0350] at
95%, inconclusive**. The estimate is above the smallest effect of interest and below both
detectable effects, and the interval does not exclude zero. This is a censored development
window at 116 and 113 changes, not an estimate of the test-window effect.

`merge` and `configuration` moved from `scripts/crossed_reread.py` into
`sphragis/experiment/runs.py`, which imports no GPU stack, so `seed_effect.py` no longer needs
the model venv and the merge guards are tested.

### Registered before Stage 1: H1 carries a file-type-matched supplementary estimand (2026-09-27)

Decided on the open question the language-mix ceiling raised: OpenStack's halves split 40%
reStructuredText against 62% Python, so part of a half-split contrast could be a document-type
difference. H1 now carries a supplementary estimand, as H2 carries one restricted to C++: the same
contrast on one file suffix per admitted organization, the one both halves hold most of, meaning
the largest smaller count across the two halves' training rows, ties by name (`matched_suffix`).
Pooling the halves was rejected in review: a large docs-heavy half could make a suffix the small
half barely has the pooled winner, and that cell would fail for want of changes. For OpenStack
the rule gives `.py` (692 and 1,362 training rows; `.rst` has 871 and 313). The suffix is derived in
code from the organization's split-criteria artifact, never passed in, and each half's
test-window share of it is reported. Under ICH E9(R1) a restricted population is a different
estimand, so it is reported beside H1 and decides nothing. The rule was registered after
OpenStack's development-window pilot had been read, and reads only training-window suffix counts.
It costs no training: the adapters' existing scores are read on the subset. `cpp_supplement` and
`file_type_supplement` share one restricted-bootstrap helper, which builds each cell's clusters
inside its error handling, as `cpp_supplement` did.

### Corpus v3: examples whose target the reviewer wrote are removed, since their share differs by organization and mostly grows between windows (2026-09-28)

Found while auditing Wikimedia's first eight built months for bot comments (none were found, and the
build's service-account filter has removed nothing on any of the four hosts). What turned up instead is Gerrit's "Suggest edit": the reviewer's rewrite of the commented
lines, fenced as a ```` ```suggestion ```` block in the comment (`USER_SUGGESTION_START_PATTERN` in
Gerrit's `polygerrit-ui/app/elements/shared/gr-comment/gr-comment.ts`, read at c52ea5b). The
prompt carries every comment, so on those examples the target is text the prompt already holds.
Counted on the built examples (before refine):

| organization | built | with a suggested edit | body equals the target | target inside the body |
|---|---|---|---|---|
| Wikimedia (8 of 13 months) | 4,146 | 763 | 553 | 36 |
| OpenStack | 5,959 | 465 | 315 | 22 |
| Qt | 11,448 | 172 | 112 | 9 |
| AOSP | 5,133 | 209 | 111 | 7 |

An adapter scores these by copying, not by any convention. Both arms of a contrast see the same
prompt, so the expectation was that they dilute a contrast rather than fake one; rescoring v2's runs
without them did not bear that out (next entry). Two properties make them a validity
issue rather than noise. Their share differs by organization, 18% of Wikimedia's built examples
against 1.5% of Qt's. And it mostly grows over time, as hosts adopt the feature: on corpus v2's
refined rows before dedup, per registered half,

| organization | window | half a | half b |
|---|---|---|---|
| OpenStack | train | 188 / 2,343 = 0.080 | 154 / 2,343 = 0.066 |
| OpenStack | dev | 26 / 366 = 0.071 | 26 / 236 = 0.110 |
| Qt | train | 14 / 4,002 = 0.003 | 58 / 4,002 = 0.014 |
| Qt | dev | 60 / 527 = 0.114 | 40 / 425 = 0.094 |

Qt's development window carries 6.5 to 33 times its training window's share, OpenStack's half b
1.7 times, and OpenStack's half a slightly less. The sealed test
window is later still, so a copy task would weigh most in the one window the confirmatory reading
uses, unevenly across halves and organizations. The field's code refinement benchmarks do not
filter this class (the 2026 survey of review benchmarks, arXiv:2602.13377, names no such filter;
arXiv:2502.08172 treats "explicit code suggestion" as its own intention category).

**Rule (`refine`, so a re-refine from disk and nothing refetched):** an example is removed whole
when any of its comments opens a ```` ```suggestion ```` fence on a line of its own, or is Gerrit's
one-click "Fix applied." reply, which follows a fix taken as given. The whole example goes, not
just the comment, because its target is the reviewer's edit. Counted as `suggested_edit` and
`applied_fix`, a rebase successor counted first. Refined: OpenStack 465 and 0 removed, Qt 172 and
0, AOSP 209 and 1. Gerrit itself detects a suggestion by substring (`comment-util.ts`, the same
commit); the rule anchors the fence to its own line, and on all 26,686 built examples a looser
case-insensitive fence pattern selects exactly the same ones.

Six examples entered v3 that v2 did not hold. Dedup keeps the earliest of a duplicate pair, and
where that was a removed example its twin now survives: five in OpenStack's train window, one in
Qt's dev window. Two are sibling hunks commented "same as above" and "Here as well", whose target is
the neighbouring hunk's suggested edit given by reference and not in their own prompt, so the rule
keeps them. Every kept example is otherwise unchanged, and the counts reconcile (4,322 - 321 + 5 =
4,006; 897 - 93 + 1 = 805).

**Not filtered, and reported:** a reviewer who types the fix in prose ("Should this be `X`?").
`sphragis.corpus.halves.target_in_comment` finds the target, whitespace-normalized per line and 20
characters or more, verbatim in a comment; on built examples without a suggested edit: Wikimedia
56, OpenStack 160, Qt 258, AOSP 54. `split_criteria.py` reports it per half (OpenStack v3: 62 of
2,004 and 58 of 2,017). This is ordinary reviewing, not a host
feature: substring matching on short targets is noisy, and any threshold would be chosen after
seeing the data.

The frozen v2 corpora and every result computed on them stand as the record of v2; corpus v3 is
what the Stage 1 figures are recomputed on.

**OpenStack on v3** (`split-criteria-openstack.json`; v2's renamed `split-criteria-openstack-v2.json`):
frozen at pilot 532, train 4,006, dev 515, and `verify --reproduce` clean. The registered halves
hold 2,004 and 2,017 training examples, so the size floor becomes 2,004, and their suffix mix
differs by a total variation of 0.3187, which becomes the language-mix ceiling (v2: 2,158 and
0.357). Both are refixed here, before any Wikimedia split has been computed on either corpus
version. The matched suffix stays `.py` (715 and 1,248 rows; `.rst` 729 and 320).

**The label audit could not have caught this, and its rates stand.** 25 of the audit's 383 scored
items carry a suggested edit; raters A and B called 20 and 23 of them valid, and the human 11 of
13 checked, since a suggested edit states its rewrite exactly, which is what the rubric's "valid"
asks. On the 358 items v3 keeps the valid shares barely move: A 0.812 to 0.813, B 0.843 to 0.838,
the human 0.809 (152) to 0.806 (139).

### OpenStack on corpus v3: seed effect 0.0077, detectable +0.0246 and +0.0210, and a dev pilot that passes on a different partition (2026-09-28)

Five single-seed placebo jobs at the half size (207303 to 207307, pinned at 8334d79) on
`corpus-v3/openstack`, copied to TIGRIS with all 109 files' sha256 matched. The five roots are
byte-identical under the same digest command as v2: `0ee3f74ab4a1b6e9`. Every outcome-neutral
check passed in every job. The halves equalize at 2,004 and are scored on 98 and 109 development
changes (v2: 116 and 113).

**Seed effect** (`seed-effect-placebo-openstack-v3.json`): 0.0077 at five seeds, one-sided 95%
upper bound 0.0376 on 4 degrees of freedom (v2: 0.0116, 0.0426). The point estimate falls below the
0.01 above which five seeds were registered, so the rule as worded gives three. **Five are kept,
a deviation from the rule's wording**: its one application, in RQ1's setting, took three only with
both the estimate (0.000) and its upper bound (0.0098) at or below 0.01, and here the bound is
0.0376. The rule exists to keep the crossed interval nominal, three seeds hold nominal only up to
0.01, and five hold at every seed effect measured, so the deviation is the conservative one.
Entered on Registered decisions.

**Sensitivity at the half size on v3** (`decomposition-sensitivity-v3.json`, built as v2's was: seed 1
as the variance model, the five-seed point estimate). The planned test total is re-projected rather
than carried over: v3 keeps 207 of v2's 229 development changes, so 1,809 x 207/229 = 1,635, split
774 and 861 in v3's development proportions. The test window's own share of suggested edits is
likely higher still, so this projection errs large.

| level | detectable effect at power 0.928 | null reads bounded | null false positive |
|---|---|---|---|
| 0.975 | +0.0246 | 0.910 | 0.02 |
| 0.95 | +0.0210 | 0.890 | 0.05 |

Smaller than v2's +0.0266 and +0.0250 despite fewer changes, because the seed effect fell: the
per-change sampling error of H1 at each version's planned size is the same, 0.0051 (half a's
per-change variance fell, half b's rose). The drop is two and three of the finest bisection steps
(0.0023), near the simulation's resolution. As the seed-count precedent was bracketed, the same
simulation at the seed effect's upper bound, 0.0376, gives the pessimistic end
(`decomposition-sensitivity-v3-b0.0376.json`). The null false-positive rate at 0.95 is 5 of 100 trials against a
nominal one-sided 0.025, which is about an 11% event at nominal; v2's was 1 of 100. Recorded, not
acted on at 100 trials.

**The dev pilot passes** (`decomposition-pilot-openstack-v3.json`): H1 **+0.0284 [+0.0028, +0.0532]**
at 95%, against v2's +0.0134 [-0.0091, +0.0350]. Three things qualify it, in order of weight.

1. **It is a different partition.** The registered split is a function of the corpus and sensitive
   to small changes in it: removing a few percent of examples reorders the project counts it
   balances, and v3 also loses 8 of v2's 246 training-window projects entirely: 117 of the 238 projects both
   versions share changed halves. v2 and v3 read H1 on two different partitions of OpenStack, so
   the move measures partition-to-partition variation as much as anything the rule did. The seed
   effect does not capture that variation; it is measured next.
2. **It is not the removed examples diluting the contrast.** v2's own runs scored only on the
   examples v3 keeps (1,509 of 1,659 scored rows a run) read +0.0090 [-0.0151, +0.0322], slightly
   below v2's full reading. On those runs the 50 removed development examples carried a contrast of
   about +0.06 pooled over seeds (24 and 26 a half, no interval at that size), not zero, so the
   expectation stated in the v3 entry above did not hold on v2's runs. The rescoring holds v2's
   adapters fixed, so it rules out dilution at scoring time, not the change to what they trained on.
3. **The rule was adopted after v2's pilot was read**, though for a reason unrelated to it (found in
   Wikimedia's bot audit) and fixed before any v3 contrast existed. The development window is a
   censored pilot either way.

### Planned before any run: how much of H1 is the partition (2026-09-28)

The registered split is sensitive to small corpus changes (117 of 238 projects moved between v2 and
v3), so H1
reads one partition of many that meet the same criteria, and nothing measured so far says how much
the reading depends on which. Fixed here, before any job:

- **Partitions.** `assign(..., order_seed=s)` shuffles the project names with seed `s` and gives
  each to the smaller half, as the registered rule does largest-first. Seeds are taken in order from
  1, skipping any whose halves fail `split_criteria` against OpenStack's registered halves (size
  floor 2,004, ceiling 0.3187, the project and share rules), until four qualify. The registered
  split is the fifth.
- **Runs.** Each alternative partition at training seeds 1 and 2, on `corpus-v3/openstack`, the
  placebo gate unchanged; the registered partition's seeds 1 and 2 are the v3 runs already made.
- **Reading.** Per run, H1's point estimate (the two halves' own-minus-sibling contrasts, equally
  weighted). A two-way layout, five partitions by two seeds: the between-partition variance of the
  partition means, less the within-partition (seed) variance over two, is the partition component,
  set beside the seed effect. Reported with the partitions' spread, not tested.
- **What it decides.** If the partition component is comparable to the seed effect or larger, H1 as
  registered is conditional on an arbitrary partition, and the Stage 1 design moves to repeated
  splitting (several partitions, the median estimate and median bounds at an adjusted level, after
  Chernozhukov, Demirer, Duflo and Fernández-Val, Econometrica 2025); if it is small, one partition
  stands and the variance is stated.

Selection, applied as stated: seeds 1 to 30 were checked; **2, 8, 13 and 29 qualify**. Of the other
26, 22 fail only the size floor (a shuffled order balances less tightly than largest-first, and
the floor is the registered split's smaller half), 3 fail both the floor and the language-mix
ceiling (seeds 3, 7, 21), and 1 fails the ceiling alone (seed 22). Jobs 207730 to 207735, 207739 and 207740, pinned at a41af73.

### Partition-to-partition variation is comparable to the seed effect, so the decision rule fires (2026-09-29)

The eight jobs planned above ran at a41af73 (rebased as 8b96668; the two differ only by the
analysis script, committed before the jobs landed); every outcome-neutral check passed and the
apparatus held in each. `partition-variance-openstack-v3.json`, H1 point estimate per run:

| partition | seed 1 | seed 2 | mean |
|---|---|---|---|
| registered | +0.0165 | +0.0132 | +0.0149 |
| p2 | -0.0102 | -0.0340 | -0.0221 |
| p8 | +0.0148 | +0.0008 | +0.0078 |
| p13 | +0.0179 | +0.0079 | +0.0129 |
| p29 | -0.0022 | +0.0163 | +0.0071 |

The moment estimate is **sigma_partition = 0.0128** (variance of the partition means 0.000225, less
half the within-partition variance, 0.000122). What it holds and how sure it is, from an
independent check of this entry:

- **It is not net of change sampling.** Seeds 1 and 2 of one partition share an evaluation set, so
  subtracting the within-partition variance does not remove the change-level noise they share. A
  change-clustered bootstrap per half puts that noise near 0.000081, about half of the component; if
  partitions' noise were independent the boundary alone would be about 0.0092, and since the same
  changes are reassigned across partitions the truth lies between 0.0092 and 0.0128. The registered
  interval already carries change sampling.
- **It is uncertain.** On 4 degrees of freedom its 90% interval is about [0.0058, 0.035].
- **The seed effect on the same scale.** `seed_effect.py`'s 0.0077 is per half and net of change
  noise; on H1's two-half average it is between 0.0054 and 0.0077. At seeds 1 and 2 the
  within-partition variance is almost exactly the seed-by-change noise, a seed main effect near zero.

So the two are **comparable**, and neither ordering is resolved. The rule fixed before the runs read
"comparable to the seed effect or larger" against point estimates, with no threshold stated; it
fires.

**What it says about the dev pilot.** The spread across partitions is heterogeneity in what H1
measures, not a null distribution, so it does not discount the registered partition's reading as
such. At matched seeds the registered partition reads +0.0149 (seeds 1 and 2 are its two lowest of
five), and the five partitions average +0.0041, a naive t interval on 4 degrees of freedom of about
[-0.015, +0.023]. The registered partition's order among the five carries no information (it leads
the next by 0.002 against a standard error near 0.012 a mean). What does follow is that the five-seed
+0.0284 on the registered partition is a reading of that partition, and a different admissible
partition could read near zero or below.

**Consequence.** H1 as registered is conditional on one partition among many that meet the same
criteria, with partition-to-partition variation of the order of the seed effect. The Stage 1 design
moves to reading H1 over several partitions (repeated splitting), which changes the registered
estimand and is decided with AJ before the manuscript registers it.

### Candidate organizations beyond Qt and Chromium: Wikimedia, then LineageOS; the Linux Foundation hosts are too small (2026-09-29)

Qt and Chromium have not answered the requests for permission, and H2 runs only if both are
admitted. Decided with AJ: the Stage 1 design names an ordered list of candidate organizations and
the criteria that admit one (a host whose robots.txt and terms permit automated access, or written
permission; the split criteria at the design's training size), so a host that never answers moves
the study to the next candidate rather than stopping it. Registered-report guidance asks for
inclusion criteria and the conditions under which units are replaced to be fixed in Stage 1.

Hosts checked on 2026-09-29, robots.txt read before any request to a change endpoint except where
noted. Size is the number of changes merged in the training window, found by paging a
`status:merged` query with `n=1` (a binary search over the offset, about fifteen requests a host):

| Host | robots.txt for a generic client | Merged, training window | Outcome |
|---|---|---|---|
| review.opendev.org (OpenStack) | nothing disallowed, Crawl-delay 2 | about 19,800 | admitted; yields 4,006 training examples |
| review.lineageos.org | nothing disallowed (only four named crawlers are) | about 29,800 | candidate; legal page sets no terms on automated access |
| gerrit.onap.org | none served | about 2,200 | too small |
| git.opendaylight.org | none served | about 2,900 | too small |
| gerrit.fd.io | none served | about 1,200 | too small |
| review.typo3.org | `/changes/` disallowed | about 2,900 | excluded |
| review.coreboot.org | `/changes/` disallowed | not queried | excluded |
| gerrit.libreoffice.org, review.gerrithub.io, review.spdk.io, review.whamcloud.com | `Disallow: /` | not queried | excluded |

At OpenStack's yield (about one training example per five merged changes) the Linux Foundation hosts
give a few hundred examples, far short of two halves at the registered training size, N = 1,850 (the size floor of 2,004 when this was written). The Linux Foundation projects' terms
of use (lfprojects.org) set no terms on automated access, so size alone excludes them.

**Two slips in this check.** TYPO3's robots.txt was fetched in the same command as its size query,
so about fifteen `n=1` requests reached `/changes/`, which it disallows, before the rule was read;
nothing from them is kept. The size queries to review.opendev.org waited 1.5 s between requests
against the 2 s it asks. The collector itself enforces each host's rules; these ad hoc queries
bypassed it, and later host checks go through its transport.

**Order.** Wikimedia (collection under way), then LineageOS, then Qt and Chromium if permission
arrives. LineageOS is Android platform code (Java, C, C++, device configuration), and whether it
meets the split criteria is read on its training window before any run, as for every organization.
It is a candidate, not admitted: `decomposition.ORGANIZATIONS` gains it, in this order, when it is,
and `design()` refuses it until then. It could hold at most an exploratory H2 cell, since the
confirmatory H2 pair stays Qt and Chromium.

### RQ2 is rebuilt on permitted hosts, and FedSAIL joins the defences (2026-09-29)

Decided with AJ ("item 3"). Every RQ2 measurement so far reads AOSP and Qt corpora fetched over REST
before the robots.txt stop (2026-09-23): the codebase-family attribution, the aggregate attack and
all four adapter-split defences. They are kept as internal pilots and nothing built on them is
published. RQ2's publishable corpora are the permitted hosts: OpenStack, Wikimedia, and LineageOS,
whose Android platform code stands in for AOSP's C, C++ and Java family. AOSP returns through the
NoteDb route once its host's terms allow bulk fetching; Qt returns only with permission.

**A fifth defence.** FedSAIL (Du, He and Feng, arXiv:2609.32485, posted 2026-09-26, read from the
arXiv abstract) transmits a shared "action" subspace estimated from each client's update weighted
by the second moments of its layer inputs, and keeps client-specific coefficients local. Its
transmitted part is built from input statistics, so it is the cut most directly tied to a client's
data. It also reports that the similarity of trained LoRA factors across clients is largely
induced by common initialization and falls toward chance under independent initialization. RQ2's
clients share initialization, as federated clients receive one global model, so the FedSA-LoRA
result (A alone identifies a source best) describes that setting; the robustness item on several
initializations is where independent initialization gets read.

### H1 over repeated partitions: the design, before its simulation is read (2026-09-29)

AJ decided the question the partition measurement opened: H1 is read over repeated partitions
(spec `docs/superpowers/specs/2026-09-29-repeated-partitions-design.md`). Choices, each grounded:

- **Aggregate by the mean, not the median.** Ritzwoller and Romano (arXiv:2311.14204) aggregate
  sample-split statistics by the mean and choose the number of splits sequentially (their Algorithm
  1, after Anscombe and Chow-Robbins) so that two independent aggregations agree within a tolerance
  xi with probability about 1 - beta; they recommend investigating rather than switching to a
  median when the two differ. Chernozhukov, Demirer, Duflo and Fernández-Val's median rule
  (Econometrica 93(4), 2025) pays for its robustness by doubling the error rate. Registered: xi
  0.01 (the SESOI), beta 0.05, burn-in 8, cap 40 (`sphragis/experiment/partitions.py`).
- **The interval is the registered crossed one, with the run as the crossed factor.** Every run
  scores every held-out change, in one half or the other, so runs and changes are fully crossed
  (`partitioned_crossed_draws`). On the registered partition's five seeds it reproduces the
  registered gate's +0.0284 [+0.0028, +0.0532] as [+0.0030, +0.0534].
- **One evaluation set, by construction.** The ten partition runs scored 207 to 209 changes (502
  examples common to all): each half is deduplicated on its own, so a duplicate pair split across
  halves survives in both under one partition and not another. The organization is now
  deduplicated once before partitioning (`placebo_corpus.py --dedup-org`), which also stops a
  sibling adapter training on a twin of an own-half test item. Only the per-half boilerplate stage
  can still differ, and the cell refuses runs missing more than 1% of examples.
- **A fixed training size, N = 1,850.** Under dedup-first no partition reaches the registered
  split's 2,004 (largest 2,003), which per-half dedup had inflated. N is the 5th percentile of the
  smaller half over 300 seeded partitions, rounded down to 50, from training-window counts alone.
- **The partitions, listed before any run** (`admissible-partitions-openstack.json`): seeds tried
  from 1 through the job's own pipeline; **40 admissible of 49 checked** (3 fail the size floor, 6
  the language-mix ceiling); the smallest admissible half is 1,856.

**Exploratory, on the ten dev runs already made** (per-half dedup, two seeds a partition, the 502
common examples): H1 over partitions reads **+0.0046 [-0.0139, +0.0214]** at 95%, inconclusive.

### The repeated-partition design on the development window: it stops at 16 runs, and H1 is inconclusive at +0.007 (2026-09-29)

Twenty-two `partition_run` jobs on `corpus-v3/openstack`, the first 22 admissible partitions at
training seeds 1 to 22 and N = 1,850 (jobs 208523 to 208530 pinned at 8ec4e12, 208535 to 208548 at
205ba2f; the two differ only by `scripts/partition_pilot.py`, which no job runs). Every
outcome-neutral check passed and the apparatus held in all 22, and every run scored the same 501
examples: dedup-first left nothing to drop.

**Stopping.** The rule, applied in order from K = 8, first holds at **K = 16** (variance of the
mean 1.18e-5 against the critical value 1.30e-5; 1.34e-5 at K = 15). Runs 17 to 22 were computed in
the same batch and stay out of the cell. The cut is made in code (`partitions.first_stop`, which
the cell applies to every run it is given and records with its trace). That runs computed in a
batch past the first stop are left out was written into the spec as an **amendment after both
readings were in view** (16 runs +0.0072, 22 runs +0.0051, both inconclusive); it is the reading
Ritzwoller and Romano's sequential rule defines, and the verdict is the same either way. Per-run H1
estimates over the 16 runs range from -0.0174 to +0.0339.

**The cell** (`partition-pilot-openstack-stopping.json`, 16 runs): H1 **+0.0072 [-0.0061, +0.0210]** at 95%
and [-0.0080, +0.0229] at 97.5%, inconclusive. At all 22 runs: +0.0051 [-0.0073, +0.0175]. Read
beside the single-partition pilots (v2 +0.0134, v3 +0.0284, both inconclusive or passing on one
draw of the partition), the half-split effect in OpenStack's development window is small, and the
single-partition v3 pass is not reproduced once the partition is averaged over. A censored pilot,
not a test-window estimate; the registered bound for the bounded reading comes from the simulation.

### The stopping rule is liberal at the K it stops at, so K is fixed from the pilot: 24 for OpenStack (2026-09-29)

**The simulation of the registered rule** (`partition-sensitivity-openstack-stopping.json`, commit
2cd4184): 1,000 null studies and 300 per power step at each run spread, the test window's 1,635
planned changes drawn from the v3 pilot, runs on admissible partitions built as the jobs build them,
Algorithm 1 from K = 8 to 40. One-sided false positives against nominal 0.0125 (97.5%) and 0.025
(95%), mean runs, share at the cap, and the rate at which a second, independent aggregation differs
by more than xi = 0.01:

| run spread | FP at 97.5% | FP at 95% | runs | at cap | reproducibility failure |
|---|---|---|---|---|---|
| 0.011 | 0.020 | 0.026 | 10.4 | 0.00 | 0.046 |
| 0.015 | 0.017 | 0.035 | 16.4 | 0.00 | 0.073 |
| 0.025 | 0.014 | 0.034 | 37.5 | 0.76 | 0.090 |
| 0.035 | 0.012 | 0.027 | 39.9 | 0.99 | 0.187 |

The excess is largest where the rule stops earliest and gone where nearly every study reaches the
cap, which is a fixed K: the rule stops when the runs happen to agree, and the interval narrows with
them. Reproducibility fails above beta from spread 0.015 up. Ritzwoller and Romano's guarantee is
asymptotic in the number of splits; they recommend a burn-in of at least 10 and a tolerance at
which the rule runs more than 500 splits (their section 5). A run here is a GPU job, and the rule
stops near 16.

**Amended before any test-window run:** K is fixed per organization from its development-window
pilot by their sizing formula (eq. 5.3), `K = 2 v (z / xi)^2`, with v at the 90% upper confidence
bound of the pilot's per-run standard deviation, clamped to [10, 40] (`partitions.runs_needed`). The
reading takes the first K runs in admissible order; the criterion is reported beside it and decides
nothing. OpenStack's 22 pilot runs, all computed before this rule was written
(`partition-pilot-openstack.json`): standard deviation **0.0140**, upper bound **0.0177**, **K =
24**. Over the 22, H1 reads +0.0051 [-0.0089, +0.0192] at 97.5%, inconclusive. Runs 23 and 24
(partition seeds 28 and 30, training seeds 23 and 24) are jobs 208898 and 208899, pinned at 205ba2f
as the first 22, so the pilot is read once at the registered K. The fixed-K simulation at K = 24
runs next; its coverage decides whether this rule is registered.

### Every input of the design traced to its source, and the pilot read at K = 24 (2026-09-29)

AJ: no number without a recorded origin, in code or in reporting. What that changed here:

- **N = 1,850 is now an artifact.** `scripts/training_size.py` rebuilds the rule logged above (5th
  percentile, nearest rank, of the smaller half over 300 seeded splits, rounded down to 50):
  smallest 1,791, 5th percentile 1,856, median 1,988, **N = 1,850** (`training-size-openstack.json`),
  as logged. `admissible_partitions.py` reads N from it rather than from a typed flag; rerun, the
  admissible list is identical and records the source (`size_floor_source`). `partition_pilot.py`
  reads the training size from the admissible list.
- **The simulation reads every input from the artifact that fixed it:** K from the pilot's
  sizing, the planned 1,635 changes from `decomposition-sensitivity-v3.json`, N and the split
  reference from the admissible list, each source recorded in its output (`inputs`).
- **The run spread is calibrated, not chosen.** The earlier grid (0.011, 0.015, 0.025, 0.035) had
  no recorded origin, and it was the run shift sigma_run, not the per-run spread its log table
  called it: a simulated run already varies with its partition and churn. sigma_run is now found
  by bisection so that K null runs on the pilot's 206 changes spread as much as four named points
  on the pilot's per-run spread: its 90% lower bound, its estimate (0.0140), the 90% upper bound K
  was sized on (0.0177), and its 99% upper bound. The stopping-rule table above is therefore
  indexed by sigma_run, not by spread.
- **Each chosen constant states its reason where it is defined** (beta, K_MIN, K_MAX, the sizing
  confidence, the refusal share, the simulation's trial counts and churn), and the design spec
  carries a table of every number and its source.
- **A bug the tracing found.** The regenerated `partition-pilot-openstack.json` had lost its list
  of run files: the report's `runs` key was overwritten by the cell's run count. Renamed
  `run_files`; the script now refuses any cell key that would overwrite a report key.

**The pilot at the registered K** (`partition-pilot-openstack-k24.json`). Runs 23 and 24 (jobs
208898, 208899, pinned at 205ba2f with the first 22) passed every outcome-neutral check. Over the
first 24 admissible runs, H1 reads **+0.0049 [-0.0088, +0.0185]** at 97.5% and [-0.0073, +0.0166]
at 95%, inconclusive. Sizing on all 24 would give K = 22; K stays 24, fixed from the 22 runs before
these two were computed.

### Review of the repeated-partition branch: three defects fixed, none changing a committed number (2026-09-29)

An independent review of `measure/repeated-partitions` at 59f48bf reproduced both pilot artifacts,
the sizing (sd 0.014020, bound 0.017657, formula 23.95, K = 24), the admissible list and the
chi-squared bounds against scipy, and found:

- **Runs past K could change the cell.** `h1_over_partitions` intersected examples over every run
  it was given before keeping the first K, so a run past K that dropped examples shrank the cell's
  example set or refused it. It now reads the first K alone and scores each later run on its own;
  a test drops examples only past K.
- **The bounded reading could not run.** `partition_pilot.py --sensitivity` read `by_sigma_run`,
  which the simulation no longer writes. Bounds now come from `partitions.sensitivity_bounds` by a
  named point on the pilot's spread (`--spread-target`).
- **The simulation's cluster job passed flags its script no longer had.** Fixed, and a new test
  checks every flag each `.sbatch` passes against its script's parser; it found only this job.
- Smaller: `chi2_quantile` now refuses p outside (0, 1) and widens its search past 10 x df (it
  returned 10.0 for df 1 at 0.999, against 10.83; the registered df 21 to 23 at 0.01 to 0.99 were
  exact to 1e-9); the calibration refuses a spread it cannot reach below its ceiling rather than
  capping silently; the pilot script refuses more run files than admissible partitions and treats
  `--fixed-k 0` as zero, not as "all"; the training-size and admissible artifacts will record the
  corpus root they were built from (both rerun once the machine is free; the committed ones were
  built from `wm-bots/datasets/gerrit`, corpus v3).

**Numbers the review found without a recorded origin, now sourced:** the cost of a run is measured,
1.44 GH200-hours on average over the 24 OpenStack pilot jobs (1.30 to 1.56, `sacct`), so K_MAX = 40
is about 58 GPU-hours and K = 24 about 35; the calibration's trial count, step count, ceiling and
seed offset carry their reasons at their definitions; the 5th percentile in `training_size.py` is
stated as a choice. The simulation's sigma_run calibration draws changes from the v3
single-partition placebo's clusters, the same pool its studies draw from; the spec says so.

The fixes are on `measure/repeated-partitions-fixes`, kept off the simulation's worktree until its
artifact is written, so the artifact's provenance names the code that produced it (59f48bf).

### At K = 24 the gate holds its level and two draws of splits agree: the fixed-K simulation (2026-09-30)

`partition-sensitivity-openstack.json` (commit 59f48bf; every input read from its artifact and
recorded under `inputs`). 1,000 null studies and 300 per power step at each point, the 1,635
planned changes, K = 24, N = 1,850. At each point on the pilot's per-run spread, sigma_run is the
shift at which 24 null runs on the pilot's 206 changes spread that much (100 studies a step):

| spread point | spread | sigma_run | FP 97.5% | FP 95% | detects 97.5% / 95% | null bounded (97.5%) | reproducibility failure |
|---|---|---|---|---|---|---|---|
| pilot 90% lower | 0.0118 | 0.0084 | 0.010 | 0.022 | +0.0223 / +0.0205 | 0.978 | 0.000 |
| pilot estimate | 0.0140 | 0.0112 | 0.009 | 0.025 | +0.0223 / +0.0205 | 0.966 | 0.003 |
| sizing bound (90% upper) | 0.0177 | 0.0152 | 0.010 | 0.025 | +0.0239 / +0.0223 | 0.968 | 0.031 |
| pilot 99% upper | 0.0215 | 0.0194 | 0.012 | 0.026 | +0.0239 / +0.0239 | 0.942 | 0.069 |

**Coverage is at nominal at every point** (0.0125 and 0.025; Monte Carlo error about 0.0035 and
0.005), where the stopping rule ran above it: the excess was the stop, not the interval.
**Reproducibility holds up to the spread K was sized on** (0.031 against beta = 0.05) and fails
past it (0.069 at the 99% bound), as sizing at a 90% bound intends. The detectable effects are
quantized by the bisection's resolution on the lift (0.3 / 128) and change little across the
spread.

**Registered before any test-window run: the bounded reading's bounds are the detectable effects
at the sizing bound, +0.0239 and +0.0223** (`sensitivity_bounds(..., "sizing_bound_90", ...)`).
The same spread sets K, and it is the more conservative of the two central points: a larger bound
makes a null harder to read as bounded. These replace the single-partition v3 bounds (+0.0246,
+0.0210). At them a null reads bounded in 96.8% of studies at the stricter level.

### An audit of this log against its artifacts: nine conclusions in force are wrong or unsupported (2026-09-30)

A reader with no part in writing these entries went through the log oldest to newest, re-deriving
figures from the committed artifacts, and checked the current docs and the Stage 1 draft against
it. Two findings were re-checked by hand before anything was acted on (the leakage halt and the
test size, below). What stands, by consequence:

**Wrong or unsupported, in force.**

1. *The leakage halt check cannot fail.* `leakage_check` calls `near_duplicate_rate` at its
   default Jaccard 0.8, dedup's own threshold, against a provisional 1% ceiling; after dedup-first
   the rate is 0 by construction, the tautology rejected on 2026-09-15. The registered check (2%
   at Jaccard 0.7, and sibling half into evaluated half) is not in the halt rule. Every "every
   outcome-neutral check passed" above is empty for leakage. To be wired before any test-window
   run.
2. *The registered bounds use a ten-month test window.* 1,809 planned OpenStack changes is the
   2026-09-16 projection over ten months; the window has been twelve since 96695eb, and the
   twelve-month figure (2,171, 2026-09-18) was dropped when `decomposition_sensitivity.py` took
   `--size openstack=1809`. Everything derived from it (1,635 on v3, +0.0239 / +0.0223, the
   bounded and reproducibility rates of the fixed-K simulation) is conditional on the wrong size.
   The fixed-K simulation's rerun (job 209953) was cancelled before it started; it reruns on a
   twelve-month v3 projection.
3. *"Change-averaged runs at about twice nominal alpha" has no artifact* (registered decisions,
   manuscript). To be measured or removed.
4. *"The estimand decided the headline" holds only with Qt's lint bot in the data.* With it
   removed neither estimand passes (pooled fails, change-averaged is mixed). The entry of
   2026-09-20 on it is superseded by the bot audit of 2026-09-23.
5. *The planted-convention halt test* in the Stage 1 draft has no log entry, is not in
   `apparatus_holds`, and its one pilot (bf16, v1, one seed) projects a pass on the weaker half in
   about 40% to 63% of draws at dev-window size: registered as it stands, it would likely halt a
   working apparatus. Its pass rate is to be measured on v3 before it is registered.
6. *The manuscript's H1 rationale* cites one project pair that the log found was a property of
   the pair (2 of 6 directional contrasts exclude zero), and its equal-size evidence quotes a sign
   flip inside the run-to-run swing the same entry measured.
7. *The SESOI (0.01) sets K,* through xi, so "decides nothing" is untrue; its seed-bound origin is
   an SD bound from a run this log called a one-in-a-thousand lockstep.
8. *Target power 0.928* was chosen for three cells, which no longer describes the admitted set,
   and it defines the registered bounds.

**Stale in current docs.** `protocol.md` and `registered-decisions.md` still describe the retired
organization-against-organization gate (pass rule, secondary estimate, power, "where it stands");
`outcome-neutral.md` quotes v2 leakage and single-run interval rates; the granularity spec has no
pointer to its successor; the manuscript names a one-month control window where six were used.
Entries overturned by the bot audit (2026-09-23) carry no marker.

**Held up.** K = 24 and the 24-run dev reading re-derive; the gate holds its level at K = 24; the
pooled estimand re-derives on the current H1; dropping AOSP, permitted-host admission, the
censoring rule, fp32 inference, the contamination reading and the corpus rules all hold.

Items 7 and 8, and whether item 5 is registered at all, are design decisions and wait for AJ.
Items 1 to 4 and 6 and the stale docs are corrections and are made next.

### The test window re-projected over its twelve months on v3: 2,018 OpenStack changes (2026-09-30)

`project-windows-openstack-v3.json`, from `window-report-openstack-v3.json` (both new; the
projection now writes an artifact and reads the corpus it is given). v3's train window holds 1,645
changes over ten months, captured at 0.952, so 172.9 true changes a month; that rate predicts the
dev window at 211 against an actual 214 (-1.3%, inside the 15% tolerance). Over the registered
twelve months, fetched at the earliest month the horizon permits (2027-01, captured 0.973), the
test window projects to **2,018 changes**, replacing the ten-month 1,809 scaled to v3 (1,635).
The simulation now reads its test size from this artifact (`--projection`), not a typed `--size`.

The 15% tolerance is recorded as what it is: set on 2026-09-16 after the repaired capture model's
first check read +11.6%, a post hoc choice. On v3 the miss is well inside any tolerance near it.

v3 leakage, train into dev, at the registered Jaccard 0.7: 0.97% (5 of 515), under the 2%
ceiling; the halt check that now runs at 0.7 would pass on the dev window.

### "Change-averaged runs at about twice nominal alpha" is not what it does: measured (2026-09-30)

`interval-calibration-change-averaged.json`, `interval_calibration.py --estimator change_averaged`,
the same null, window, arm, trials and resamples as the pooled `interval-calibration.json`. The
claim came from the audit of this log (item 3), which found no artifact behind it.

| changes | pooled, two-sided | change-averaged, two-sided |
|---|---|---|
| 10 | 0.0697 | 0.0993 |
| 19 | 0.0600 | 0.0788 |
| 30 | 0.0583 | 0.0650 |
| 45 | 0.0575 | 0.0638 |
| 91 | 0.0480 | 0.0555 |
| 200 | 0.0475 | 0.0512 |

Against a nominal 0.05 (Monte Carlo error 0.003 to 0.004, each row's `standard_error`). **Change-averaged runs somewhat above
pooled at every size and near double nominal only at ten changes; across the quoted 48 to 91 (ladder points 45 and
91) it is 1.1 to 1.3 times nominal, not twice.** The estimand decision does not rest on this: pooled is registered and
re-derives on the current H1 (audit). The sentence is corrected wherever it is quoted.

### Target power is 0.95 for every hypothesis test, and the simulation reruns at it (2026-09-30)

Audit item 8. 0.928 was 0.80 joint over three independent cells, a target of our own making that no
longer describes the admitted set. Replaced by the registered-report standard: "For frequentist
analysis plans, the a priori power must be 0.95 or higher for all proposed hypothesis tests"
(Nature Communications / Nature Human Behaviour Registered Reports author guidelines, read from
the guidelines PDF). The hypothesis tests are H1 and H2, not their cells. H1 passes only when
every admitted organization's cell is supported (intersection-union), and the organizations are
independent, so H1's power is the product of its cells' powers: with k cells each needs
0.95^(1/k), 0.9747 at two and 0.9830 at three. The admitted set is fixed at Stage 1 submission,
so the simulation finds the bound for each of one to three cells, and the design reads the one
matching the set it registers.

The same guidelines ask for outcome-neutral tests, positive controls among them, that are
"sufficient for ensuring that the results obtained are able to test the stated hypotheses". They
do not state a power figure for a positive control; a control that would fail a working
apparatus about half the time (audit item 5) is not sufficient under that wording, which is why
the planted-convention check's pass rate is measured before it is registered.

`partition_sensitivity.py` moves with it: `--hypothesis-power 0.95` and `--cells 1 2 3`, each
cell's power derived as above, a bound per level and cell count (`by_cells`, which
`sensitivity_bounds` and `partition_pilot.py --h1-cells` read); `--trials 1000` per bisection
step (Monte Carlo error about 0.007 near 0.95 and 0.004 near 0.983, against 0.015 at 300), `--steps 10` (lift resolved
to 0.0003; at seven steps, 0.0023, several points of the previous run read identical bounds). It
reruns once on TIGRIS on the twelve-month projection (2,018 changes). The registered bounds, the
Stage 1 sample-size paragraph and `registered-decisions.md` take their figures from that artifact.

### Planned before any run: a local decision model as a third blind label-audit rater (2026-09-30)

Exploratory, outside the registered pipeline. Ollama 0.35 serves decision models over a System
One API (`/v1/systemone`): a choice question returns a probability per option and a yes/no
question the probability of yes, in one pass, with no generated text. Nimble (Bespoke Labs, 9B,
Qwen3.5-9B base, Apache 2.0) runs locally, so no corpus text leaves the machine; TypeSafe's hosted
Jev, the API it follows, is not used, since its data terms are unpublished. The only published
evaluation outside its vendors found a System One model's calibration model-specific, to be
audited per model (Rafe and Das, arXiv:2609.24052).

`scripts/label_audit_decision.py` asks each of the v2 audit's 384 blind items the rubric's two
questions in the rubric's own words: the label as a choice over the five labels, each described
by its rubric line, and `outside_names` as a yes/no question, read as the more probable answer.
It sees the same fields and rubric raters A and B saw, never the key, their labels or the human's.
`label_audit_agreement.py` then reads it as rater C beside A and B, with the same exclusion
(item-001, the rubric's worked example); that command without C reproduces `label-audit-v2.json`
exactly.

**The comparator is human~B**, not human~A: the human saw A's label after each blind answer, so
human~A can be calibrated toward A, while B's and C's labels were never revealed. **Nothing is
decided from this reading.** It is reported beside A and B; whether a decision model is worth a
place as a cheap second labeller on the rest of the corpus is a separate decision, taken on this
reading together with its confusion table.

### The decision model as a third rater: well short of either model rater on the label (2026-09-30)

`label-audit-v2-decision.json` (Nimble, Ollama 0.35.0, digest 24e550a16a70; `raters/C` beside the
sheet). The same command that reproduces `label-audit-v2.json` with rater C added. Nimble's
answers are deterministic: six items re-asked returned the same choice and confidence.

| pair, label, 152 checked items | kappa | AC1 |
|---|---|---|
| human~B (the comparator) | 0.341 [0.172, 0.499] | 0.763 [0.687, 0.835] |
| human~C | 0.076 [-0.024, 0.179] | 0.631 [0.542, 0.717] |

Against the human, Nimble never returns partial or context_dependent where the human did (0 of
10 and 0 of 13 in the confusion table) and calls 13 of the human's 123 valid items
unrelated_rewrite. On `outside_names` its AC1 is higher than either model rater's but its kappa
is near zero: it answers "no" almost everywhere, and so does the human. Its agreement with A and
B over all 383 items is also low (label kappa 0.197 and 0.205).

**Not adopted as a second labeller.** The planned question was whether a local decision model
agrees with the human about as well as the model raters do; on the label it does not, and the
classes it misses are the two the audit exists to find. Its confidence does rank its own
agreement (a one-off read on the checked items, not committed, so not quoted), which would fit
triage (sending its least confident items to a stronger rater) rather than labelling; that is not
pursued now.

### Planned before any run: the planted-convention check's pass rate on v3 at N = 1,850 (2026-09-30)

Audit item 5. The Stage 1 draft registers outcome-neutral check 5: on the development window, one
run with each half's own comment marker planted in a quarter of its refinements must pass on
both halves. Its one pilot (v1, bf16, random halves of 183 changes each, one seed) passed on the
weaker half at a lower bound of +0.005, and on a partition the halves hold 125 and 81 development
changes. A positive control that halts a working apparatus is not "sufficient" in the sense the
registered-report guidelines use, so its pass rate is measured before it is registered.

**Runs.** `partition_run.sbatch` with `PLANT=0.25` (`placebo_corpus.py --plant`, the symmetric
calibration's markers and seed, planted over every window of each half), on the first ten
admissible partitions (seeds 2, 3, 4, 5, 7, 8, 9, 10, 11, 12) at training seeds 1 to 10 and
N = 1,850, corpus v3. A run passes when its `verdict` is `pass`: both halves' 95% lower bounds
above zero.

**Rule, fixed now.** Check 5 is registered as it stands only if all ten runs pass and the pass
probability projected from the ten runs' per-half estimates and interval half-widths (normal,
per half, product over halves) is at least 0.95. Otherwise it is redesigned before
registration: the plant raised to a half and the same ten runs repeated, and failing that the
check read over several runs. The rates are logged whichever way they fall.

### The planted check at a quarter passes 2 of 10 runs: redesigned before registration (2026-09-30)

The ten runs planned above (jobs 210077 to 210086, pinned at b05a2d8), `rq1-partition-openstack-*-n1850-plant0.25.json`.
Two pass (partitions 2 and 12), seven read `mixed`, one `fail`. The planted effect is there in
every run but one half (partition 5, half b, -0.013), from about +0.003 to +0.106, and the
development window's 81 to 125 changes a half resolve the smaller ones no better than the pilot's
183 did. Registered as drafted, check 5 would halt a working apparatus in about four studies of
five. By the rule fixed before these runs, it is not registered at a quarter: the plant is raised
to a half and the same ten partitions and seeds are repeated.

### The SESOI stays at 0.01, justified by cost-benefit, and stated as what sizes K (2026-09-30)

Audit item 7. Current guidance on justifying a smallest effect of interest (Anvari and Lakens, JESP
2021; Lakens, Collabra 2022) prefers a practical or cost-benefit argument, anchor or consensus
methods, and advises against taking the value from effects earlier studies reported. The
seed-noise origin recorded on 2026-09-22 is withdrawn as a justification.

**Justification.** An organization that adopts the result trains and governs an adapter on its own
review history. The smallest gain taken to repay that is one more exactly correct refinement per
hundred review comments: 0.01 in exact match. For context only, not as the anchor: the gains the
code-refinement literature reports as contributions are larger (CodeReviewer over CodeT5, +5.9
points on its benchmark, Li et al. FSE 2022), so 0.01 is the conservative end of what the field
treats as worth reporting, and a larger value would make K smaller (K scales with 1/xi^2, and at
0.02 OpenStack's K falls to the floor of 10).

**What it decides.** Through `XI = SESOI`, it sets K, the number of runs at which two independent
draws of partitions agree within it with probability about 0.95. Beside each cell it is reported
and decides no verdict. The earlier comment that it "decides nothing" was wrong and is corrected
in `decomposition.py`; the manuscript states that it sizes K.

### Positioning against the 2025-2026 literature (2026-09-30)

A sweep of federated fine-tuning for software engineering, organization-scale adaptation and
federated LoRA privacy, each record checked on arXiv. What it changes:

- **The nearest federated SE studies use synthetic organizations.** Federated program repair
  (TOSEM, arXiv:2412.01072) partitions one dataset by Dirichlet draws over code features, runs six
  models, and reports no inferential test and no privacy attack; multi-task federated code review
  (arXiv:2412.15676) and federated code summarization (JSS 2026) likewise split public datasets.
  P4's organizations are real review cultures on permitted hosts, read over repeated partitions
  with a registered interval and power; RQ2 evaluates attacks and defences.
- **Organization-scale adaptation is measured without an ablation.** Gemini for Google
  (arXiv:2605.16517) raised hunk acceptance 4.49% in a blind A/B test with 29,000 developers; its
  full text reports no analysis separating internal conventions from general ability, only a
  qualitative note on build rules and imports. That separation is what RQ1's decomposition does;
  cited in the Stage 1 background.
- **RQ2's attack family was uncited**: source inference (Hu et al., TDSC 2024). FedAS-LoRA and
  LA-LoRA are placed without new cuts. A second model family is added as an exploratory item.
  All three are in ROADMAP Plan F.

### Wikimedia meets the split criteria and is admissible at N = 1,850; LineageOS is too small for an H1 cell (2026-09-30)

Wikimedia was refined under the v3 rules: 5,699 examples kept over 13 months, 1,472 removed as
examples whose target the reviewer wrote (`suggested_edit`).

- **Registered split** (`split-criteria-wikimedia.json`): halves of 2,094 and 2,095 training
  examples over 130 and 133 projects, suffix total variation 0.266 against OpenStack's ceiling of
  0.3187, 29 projects excluded before the split. It meets all four criteria.
- **Training size** (`training-size-wikimedia.json`): 1,900. The design trains every adapter at
  the least N across admitted organizations, so N stays at OpenStack's 1,850 and every OpenStack
  run already made stays on the design.
- **Admissible partitions** (`admissible-partitions-wikimedia.json`, read at N = 1,850 against
  OpenStack's reference): the first 40 admissible among seeds 1 to 52. The 12 refused fail the
  language-mix ceiling (10) or the size floor (2).

Wikimedia is admitted on these criteria. It still needs its development-window pilot to fix its
K, and its bounds from its own simulation.

**LineageOS.** Its training window (2024-11 to 2025-08) holds 353 built examples before refine,
counted from `datasets/gerrit/lineageos/examples/*.jsonl`. Two halves at N = 1,850 need 3,700,
so LineageOS cannot hold an H1 cell. Its development months are still collected, for RQ2.

### The planted check at a half passes 10 of 10 runs: registered at a half, read on the planted run only (2026-10-01)

The ten runs planned above, repeated at `PLANT=0.5` (jobs 210234 to 210243, pinned at b05a2d8),
`rq1-partition-openstack-*-n1850-plant0.5.json`. **All ten pass.** Every half's lower bound is
above zero (least +0.017); per-half estimates run from +0.053 to +0.142. The pass probability
projected by the logged rule (normal per half, interval half-width over 1.96 as the standard
error, product over halves) is at least 0.9989 for every run and 0.9999 on average. Both conditions
of the rule hold, so check 5 is registered with the plant at a half: `neutral.planted_convention`,
which reads the plant's strength and window from the run's corpus path and refuses any other, and
`partition_pilot.py --planted`, which halts the cell when it fails.

**The draft's second clause is dropped.** The Stage 1 draft also required that "unplanted must
not" pass. Under the repeated-partition design the unplanted dev runs are H1's own data: a pass
there is H1 holding on the development window, so a halt on it would turn on the outcome, which an
outcome-neutral test may not. For the record, none of the 24 unplanted OpenStack pilot runs passes
(23 `fail`, 1 `mixed`). The check reads the planted run only.

**Planned before any run: the same measurement on Wikimedia.** Check 5 runs on every admitted
organization, and its pass rate was measured on OpenStack only. Ten runs at `PLANT=0.5` on
Wikimedia's first ten admissible partitions (seeds 1, 2, 3, 5, 6, 7, 8, 9, 10, 11) at training
seeds 1 to 10, N = 1,850, corpus v3, the jobs otherwise as its pilot's. The same rule: registered
for Wikimedia if all ten pass and the projected pass probability is at least 0.95; otherwise the
check is redesigned for Wikimedia before Stage 1 is submitted. The rates are logged whichever way
they fall.

### Wikimedia's development-window pilot: K = 16, and H1 inconclusive at +0.0009 (2026-10-01)

Twenty-two `partition_run` jobs on `corpus-v3/wikimedia`, the first 22 admissible partitions at
training seeds 1 to 22 and N = 1,850 (jobs 210577 to 210600, pinned at ec8cc05). Every
outcome-neutral check passed and the apparatus held in all 22; the largest leakage rate, own or
sibling, is 0.40% against the registered 2%. Every run scored the same 711 examples (429 changes);
none was dropped.

**K** (`partition-pilot-wikimedia.json`, Ritzwoller and Romano's sizing on all 22 runs, as for
OpenStack): per-run standard deviation **0.0112**, 90% upper bound **0.0141**, formula 15.27,
**K = 16**. Per-run H1 estimates range from -0.0195 to +0.0188. Over all 22, H1 reads +0.0008
[-0.0126, +0.0153] at 97.5%.

**The pilot at its K** (`partition-pilot-wikimedia-k16.json`, the first 16 runs): H1 **+0.0009
[-0.0137, +0.0171]** at 97.5% and [-0.0120, +0.0148] at 95%, inconclusive. Wikimedia needs fewer
runs than OpenStack's 24 because its runs agree more closely.

**Planned before either runs: the inputs of Wikimedia's own simulation.** Its bounds come from
`partition_sensitivity.py` as OpenStack's do, which needs two artifacts Wikimedia lacks: the
test-window projection (`window_report.py` then `project_windows.py`, on the v3 corpus) and a
single-seed placebo run on its registered split (`placebo_gate.sbatch`, `SEEDS=1`, corpus v3),
the counterpart of `rq1-placebo-openstack-v3.json`. The simulation then runs once, with the same
arguments as OpenStack's rerun (job 210563).

### Wikimedia's test window projects as a lower bound: the dev check fails by under-predicting (2026-10-01)

`window-report-wikimedia-v3.json` then `project-windows-wikimedia-v3.json`, on the v3 corpus.
Train-into-dev leakage is 0.27% at Jaccard 0.7 (2 of 747 dev examples). The capture model, fitted
on the training window (2,348 changes over 10 months, captured 0.974, 241.1 a month), predicts 359
dev changes against 448 observed: a miss of **-19.9%**, past the 15% tolerance. Wikimedia's
arrivals rose over the year (raw changes a month in the refined corpus range from 156 to 319, the
highest in the first dev month), so the dev window holds more than the training rate predicts.

**Decided: the tolerance refuses only an over-prediction.** The check exists so a broken model
cannot size the study. A projection that over-predicts could overstate the sealed window, and with
it the simulated power; one that under-predicts, whether because arrivals rose or because capture
is higher than modelled, understates it, and a smaller planned window only enlarges the bounds the
simulation registers. So an under-prediction past the tolerance now projects the window and marks
it `lower_bound` (`project_windows.dev_reading`, tested), and an over-prediction still refuses.
OpenStack's projection (miss -1.3%) regenerates identically. Wikimedia's sealed window projects to
at least **2,848 changes** over its twelve months (captured 0.984 at the 2027-01 fetch), and its
simulation is read at that size.

**The assumption the lower bound rests on, stated.** An independent review of this change confirmed
that a smaller planned window moves every registered quantity of `partition_sensitivity.py` in
the conservative direction (the detectable effects grow, a null reads bounded less often,
reproducibility fails more often; `sigma_run` is calibrated on the pilot's changes, independent
of the planned size). What the projection cannot show is the other half: an under-prediction
caused by capture is bounded by the test window's capture (0.984, at most about 1.6%), but one
caused by arrivals is a lower bound only if the test window's arrivals stay at or above the
training rate. Monthly arrivals rise into the dev window without establishing that they stay
there. **Registered check at fetch:** when the sealed window is fetched, its change count is
compared with the projection, and a realised window below `planned_changes` is reported beside
the verdict with the simulation's power at the realised size. The projection artifact records
`dev_check.reading` (`holds`, `lower_bound` or `refuse`) in place of the earlier `holds` flag,
so the tolerance is tested once.

**Review of check 5 and the projection (2026-10-01).** An independent reviewer reproduced every
figure in the planted and projection entries and found nothing blocking, plus three guard gaps
in check 5, all fixed and tested: a planted run from another organization passed the check (it
now must be the read organization's two halves at the admissible list's training size), a run
planted in one half only passed (every half must carry the plant), and the check was optional
(`partition_pilot.py` now refuses a test-window read without `--planted`).

### The planted check passes 10 of 10 on Wikimedia; the planted run's base arm is left out of it (2026-10-01)

The ten runs planned above (jobs 211277 to 211286, pinned at a43f7af),
`rq1-partition-wikimedia-*-n1850-plant0.5.json`. **All ten pass**, every half's lower bound above
zero (least +0.036), per-half estimates from +0.087 to +0.143, projected pass probability at least
0.9994 per run (0.9999 on average). By the rule fixed before the runs, check 5 is registered for
Wikimedia as for OpenStack, at a half.

**Three planted runs fail non-degeneracy, on the base arm only** (partitions 3, 8 and 11: the base
model scores exactly 0 on one half). The plant rewrites half the references that arm is scored on,
and the base model never emits the marker; Wikimedia's base rate is about 1% (unplanted runs on the
same partitions: 0.8% to 2.2% on every half, every adapter arm above 23%), so on its 160 to 200
changes a half zero is reached by chance. No OpenStack planted run did this. Check 5 never read the
planted run's own battery; it now requires the arms its contrast compares, the four adapter arms,
to be non-degenerate (`planted_convention`, tested), and leaves the base arms out, with the reason
stated in its docstring. Every OpenStack and Wikimedia planted run passes it. The unplanted runs
that H1 reads keep the full battery.

The Wikimedia placebo (job 211287, `rq1-placebo-wikimedia.json`) completed; its simulation, job
211288, is queued behind it.

### LineageOS's 57 dropped changes were withdrawn from the host, not failed requests (2026-10-01)

LineageOS 2025-10 dropped 57 changes as `comment_error`, and a rebuild of that month dropped exactly
57 again with every other count identical, so the drop was not transient. A one-request-per-change
probe of the month (stopped at 1,562 of 4,161 changes, to spare a host then returning 502s) found
timeouts and 502s, which the client retries five times and which rarely survive that, and 404s,
which it does not retry. Two of the 404s were checked by hand: the change itself now answers 404.
They were public when the snapshot listed them (fetched 2026-09-29) and were deleted or made
private since.

**Diagnosed now, fixed with the next build-rules change.** The right fix (a 404 raising its own
error, counted `change_gone` apart from `comment_error`) was written and tested, then held back:
`build.py` feeds both `BUILD_RULES` and `RULES_VERSION`, so any edit to it marks every built and
refined month of every organization stale, the frozen OpenStack and Wikimedia v3 corpora included,
for a change that alters no example, only the name of 57 LineageOS drops. It lands with the next
change that rebuilds the corpora anyway (ROADMAP Plan A). Until then, read LineageOS 2025-10's
`comment_error` as changes withdrawn after collection; nothing of them was built. Whether they are
also purged from the raw snapshots is AJ's call (same item).

### Planned before the confirmation pass is read: GitHub organizations as candidates beyond Qt and Chromium (2026-10-01)

AJ asked for six or more organizations, so that RQ2 has a federation of several clients and RQ1
more than two cells. The permitted Gerrit hosts give OpenStack and Wikimedia; LineageOS yields
458 examples from about 29,800 merged changes (its reviewers rarely comment inline). GitHub's
Acceptable Use Policies allow research use of public information when the resulting publications
are open access; identities are pseudonymised at ingestion as on Gerrit.

> **Corrected on 2026-10-08.** The clause reads "public, non-personal information", and review
> threads count as personal data. See "The hosts' terms re-read" below.

A first pass (50 PRs an organization, unweighted) ranked twelve organizations; six went forward:
OpenJDK, LLVM, Apache, HashiCorp, Grafana and .NET. It counted OpenJDK at zero until its PRs were
read as integrated rather than merged, since its bot closes them.

**The confirmation pass** (`scripts/github_sizing.py`, draws in `github-sizing-draws-<org>.jsonl`,
summary by `scripts/github_sizing_report.py`): per month of the training window, 20 draws of a
uniformly random day, then a uniformly random merged (OpenJDK: integrated) PR from that day; the
Hansen-Hurwitz month total, summed over months; a stratified bootstrap interval, read as a lower
bound on uncertainty since review activity is heavy-tailed. A PR's count is its reviewer-started
inline threads (not the author, not a bot or AI reviewer, anchored to a line, before the PR's last
commit), excluding threads that open with a suggestion block (reviewer-written code, which v3
removes on Gerrit too). PRs authored by a bot or AI agent count zero and their share is reported.
Projected training examples apply the thread-to-example conversion measured on the built
OpenStack and Wikimedia corpora (the report reads it from them).

**Rule, fixed now.** An organization is a candidate for an H1 cell when the low end of its
projected examples reaches two halves at N = 1,850 (3,700), and for RQ2 when it reaches one
adapter (1,850); "borderline" when only the high end does. Candidates are appended to the
registered ordered list behind Qt and Chromium; none is admitted before its corpus is built and
meets the split criteria, as for every organization. LLVM is one monorepo, so its projects for
the split need a definition (its top-level directories) registered before its split is read.
A PR's comments and commits are read from their first page (100 items), so a PR with more
review comments than that is undercounted, which errs toward too few. The pass was started before this entry was written (13:57); no organization's result had been read.

### The confirmation pass: Apache and LLVM qualify for an H1 cell, .NET and Grafana for RQ2, OpenJDK and HashiCorp are borderline (2026-10-01)

`github-sizing-report.json`, from the 200 draws an organization planned above
(`github-sizing-draws-<org>.jsonl`). **The design checks out:** the same estimator applied to the
number of PRs recovers the counts the search API reports to within 1% to 7% (Apache 108,600
against 107,888; HashiCorp 24,531 against 22,870, the widest). No draw hit the search frame cap.
The thread-to-example conversion read from the built corpora is 0.217 (Wikimedia) to 0.282
(OpenStack); the example range below is the interval's low end at the low rate to its high end at
the high rate.

| org | reviewer threads (95%) | projected examples | H1 cell | RQ2 | bot/AI-authored PRs |
|---|---|---|---|---|---|
| Apache | 87,609 [51,535, 129,328] | 11,176 to 36,518 | yes | yes | 19.6% |
| LLVM | 51,914 [35,618, 70,468] | 7,724 to 19,898 | yes | yes | 0.3% |
| .NET | 36,763 [11,294, 70,216] | 2,449 to 19,827 | borderline | yes | 43.2% |
| Grafana | 25,108 [9,310, 46,325] | 2,019 to 13,081 | borderline | yes | 26.5% |
| OpenJDK | 11,803 [6,525, 18,106] | 1,415 to 5,113 | borderline | borderline | 0.0% |
| HashiCorp | 6,356 [912, 15,101] | 198 to 4,264 | borderline | borderline | 20.2% |

Suggestion-block threads, excluded above, are 13% to 23% of reviewer threads. The 50-PR first
pass had OpenJDK at about 26,600 threads; the weighted pass puts it at 11,803, and its first figure
came from a few heavily reviewed PRs.

**What it gives the study.** With OpenStack and Wikimedia, six organizations reach RQ2's bar in
six languages' worth of codebases (Python, PHP, Java and others, C++, C#, Go and TypeScript):
OpenStack, Wikimedia, Apache, LLVM, .NET, Grafana. Four have the size for an H1 cell (OpenStack,
Wikimedia, Apache, LLVM), with .NET and Grafana possible. LLVM's top-level directories behave as
projects (llvm, clang, mlir, lldb, bolt, flang and others), though `llvm` itself carries about 40% of
the sampled threads, so whether its halves meet the split criteria is read before it is admitted.

**Not yet settled, each a ROADMAP item:** a GitHub collection route (review threads to hunk,
comment and next revision, suggestion blocks and bot or AI authors removed, identities
pseudonymised at ingestion); open access for every resulting publication, which GitHub's terms
require (MSR's ACM proceedings are open access; the registered report's Stage 2 appears in EMSE,
so its open-access option and an arXiv copy); and what more cells do to H1, which passes only if
every admitted organization's cell does, each cell then needing power 0.95^(1/k).

### A GitHub collection route, and what live pull requests taught it (2026-10-01)

`sphragis/corpus/github.py` and `github_api.py` (spec `docs/superpowers/specs/2026-10-01-github-route-design.md`):
pull requests shaped as Gerrit changes, so `build`, `refine` and `dedup` run on them unchanged and
no frozen Gerrit month goes stale; the route's own digest (`GITHUB_RULES`) stales only GitHub
months, failing closed when a GitHub snapshot lacks it. `fetch --via github` collects a registered
organization-month; the sealed test window is refused before any request, as on the other routes.

A live run on eight sampled Apache PRs changed the design twice before any corpus was built:

- **Force pushes.** GitHub authors amend and rebase, so the commit a reviewer commented on is often
  missing from the PR's final commit list: on the first four PRs, 90 of 121 comments had no
  recoverable commit. Patch sets now come from the PR's timeline (its commits plus every force
  push's before and after commit). On the eight PRs, 65 of 167 comments are still unplaced, all on
  one PR whose earlier non-head commits the timeline does not list.
- **Incremental commits.** A Gerrit patch set is the author's whole next revision; a GitHub commit
  is one increment, so diffing the commented commit against the very next one missed fixes made
  commits later (15 `diff_error` on the eight PRs). The successor is now the first later commit
  that changes the commented file, and a file no later commit changes is an empty diff
  (`no_anchored_hunk`), as an untouched file is on Gerrit: `diff_error` went to 0 and examples from
  11 to 14.

**The sizing's example projections are provisional.** They apply the Gerrit thread-to-example
conversion (0.217 to 0.282) to GitHub threads; on the eight live PRs, 14 examples came from 167
comments, where the denominator counts every comment (author replies included), not the sizing's
reviewer-started threads, so the two rates are not comparable. GitHub's own conversion is read from
a built pilot month per organization before any of them is admitted.

**Independent review, and the redesign it led to.** A reviewer with no part in writing the route
found nine problems, two of them in exactly the cases the route exists for: GitHub's compare API
diffs from the merge base, so a force-pushed successor's diff started from the base branch, not
the commented file; and merges from the base branch passed upstream edits off as the author's
response, with no counterpart of the Gerrit routes' rebase guard. Also: timeline order put
amended commits backwards, GraphQL rate limits (HTTP 200 with errors) were read as withdrawn PRs,
logins survived in code spans and `github.com/<login>` links, `github_api.py` was outside the
route's digest, `splitlines` broke lines on form feeds and line separators, and a rename read as
an unchanged file. All are fixed and tested, most by one change: each diff is now computed at
collection between the two exact file versions with git, carried in the row as NoteDb rows carry
theirs, and the build runs offline. The successor is the first commit made after the comment that
changes the file; a commented file changed on the base branch between the two commits' fork points
drops the comment (`upstream_change`); patch sets are ordered by commit time and include every
commit a comment names. On the same eight PRs: 22 examples (11 before either fix), 0 unplaced
comments (90 of the first 121 before), 9 comments dropped for upstream edits that the first design
would have built as the author's work.

**A second review, of the redesign.** A second reviewer found the upstream guard itself wrong in
three ways and two earlier fixes partial. After a merge commit every PR commit is reachable from
the base branch, so a merge base against its current head is the commit itself and every comment
on such a PR read as upstream; the 300-file cap of the compare API (which pages commits, not
files) could hide the commented file; and a three-dot check misses a fork point that moved
backwards. Also: edits made after the commented commit but before the comment entered the diff;
a rebased series shares one committer second; one missing object marked a whole PR withdrawn;
and a participant whose login is a word ("fix") had it replaced in prose. Fixed and tested:
fork points are now taken against the base branch as it stood before the PR merged (the merge
commit's first parent); the guard compares the base branch's own version of the file at the two
fork points (no file list, either direction) and drops a comment with a merge commit between it
and its successor; a file changed between the commented commit and the comment drops the comment
(`outdated_view`); a same-second series is ordered parent first; a missing object costs only its
comments (`object_gone`) and a persistently failing PR only itself (`failed`, with its reason);
account references are replaced in every structured form (`@login`, `github.com`,
`raw.githubusercontent.com`, `*.github.io`) and bare words are left, as on the Gerrit routes. On
the same eight PRs: 18 examples; 17 comments dropped for upstream edits, 6 as outdated views;
the four comments the merge-commit fault had dropped on one PR are kept. The 10 drops on one
heavily rebased PR were checked: it holds 4 merges from main, and the commented file has three
different versions on the base branch across its three fork points.

**The first pilot month failed, and what it changed.** OpenJDK 2024-11 through `fetch --via github`
stopped after ten minutes: one GraphQL lookup of 50 file versions in `openjdk/jdk` timed out, and a
timeout below the HTTP layer was not retried, so the month's work was lost. Now a timeout or
dropped connection is retried with backoff like a server error; a version lookup that times out
is halved and retried down to single lookups; a PR whose requests still fail costs only itself.
Two costs the failure made visible are also addressed: a PR with no reviewer's inline comment is
counted after one request (`no_inline_review`) rather than walked, since it can yield no example,
and each finished PR's scrubbed row is checkpointed, so a month that fails partway resumes.

### Planned before the pilot month is read: GitHub's own thread-to-example conversion (2026-10-01)

The sizing's example projections borrow the Gerrit conversion, and the two denominators differ
(above), so GitHub's conversion is measured on a built pilot month before any GitHub organization
is admitted. **Method** (`scripts/github_conversion.py`): every PR the route lists for the month,
each counted with the sizing's own per-PR rule (`pr_threads`, moved out of `github_sizing.py` so
both read one definition); the numerator is the refined examples the route built from those PRs.
A PR the sizing scores zero (bot or AI author) keeps its examples in the numerator, so the rate
times the sizing's thread total projects the examples the route would build. A PR the route failed
to collect, or that GitHub no longer answers for at the census, counts on neither side, since its
examples are unknown; one withdrawn at collection keeps its threads, as the sizing counted them.
The script refuses when the listing differs from the snapshot's own count, when an example comes
from an unlisted PR, when failed PRs go unnamed, or when the month has no reviewer threads. The
interval is a 95% percentile bootstrap over PRs of the ratio. The sizing's own draws that fall in
the month are counted again by the census and their agreement reported, a check on the rule and
on the data since the draws were taken.

**Rule, fixed now.** `github_sizing_report.py` applies GitHub's conversion, not Gerrit's (kept in
the report for comparison only): an organization with a built pilot month uses its own interval,
the others borrow the span of every measured interval and are marked `borrowed`. The candidate
thresholds stay as registered (low end of projected examples at 3,700 for an H1 cell, 1,850 for
RQ2; borderline on the high end alone). OpenJDK 2024-11 is the first pilot month; Apache, LLVM,
.NET, Grafana and HashiCorp each get a 2024-11 pilot month in turn, read the same way, and the
table is re-derived as each lands. Written while the OpenJDK month was still being collected,
before any of its examples or counts were read, and amended before reading after an independent
review: failed and gone PRs left out of both sides, the refusals above, and the route now asks
again on resume for a PR whose failure was checkpointed, where it had replayed the failure.

### The exploratory second model family is Llama-3.1-8B, not Qwen3-8B (2026-10-01)

The registered model's contamination argument is that the corpus (from 2024-10) postdates the
checkpoint's publication. The exploratory second family, an H1 dev-window replication outside the
registered cells (ROADMAP Plan F), was listed as Qwen3-8B; Alibaba states no cutoff for it, the
model reports early 2025, which falls inside the training window, and it was published in 2025.
A sweep of current open-weight families (October 2026) against two requirements, open weights (RQ1
trains adapters, RQ2 reads their updates) and a checkpoint published before the corpus:

- Hosted models are out on the first: Claude Haiku 4.5 cannot be fine-tuned, Claude 3 Haiku's
  Bedrock fine-tuning ended with the model (2026-09-10), and hosted tuning elsewhere returns an
  endpoint, not weights.
- Gemma 4 (April 2026; 2B, 4B, 26B MoE, 31B), gpt-oss-20b (August 2025, MoE in MXFP4) and the
  Granite 4 hybrids (mostly Mamba-2 layers) postdate the corpus or do not share the dense
  attention and MLP projections the registered LoRA configuration adapts.
- Llama-3.1-8B (Meta model card: pretraining data to December 2023, released 2024-07-23, Llama 3.1
  Community License) meets both, at the registered size, with the same LoRA targets.
- Olmo 3 7B (Ai2, Apache 2.0, data to December 2024) overlaps the first two training months, but
  its training data is public, so exposure could be looked up rather than estimated; kept as the
  alternative if a reviewer presses on contamination.

Llama-3.1-8B-Instruct replaces Qwen3-8B in the plan; the membership probe reads its base
checkpoint, as Min-K%++ reads Qwen2.5-Coder-7B's. Not yet run.

### GitHub's own conversion on OpenJDK 2024-11: 0.234 [0.183, 0.293], and Grafana drops to borderline for RQ2 (2026-10-01)

Read as planned above (`github-conversion-openjdk.json`). The route listed 850 integrated PRs, all
counted (none failed, none gone): 307 carried a reviewer's inline comment, 525 examples were built
and 329 survived `refine`, which removed 196 as suggested edits, the reviewer having written the
target (a larger share than on the Gerrit corpora). Against 1,404 reviewer threads under the
sizing's rule, the conversion is **0.234, 95% interval [0.183, 0.293]**, inside the Gerrit range
it replaces (0.217 to 0.282) at the centre and wider at both ends. All 19 of the sizing's draws in
the month recount to the same thread counts, so the rule and the data agree. Nine PRs have more
than one page of comments and are undercounted, as in the sizing, which errs toward too few
threads and so a higher rate. `refine` leaves every GitHub example's successor kind unchecked, by
design: GitHub has no Gerrit revision kind, and the route's own upstream guard does that job.

**The table, re-derived** (`github-sizing-report.json`; OpenJDK on its own pilot, the rest on its
span, marked borrowed until their pilots are read): Apache and LLVM still reach an H1 cell and RQ2;
.NET reaches RQ2 and is borderline for H1; **Grafana is now borderline for RQ2** (low end 1,701
against 1,850); OpenJDK and HashiCorp stay borderline for both. The 2024-11 pilot months of the
other five are being collected.

### Hardening against October 2026 practice: what the study already leads on, and Plan H (2026-10-01)

Five literature sweeps (inference and design; evaluation and data; contamination; federated LoRA
privacy; conventions and fine-tuning), each paper opened on arXiv, DOI or the venue page; most
were read at abstract level, the full text where a claim below rests on it. Decided as ROADMAP
Plan H. Claims about this repository were checked against the code before being written here.

**Already at or beyond current practice.** The own-half, sibling-half and foreign contrast has no
counterpart: industrial studies (MetaMateCR, arXiv:2507.13499) compare a fine-tuned model with a
zero-shot one and never separate internal APIs from convention. Averaging estimates over
partitions with one crossed interval beats the median-over-splits rule (Chernozhukov et al.,
Econometrica 2025) and p-value merging (Gasparin, Wang and Ramdas, PNAS 2025); the SESOI,
bounded reading, outcome-neutral checks and seal go beyond the SE registered-report template
(arXiv:2602.09292). Deterministic, source-read bot rules beat LLM filtering of review data (Too
Noisy To Learn, MSR 2025, arXiv:2502.02757). The model-less baseline in the contamination battery
is what the MIA literature asks for (arXiv:2406.16201, arXiv:2406.17975) and few SE studies run.
The LoRA recipe (all attention and MLP projections, loss on the answer only, batch 16) matches
LoRA Without Regret (Thinking Machines, 2025). No prior work attributes an organization through
secure aggregation from LoRA updates, or ranks split designs by what their transmitted half leaks.

**Checked here and confirmed.**
- Min-K%++ is the registered primary exposure measure (registered decisions, "Contamination"),
  and the battery's model-less bag-of-words baseline (balanced accuracy 0.589) beats it (AUC
  0.540): the registration names an instrument this study's own data does not support.
- No checkpoint is pinned by revision in `sphragis/experiment/model.py`.
- `lora_config` ties alpha to 2r, so the scale is 2 at every rank and the rank-256 arm also takes
  larger steps; its readings do not isolate capacity.
- CodeReviewer's exact match compares whitespace-collapsed strings (`run_test_ref.py`), so the
  pilot entry of 2026-09-14 compared its 30.32% with this study's strict 0.200; the like-for-like
  figure is the normalized 0.222. The conclusion there (exact match discriminates) stands.
- `registered-decisions.md` described Holm as a fixed order; `holm_steps` implements the
  step-down. The wording now matches the code.
- The registered test window (2025-11 to 2026-10) is the period in which AI-assisted commits
  rose fastest (agent-to-agent review grew more than 100-fold over 2025, arXiv:2608.21311), and
  nothing in the pipeline reads AI trailers on successor commits.

**Sources, beyond those named above and in Plan H:** Maini et al., NeurIPS 2024 (dataset
inference); Hayes et al., NeurIPS 2025, arXiv:2505.18773; Cheng et al., Dated Data, COLM 2024,
arXiv:2403.12958; Heineman et al., arXiv:2508.13144; Miller, arXiv:2411.00640; Bowyer et al.,
ICML 2025, arXiv:2503.01747; Liu, Hu, Wu and Smith, NeurIPS 2022, arXiv:2206.07902; Melis et
al., S&P 2019, arXiv:1805.04049; Mitchell et al., arXiv:2606.10481; Athanasiou, Jung and
Palamidessi, ICLR 2026, arXiv:2603.02017; Vijayvergiya et al., AutoCommenter, arXiv:2405.13565;
Hora, Robbes and Zacchiroli, arXiv:2609.07542.

### AI-assisted targets: 11 of OpenStack's 214 dev-window changes carry an AI trailer; Wikimedia none (2026-10-01)

`ai-trailers.json` (`scripts/ai_trailers.py`). OpenInfra's AI policy (approved 2025-07-08) asks
for `Assisted-By:` or `Generated-By:` trailers on AI-assisted commits, and the raw snapshots carry
no commit messages, so each trailer is a Gerrit `message:` search bounded by `mergedbefore:` the
test window's start (no sealed change is requested), and each hit's merged commit message is read.
A change is flagged when a trailer line's value names an AI tool or model; the windows are the
corpus's own, refined examples deduplicated and split as the study loads them. Corrected before
this entry was written: Gerrit's `message:` matches words anywhere, so only trailer lines count;
most OpenStack `Generated-By:` lines name the community's scripts (1,132 changes, e.g.
`openstack/releases:tools/...`), counted apart as tool-generated; and a tool name that is also a
personal name (Devin, Junie, Cline) counts only where the value names a tool, never as a
co-author. An independent review found the first denominators were the refined rows before dedup,
and that the trend was read off examples clustered within changes; both are fixed here.

| OpenStack | changes flagged | examples flagged |
|---|---|---|
| train | 20 of 1,646 (1.22%) | 62 of 4,006 (1.55%) |
| dev | 11 of 214 (5.14%) | 45 of 515 (8.74%) |

Wikimedia: none of 4,184 train or 747 dev examples. The tools named are Claude (76 trailers),
Cursor (30), JetBrains Junie (12), Gemini (7), OpenAI models (9) and Copilot (2). Counted by change, OpenStack's
flagged share rises about fourfold from train to dev, on 11 changes; disclosure became OpenStack
policy on 2025-07-08, inside the training window, so the rise mixes more AI use with more
disclosure. The flag is per change, from the merged commit message: it misses undisclosed use and
flags every patch set of a change whose trailer arrived late, so it is neither a bound nor an
estimate of AI-written targets. Four OpenStack Change-Ids recur across branches of one project
(pilot and train only), which the (project, Change-Id) match cannot tell apart. For Plan H: the
flag is in place for the registered estimate without flagged examples, registered before the seal.

### The raw snapshots keep Gerrit account numbers outside `_account_id`; the examples do not (2026-10-01)

Found while checking whether reviewer overlap can be read from raw snapshots. `scrub` replaces
every `_account_id` value and every address with a salted pseudonym, but two other places carry
the raw Gerrit account number: `attention_set` and `removed_from_attention_set` are dictionaries
keyed by it, and their `reason` text names it as `<GERRIT_ACCOUNT_n>` (lines with one: OpenStack
12,450, Wikimedia 19,134, AOSP 5,215, Qt 9,910 across the raw months on disk). Account numbers are
public on each host and resolve to a person, so the raw snapshots are not pseudonymous in full.
No refined or built example holds one (all four corpora checked), so nothing derived, committed or
released is affected; the GitHub route's rows have no attention sets. The fix to `scrub` waits
for the next build-rules change, since `scrub.py` is in `BUILD_SOURCES` and an edit stales every
frozen month; cleaning the snapshots already on disk is a rewrite of raw data, the same decision
as purging withdrawn changes, and is AJ's (ROADMAP Plan A). Until then the claim is that
identities are pseudonymised in everything derived from the raw snapshots, not in the snapshots.

### Reviewers are shared across halves; the reviewer analysis reads exposure, not a shared-reviewer split (2026-10-01)

`reviewer-overlap.json` (`scripts/reviewer_overlap.py`), metadata only, no outcome read. A
change's reviewers are the pseudonymous accounts in its attention-set history other than its
owner, change-level rather than the author of the example's own comment (the built examples do
not keep it). Halves are the registered largest-first assignment; windows the corpus's own.

| | OpenStack | Wikimedia |
|---|---|---|
| dev examples sharing a reviewer with the sibling half's training data | 482 of 497 (97%) | 649 of 700 (93%) |
| ... sharing two distinct reviewers with it | 365 of 497 (73%) | 430 of 700 (61%) |
| reviewers in both halves' training data | 236 (365 and 376 per half) | 176 (260 and 236) |
| exposure, median [10th, 90th percentile] | 0.028 [0.0005, 0.115] | 0.016 [0.0010, 0.091] |

Exposure is the share of the sibling half's training examples that come from changes one of the
dev example's reviewers reviewed (nearest-rank quantiles); 14 OpenStack and 36 Wikimedia dev
examples sit in projects with no half and are left out, as the placebo corpus leaves them out.
Attention sets can hold CI or bot accounts, and no raw account carries a service tag, so they
cannot be filtered; one Wikimedia account attends 1,978 changes and owns two. The two-reviewer
row is the check against that, since no single account can make an example count there. Almost every dev example shares some reviewer with its sibling
half, so the shared-reviewer split ROADMAP Plan H planned would leave one side nearly empty, and a
foreign organization shares none: the sibling-over-foreign gain the house-style claim rests on is
the place a reviewer effect could hide. Exposure varies over two orders of magnitude, so the
analysis to register is a moderation of the sibling-over-foreign contrast by exposure (does the
sibling's advantage grow with how much of its training its own reviewers wrote), as a secondary
before the seal, change-clustered as the primary contrast is.

### Checkpoints pinned to the revisions every run used (2026-10-01)

Nothing passed a revision when loading a checkpoint, so every load read the Hub's `main`, and
both 7B repositories changed their config and tokenizer files on 2024-11-18, after publication.
The cluster's cache held one revision of each for every run to date: Qwen2.5-Coder-7B-Instruct
`c03e6d3` (README-only changes after 2024-11-18) and Qwen2.5-Coder-7B `0396a76`; the 1.5B dev
model is pinned at its current `2e1fd39`. `MODEL_REVISIONS` in `sphragis/experiment/model.py`
now passes them to every load, and a checkpoint without one refuses to load. Past runs are
unaffected: they read these revisions.

### LLVM's own conversion: 0.255 [0.231, 0.280]; LLVM reaches H1 and RQ2 on its own pilot (2026-10-02)

`github-conversion-llvm.json`, read as planned (2026-10-01). LLVM's 2024-11 lists 2,710 PRs, all
counted (none failed or gone): 1,069 carried a reviewer's inline comment, 1,330 examples were built
and 989 survived `refine` (340 removed as suggested edits). Against 3,872 reviewer threads under
the sizing's rule the conversion is **0.255, 95% interval [0.231, 0.280]**, tighter than OpenJDK's
on three times the threads, and all 19 of the sizing's draws in the month recount the same.
LLVM's month was collected after the retry-on-resume fix, so its `github_rules` digest differs
from OpenJDK's; no PR in either month failed, so the fix changed nothing in either.

**The table, re-derived** (`github-sizing-report.json`): LLVM on its own pilot projects 8,239 to
19,706 examples and reaches an H1 cell and RQ2; OpenJDK stays borderline for both on its own;
the others borrow the measured span, unchanged by LLVM's interval since it lies inside OpenJDK's,
so their classes stand (Apache H1 and RQ2, .NET RQ2 with H1 borderline, Grafana and HashiCorp
borderline). Apache's and .NET's pilot months are being collected.

### .NET's own conversion: 0.241 [0.212, 0.272]; .NET stays RQ2-size and borderline for H1 (2026-10-02)

`github-conversion-dotnet.json`. .NET's 2024-11 lists 4,114 PRs, all counted: 1,633 were opened
by a bot or agent the route recognises and not collected (1,739 under the sizing's wider name
rule, which counts them zero), 737 carried a reviewer's inline comment, 1,098 examples were built
and 489 survived `refine`, which removed 609 as suggested edits. Suggestion threads are 1,078
beside 2,026 other reviewer threads, the largest share of the three pilots, so .NET reviewers
write the fix themselves more often than OpenJDK's or LLVM's. Against those 2,026 threads the
conversion is **0.241, 95% interval [0.212, 0.272]**; all 15 of the sizing's draws in the month
recount the same. On its own pilot .NET projects 2,398 to 19,122 examples, so it reaches RQ2 and
stays borderline for an H1 cell; the three measured intervals all lie inside OpenJDK's, so the
borrowed span and the other classes are unchanged (`github-sizing-report.json`).

### Grafana's own conversion: 0.231 [0.202, 0.261]; Grafana reaches RQ2 again, narrowly (2026-10-02)

`github-conversion-grafana.json`. Grafana's 2024-11 lists 3,227 PRs, all counted: 973 opened by a
bot or agent were not collected, 579 carried a reviewer's inline comment, 663 examples were built
and 306 survived `refine`. Suggestion threads are 761 beside 1,325 other reviewer threads, as
high a share as .NET's. Against those 1,325 threads the conversion is **0.231, 95% interval
[0.202, 0.261]**; all 15 of the sizing's draws in the month recount the same. On its own pilot
Grafana projects 1,880 to 12,104 examples, so its low end clears RQ2's 1,850 by 30 and it is an
RQ2 candidate again (it had dropped to borderline on the span borrowed from OpenJDK); H1 stays
borderline. The four measured conversions so far (0.231 to 0.255) are close to one another and
to the Gerrit range they replaced (`github-sizing-report.json`). Apache's census is running and
HashiCorp's pilot month is being collected.

### HashiCorp's own conversion: 0.222 [0.169, 0.279]; HashiCorp stays borderline for both (2026-10-02)

`github-conversion-hashicorp.json`. HashiCorp's 2024-11 lists 2,194 PRs, all counted: 431 opened by
a bot or agent were not collected, 282 carried a reviewer's inline comment, 444 examples were built
and 131 survived `refine`. It is the only pilot where reviewers open more threads with a
suggestion block (669) than without one (590), so most of its review edits are written by the
reviewer, and `refine` removes them. Against the 590 the conversion is **0.222, 95% interval
[0.169, 0.279]**, the widest of the five for having the fewest threads; all 17 of the sizing's
draws in the month recount the same. On its own pilot HashiCorp projects 154 to 4,220 examples
and stays borderline for an H1 cell and for RQ2. Its interval widens the span Apache borrows
(Apache's census is running), which lowers Apache's low end to 8,720, still past an H1 cell
(`github-sizing-report.json`). Five pilots in, the measured conversions run from 0.222 to 0.255.

### Apache's own conversion, 0.281 [0.259, 0.304]; all six GitHub candidates now sized on their own pilots (2026-10-02)

`github-conversion-apache.json`. Apache's 2024-11 lists 11,083 PRs, all counted: 2,051 opened by a
bot or agent were not collected, 2,241 carried a reviewer's inline comment, 3,370 examples were
built and 2,453 survived `refine`. Against 8,736 reviewer threads the conversion is **0.281, 95%
interval [0.259, 0.304]**, the highest and the tightest of the six; all 15 of the sizing's draws
in the month recount the same. Its suggestion threads (1,851) are a small share beside .NET's,
Grafana's and HashiCorp's. Across the six, a larger share of suggestion threads goes with a lower
conversion, roughly (HashiCorp's is the largest share and the lowest rate, Apache's and LLVM's the
smallest shares and the highest rates; .NET and OpenJDK break the order), as expected when a
reviewer who writes the fix leaves an example `refine` removes.

**The table, every organization on its own pilot month** (`github-sizing-report.json`; the
borrowed span is no longer used):

| org | conversion (95%) | projected examples | H1 cell | RQ2 |
|---|---|---|---|---|
| Apache | 0.281 [0.259, 0.304] | 13,373 to 39,320 | yes | yes |
| LLVM | 0.255 [0.231, 0.280] | 8,239 to 19,706 | yes | yes |
| .NET | 0.241 [0.212, 0.272] | 2,398 to 19,122 | borderline | yes |
| Grafana | 0.231 [0.202, 0.261] | 1,880 to 12,104 | borderline | yes |
| OpenJDK | 0.234 [0.183, 0.293] | 1,192 to 5,298 | borderline | borderline |
| HashiCorp | 0.222 [0.169, 0.279] | 154 to 4,220 | borderline | borderline |

With OpenStack and Wikimedia, that is four organizations of H1-cell size (OpenStack, Wikimedia,
Apache, LLVM) and six of RQ2 size (adding .NET and Grafana), the same classes the borrowed Gerrit
conversion gave except that Grafana's RQ2 margin is now 30 examples. Each is a candidate, not
admitted: admission still needs its corpus built and the split criteria met, and how the H1
pass rule reads over four to six cells, and whether these enter Stage 1 as candidates or
members, are AJ's decisions (ROADMAP).

### Backports of code older than the corpus: 19 of 4,006 OpenStack training examples are backports with no original in the corpus (2026-10-02)

`backport-share.json` (`scripts/backport_share.py`), metadata only. ROADMAP Plan H asked whether
pre-cutoff code enters through cherry-picks: a change's window is its creation month, so a
backport created inside the corpus can carry code first written before the checkpoint. A backport
that keeps its original's Change-Id can be traced, and the examples keep no branch, so each one is
read two ways. When every change with its (project, Change-Id) sits on a release, maintenance or
deployment branch (as the hosts name them, from OpenStack's `stable/` and StarlingX's `r/stx` to
MediaWiki's `REL1_xx`, `fundraising/REL1_xx` and `deploy/wmf/`), its original is not in the corpus
and may predate it. When any does, it may be such a backport, whose original is in the corpus and
postdates the checkpoint with it.

| | backport, no original in the corpus | possibly a backport |
|---|---|---|
| OpenStack pilot | 5 of 532 (0.9%) | 41 (7.7%) |
| OpenStack train | 19 of 4,006 (0.5%) | 483 (12.1%) |
| OpenStack dev | 0 of 515 | 43 (8.3%) |
| Wikimedia pilot | 6 of 582 (1.0%) | 60 (10.3%) |
| Wikimedia train | 7 of 4,184 (0.2%) | 258 (6.2%) |
| Wikimedia dev | 2 of 747 (0.3%) | 56 (7.5%) |

Every example matched a raw change. The first column is the traceable route for code older than
the corpus, about one percent or less in every window; it is excluded in a sensitivity analysis
rather than looked up line by line against every branch. It is not a ceiling: a revert, a
re-proposal under a new Change-Id or a hand copy carries old code untraced, which only a
line-level lookup would find. The second column is also a deduplication fact: up to 12% of an
organization's examples share a Change-Id with a change on another branch, which the study's
change-level grouping keeps on one side of every window boundary. An independent review widened
the branch names (the first pattern missed `deploy/wmf/`, `fundraising/REL`, `bugfix/` and
`r/stx`) and corrected an earlier wording of the first column as an upper bound.

### Planned before any run: an open-weight rater at pinned weights on the label audit (2026-10-02)

The October 2026 hardening plan (ROADMAP Plan H, on the GitHub-route branch): raters A and B ran through an API, so the audit cannot be rerun on them once they
are retired. `scripts/label_audit_open_rater.py` adds a rater anyone can rerun: Qwen3-14B (Apache
2.0, revision `40c0698`), greedy, thinking off, labelling the same 383 audited examples under the
committed v2 rubric and shown only the fields A, B and the human saw. Its agreement with each of
them (raw agreement, kappa, AC1 and specific agreement, on the five labels, collapsed to valid
or not, and on outside_names) is read with the audit's own statistics, each pair on the items
both raters answered (the human's 152 checked items for the human pair). **Reading, fixed now:**
it is adopted as the audit's reproducible rater if every item parses and its label kappa with
the human reaches the lower end of the locked `human~A` label interval in `label-audit-v2.json`
(the script reads it from there and records the decision); otherwise it is reported as tried and
not adopted, as the decision model was (2026-09-30). That bar is lenient, since rater A agrees
with the human less than with rater B, which is the reason to report all three pairs beside it.
The items are the refined examples the audit sampled, read through `refined_examples`; an
audited example a later refinement removed (the audit drew from corpus v2) is left out rather than
rebuilt, listed by id, and every pair is read on the items that remain. The committed rubric differs from the raters' copy only
in its worked example (invented here, a corpus item there).

### The open-weight rater is adopted by its rule, and it shows the two model raters agree with each other more than with anyone else (2026-10-02)

`label-audit-v2-open-rater.json` (labels `label-audit-v2-open-rater-labels.json`, SPORC job
21795722, six minutes on one A100). Qwen3-14B at pinned weights labelled all 358 items still in
the refined corpus, none unparsed (the 25 audited examples a later refinement removed are left out,
13 of them human-checked, so the human pairs read on 139 items). **By the rule fixed beforehand it
is adopted:** its label kappa with the human, 0.254 [0.102, 0.404], reaches the lower end of the
locked `human~A` interval, 0.154. That bar was lenient by design, so the comparators on the same 139
items carry the reading: the human agrees with rater A at 0.289 and with rater B at 0.343, so the
open rater sits just below A, its interval overlapping both. Collapsed to valid or not, its kappa
with the human is 0.367.

**What it shows about the audit.** On the same 139 items raters A and B agree with each other at
0.655, about twice what either reaches with the human or with the open rater (0.207 with A and
0.224 with B over all 358). Two raters from one model family agreeing is weaker evidence than it
looked: some of that agreement is a shared way of judging, not shared correctness. The audit's
conclusion rests on the human's agreement with the raters, which this leaves where it was; what
changes is that A~B is no longer read as an independent replication. The audit now has a rater
anyone can rerun at fixed weights.

### The registered 7B on a 40 GB A100: the registered rank fits only at the margin, and the rank-256 and dual-adapter runs do not (2026-10-03)

`memory-probe-sporc.json`, SPORC job 21796973 (A100-PCIE-40GB, 42.43 GB as the device reports
it, pinned at 592b11e). `scripts/memory_probe.py` trains the registered 7B with `train_adapter`
for two optimiser steps a cell on synthetic items of fixed length, at the registered rank and at
256, then runs the registered fp32 generator over a prompt one token under the training bound.
Training runs one item per micro-batch, so the longest item sets the peak, and no item over
2,048 tokens can be trained on. The CUDA context and libraries hold 0.55 GB outside PyTorch's
allocator.

| rank | item tokens | peak allocated GB | peak reserved GB | seconds a step |
|---|---|---|---|---|
| 32 | 512 | 22.77 | 23.28 | 3.02 |
| 32 | 1024 | 28.86 | 29.63 | 6.52 |
| 32 | 2048 | 41.06 | 41.78 | 10.81 |
| 256 | 512 | 32.01 | 32.70 | 4.84 |
| 256 | 1024 | 38.10 | 39.31 | 9.12 |
| 256 | 2048 | overflow (reached 40.85) | | |

| adapter | prompt + new tokens | peak allocated GB | peak reserved GB | seconds |
|---|---|---|---|---|
| none | 2047 + 256 | 31.62 | 33.00 | 10.34 |
| rank 256 | 2047 + 256 | 34.22 | 38.13 | 12.02 |

**The registered rank fits at every admissible length in a clean cell, with almost no room at the
bound**: at 2,048 tokens the reserved peak plus the memory outside the allocator leaves 0.10 GB.
Real runs reach that bound. The rank-32 client-update runs on GH200s peaked at 41.07 to 41.10 GB
allocated (`client-updates-cpp-early.json`, `client-updates-cpp-256-c256.json`,
`client-updates-cpp-rebuilt-c128.json`), which matches this probe's 2,048-token cell and leaves
0.78 GB on an A100 before fragmentation; their reserved peaks, 43.72 to 45.08 GB, are above the
A100's 42.43. Wikimedia's partition runs on the stack branch peak lower, at 39.91 GB allocated
and up to 45.39 GB reserved. PyTorch's allocator behaves the same on both GPUs: on a failed
allocation it releases unused cached segments and retries, but fragmented blocks stay held, so a
run whose reserved peak exceeds the device is not shown to fit by its allocated peak.

**Two kinds of run cannot fit an A100.** The rank-256 branch overflows at 2,048 tokens here, and
the committed GH200 rank-256 runs (`rq1-windows-r256.json` and its seeds) peaked at 47.4 GB
allocated. The dual-adapter client updates peaked at 44.65 GB
(`client-updates-dual-cpp-rebuilt-c128-t2.json`).

**Inference fits**, with 3.75 GB to spare even with a rank-256 adapter attached. Evaluation
prompts are not capped at the training bound, but in fp32 the cache grows by about 115 KB a token,
so a longer prompt moves this little.

**Decided: the 7B GPU work stays off the A100s.** It runs on TIGRIS GH200s, where every 7B result so
far ran, or on SPORC's 80 GB H100 node. A confirmatory set runs on one GPU type anyway, since mixing
GPU types confounds the contrast with hardware (2026-09-17 above), and an A100 would carry the
registered rank with under a gigabyte of allocated headroom and less than its reserved peak. If an
A100 run is ever needed, `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` is the standard lever
against fragmentation under varying sequence lengths (torchtune issue 1185); it changes allocation,
not arithmetic, and would need its own trial at the bound first.

Seconds per step are for the GPU alone at fixed lengths. A real step averages over the corpus's
length distribution, so a job's `--time` is sized from its own logged steps, not from this table.

### Wikimedia's simulation at the lower-bound window: two-cell bounds +0.0268 and +0.0246 (2026-10-03)

`partition-sensitivity-wikimedia.json`, SPORC job 21794712 (CPU only, pinned at 8c87f28 with the
arguments of OpenStack's rerun), in place of TIGRIS job 211288, which was cancelled when the TIGRIS
queue slipped. Its placebo input is read from the cluster data root; that file, redacted, is
byte-identical to the committed `rq1-placebo-wikimedia.json`. 1,000 studies per power step and
4,000 null studies, K = 16, N = 1,850, the 2,848-change lower-bound window, and `sigma_run`
calibrated on the pilot's 429 changes:

| spread point | spread | sigma_run | FP 97.5% | FP 95% | detects 97.5% / 95%, two cells | null bounded (97.5%, two cells) | reproducibility failure |
|---|---|---|---|---|---|---|---|
| pilot 90% lower | 0.0094 | 0.0080 | 0.0145 | 0.0255 | +0.0238 / +0.0223 | 0.987 | 0.000 |
| pilot estimate | 0.0112 | 0.0100 | 0.01425 | 0.027 | +0.0246 / +0.0230 | 0.988 | 0.004 |
| sizing bound (90% upper) | 0.0141 | 0.0132 | 0.015 | 0.029 | +0.0268 / +0.0246 | 0.990 | 0.029 |
| pilot 99% upper | 0.0172 | 0.0165 | 0.016 | 0.0285 | +0.0289 / +0.0276 | 0.989 | 0.088 |

**The false-positive rate sits slightly above nominal at every point**, by at most about two Monte
Carlo errors (0.0018 at 0.0125, 0.0025 at 0.025, over 4,000 null studies). **Reproducibility holds
at the spread K was sized on** (0.029 against beta = 0.05) and fails past it (0.088 at the 99%
bound), as sizing at a 90% bound intends.

**Read under the registered rule** (bounds are the detectable effects at the sizing bound, at the
cell count of the admitted set): with OpenStack and Wikimedia admitted, Wikimedia's bounds are
**+0.0268 at 97.5% and +0.0246 at 95%**, each cell at power 0.9747. The one- and three-cell bounds
are in the artifact (`by_cells`) for an admitted set of another size; whether H1 spans more cells
is an open decision. Because the window is a lower bound, these bounds are conservative. The
Stage 1 figures move once OpenStack's rerun (job 21794711) lands.

### OpenStack's simulation on the twelve-month window: two-cell bounds +0.0248 and +0.0234 (2026-10-03)

`partition-sensitivity-openstack.json`, SPORC job 21794711 (CPU only, pinned at 89753ef), in
place of TIGRIS job 210563, which was cancelled when the TIGRIS queue slipped. It replaces the
artifact of 2026-09-30, which ran on the ten-month 1,635-change window at 300 trials per step.
Its placebo input is read from the cluster data root; that file, redacted, is byte-identical to the
committed `rq1-placebo-openstack-v3.json`. 1,000 studies per power step and 4,000 null studies,
K = 24, N = 1,850, and the twelve-month projection (2,017.6 changes, simulated at 2,017, rounded
down), with `sigma_run` calibrated on the pilot's 206 changes:

| spread point | spread | sigma_run | FP 97.5% | FP 95% | detects 97.5% / 95%, 2 cells | null bounded (97.5%, 2 cells) | reproducibility failure |
|---|---|---|---|---|---|---|---|
| pilot 90% lower | 0.0118 | 0.0085 | 0.0125 | 0.02325 | +0.0220 / +0.0202 | 0.991 | 0.000 |
| pilot estimate | 0.0140 | 0.0111 | 0.0125 | 0.0235 | +0.0232 / +0.0210 | 0.991 | 0.003 |
| sizing bound (90% upper) | 0.0177 | 0.0152 | 0.012 | 0.0255 | +0.0248 / +0.0234 | 0.991 | 0.022 |
| pilot 99% upper | 0.0215 | 0.0195 | 0.01075 | 0.02575 | +0.0274 / +0.0256 | 0.991 | 0.077 |

**The false-positive rate sits at or within Monte Carlo error of nominal at every point**
(0.01075 to 0.0125 against 0.0125, 0.02325 to 0.02575 against 0.025, Monte Carlo errors 0.0018
and 0.0025 over 4,000 null studies). **Reproducibility holds at the spread K was sized on**
(0.022 against beta = 0.05) and fails past it (0.077 at the 99% bound), as sizing at a 90% bound
intends.

**Read under the registered rule at two cells**, the count once Wikimedia's admission lands:
OpenStack's bounds are **+0.0248 at 97.5% and +0.0234 at 95%**, each cell at power 0.9747. The
one- and three-cell bounds are in the artifact (`by_cells`). Against the replaced artifact
(+0.0239 and +0.0223 at a per-cell power of 0.928) the bounds rise by about 0.001; the two runs
differ in per-cell power, window size, trials and resamples, and the rise is within the replaced
run's bisection resolution, so no one cause is read from it. `registered-decisions.md` and the
Stage 1 sample-size paragraph take OpenStack's figures from this artifact.

### Decided: H1 stays intersection-union over the admitted Gerrit organizations; the GitHub organizations are a registered replication on a second platform (2026-10-04)

AJ delegated the route spec's two open questions (highest-quality research, decided from current
practice). Both are decided before any GitHub organization has a corpus beyond its pilot month and
before any test window is fetched. This replaces the 2026-10-01 rule that listed the GitHub
organizations as candidates behind Qt and Chromium.

**1. How H1 reads over more organizations: the intersection-union rule stays.** H1 asks whether
learned style transfers within the evaluated projects *in every admitted organization*, which is
the claim a perimeter drawn around an organization needs; an intersection-union test makes it at
the registered level with no adjustment across cells (Berger, Technometrics 1982). Each added cell
raises every cell's power target, 0.95^(1/k): 0.9747 at two cells, 0.9830 at three, 0.9873 at
four, and OpenStack's bound at 97.5% moves from +0.0230 at one cell to +0.0248 at two and +0.0261
at three (`partition-sensitivity-openstack.json`, `by_cells`). A per-organization reading with a
heterogeneity estimate was the alternative. With two to four confirmatory cells the between-
organization variance is not estimable with useful precision: the Cochrane Handbook (6.5,
November 2024, chapter 10) uses the Hartung-Knapp-Sidik-Jonkman interval only above two studies,
warns it is overly wide with very few, recommends prediction intervals from about five, and
advises against meta-regression below about ten studies. So the pass rule is unchanged, and two
readings beside it answer the other question, neither binding a verdict: the partial conjunction
"at least r of k" (registered 2026-10-02), and a random-effects summary over every organization
read, Gerrit and GitHub (REML, the HKSJ interval from three organizations, a prediction interval
from five), with each platform's subgroup summary reported descriptively and no moderator test.
If Qt and Chromium are both admitted, H1 has four cells, and every cell's simulation is rerun
with `--cells 4` before the seal; the artifacts hold one to three today.

**2. The GitHub organizations: a registered replication, not H1 candidates.** Two reasons, either
sufficient. *Platform.* On GitHub, review before merging depends on each project's settings and is
often optional, where Gerrit's is enforced before a change lands, and GitHub pull requests carry
fewer review comments per file (Sun, Wu, Assunção and Stolee, arXiv:2603.15935, March 2026,
comparing test-code review on both). Inside an intersection-union H1, a GitHub null would fail the
hypothesis for a reason the design does not study. *Power.* This study adopted the Nature
registered-report standard of a priori power 0.95 for every proposed hypothesis test (2026-09-30),
so each confirmatory cell needs its simulated bound at Stage 1. Each GitHub organization has one
built pilot month. A corpus, its admissible list, a development pilot (22 runs at OpenStack's
measured 1.44 GH200-hours each, 2026-09-29) and a simulation (24 and 32 hours on 32 cores for
Wikimedia and OpenStack, SPORC jobs 21794712 and 21794711) cannot be ready for every candidate by
2026-11-20, and a cell without its bound at Stage 1 cannot be confirmatory. Chromium's corpus
deadline (2026-10-23) is the precedent for admitting only what is ready. Adding the organizations
by amendment after in-principle acceptance, as a secondary hypothesis, was the other option; it
is a protocol change that needs the editors' approval, so the family is registered now instead.

**The family, as registered.** Membership is fixed at Stage 1: the organizations, in the order
Apache, LLVM, .NET, Grafana (sizing table above), whose pilot, train and development windows are
collected, frozen and split-checked at N = 1,850 by 2026-11-20. The Stage 1 report names them;
one not ready by then is reported as not collected, and no organization joins afterwards, so the
family and the summary across organizations cannot be chosen after any result. Each member is
read on H1 only, with the Gerrit cells' windows, rules and estimand, on the two-sided 97.5%
interval (one-sided 0.0125, the stricter Holm step); its K comes from its own development pilot
and its bound from its own simulation, both fixed before its test window is fetched, so no bound
is chosen after the data. The family's reported outcome is the partial conjunction r over its
members at one-sided 0.0125, with every cell's verdict; it binds no verdict on H1 or H2. .NET and
Grafana are RQ2's federation members whether or not they enter the family. OpenJDK and HashiCorp
stay borderline and are not collected unless RQ2's sizing needs them.

### The readings across organizations implemented, before any test window (2026-10-04)

`sphragis/experiment/across.py`, and four fields on every H1 cell from `h1_over_partitions`:
`meaningful` (lower bound above the SESOI, per level), `p_one_sided` (the share of the cell's own
bootstrap draws at or below zero, the registered p-value), `bootstrap_se` (the draws' standard
deviation, the cell's weight in the summary) and `resamples` (the draw count, which the reading
checks against the level). Choices made in the implementation, each before any
reading exists:

- **The modified HKSJ interval**, the residual scale held at one or above (Röver, Knapp and Friede,
  BMC Medical Research Methodology 2015), recommended when few studies of unequal precision
  contribute, as here; the plain HKSJ interval can come out narrower than the fixed-effect one.
- **REML at its global maximum**, the Cochrane Handbook's default estimator: the restricted
  likelihood read on zero and a log grid (50 points a decade over twelve decades below ten times
  the larger of the estimates' squared range and their largest variance), the best point refined
  by golden-section search. Fisher scoring from zero, the first implementation, failed to converge
  on 9 of 1,500 realistic datasets in the first review's probe (oscillating against the zero
  boundary) and stopped at a lesser peak on others, since the restricted likelihood can have two.
- **The prediction interval** on k - 2 degrees of freedom around the modified-HKSJ standard error
  (Higgins, Thompson and Spiegelhalter 2009), from five organizations only. It under-covers when
  the between-organization variance is small and study sizes vary (Partlett and Riley, Statistics
  in Medicine 2017), so it is read as descriptive.
- **Each platform's subgroup** gets the same summary over its own organizations, from two of them,
  reported descriptively; no moderator test (see the decision above).
- **The partial conjunction** is made non-decreasing in r, so "at least r" is never rejected
  without every smaller r; the Bonferroni form holds under any dependence between cells. A cell's
  p-value is below the level exactly when its percentile interval's lower bound is above zero only
  when the resample count times the level is whole (10,000 draws at 0.0125 or 0.025), so the
  reading refuses any other count, and the comparison is rounded so float noise in the level
  cannot decide a tie.

Checked against values computed independently with scipy: t quantiles over 1 to 60 degrees of
freedom; the intervals written out with numpy; and REML against a 30,001-point grid refined by
bounded minimisation on 4,000 generated datasets (2 to 12 organizations, standard errors 1e-4 to
1e-1, between-organization deviation 0 to 1), where the largest restricted-likelihood gap is
4e-14; a second review checked 10,000 more and 1,814 two-peaked likelihoods, worst gap 3.6e-14.
Six datasets the first implementation got wrong on this generator (two non-convergent, four at a
lesser peak) are regression tests in
`tests/unit/experiment/test_across.py`. Standard library only.

### A related-work pass for October 2026: what is new, what is taken, and what the design adds (2026-10-04)

Four independent searches (RQ1's neighbours, RQ2's attacks and defences, methodology, and the
federated-agents framing), each reading what this log, the intake file and the bibliography
already hold, verifying every identifier and reading the closest works in full.

**RQ1.** Nothing found pre-empts the decomposition (own half against sibling half against a
foreign organization, on review-driven refinement, over repeated partitions). One sentence of the
Stage 1 background is false: Giagnorio, Martin-Lopez and Bavota (TOSEM 35(1), 2025,
doi 10.1145/3725732, read in full) fine-tune per organization for code completion (Apache,
Spring, 136 developers). The organization-tuned model beats the generic one by 7.84 and 2.84
exact-match points on average, and in a separate comparison organization data beats generic data
of equal size, with developer data finer still. They hold no project out and test no foreign
organization. An in-house model resolves more review comments than a general one (MetaMateCR,
arXiv:2507.13499: 67.96% against GPT-4o's 59.22% exact match on 206 examples), without separating
conventions from ability; Google's deployed resolver (Frömmgen et al., ICSE-SEIP 2024) is cited
for deployment, not for that comparison. Rules files are measured on task success and instruction
following (Gloaguen et al., arXiv:2602.11988v3: developer-written files +2.4%, not significant;
generated ones slightly negative), not on whether code follows a team's conventions.

**RQ2.** Nothing pre-empts the claim that a split design's transmitted half identifies its source.
The nearest are user inference on the final model (Kandpal et al., EMNLP 2024; AUROC 0.88 with
users as Enron senders, 0.66 as news domains), update re-linking by clustering (Xu et al., ECAI
2023), and a theorem that source inference falls to chance once only sums are released
(Athanasiou et al., ICLR 2026). This log's aggregate results fall outside its assumptions, since
there the server knows which clients took part in each round. FedRand attacks its own shared half at the record level, so the claim is narrowed to
source.

**Methodology.** The LLM-in-SE guidelines (Baltes et al., arXiv:2508.15503, accepted at EMSE)
ask for model versions, configuration, prompts and run dates to be reported; the Stage 1 report
gains them, with the training budget. About one exact-match failure in six is a correct rewrite
(15.7% and 17.4% of non-matching predictions, Tufano et al., TSE 2024), which could differ by arm, so "conservative for a difference" is withdrawn and a Stage 2
audit is registered. The crossed interval is Owen's pigeonhole bootstrap (Annals of Applied
Statistics 2007), and the three verdicts are conditional equivalence testing (Campbell and
Gustafson, PLOS ONE 2018); both are now cited by name. Campbell and Gustafson set the margin at
the smallest effect of interest; this design's margin is each cell's detectable effect, a choice
the report states. The label audit has a single human rater, where the guidelines' example
procedure uses two or three; reported as a limitation.

**Framing.** A shared-and-private split of agent knowledge is no longer new: Federated Agent
Optimization (Yang et al., arXiv:2610.01195, 2026-10-01) defines the field, and FedWorld
(arXiv:2608.01561), ShareMem and FederatedSkill each split rules, memories or skills into shared
and private, by server evidence or an LLM's judgment, not declared by the owner from provenance. What remains unclaimed, after reading the
closest in full: the boundary declared by the data owner before training, by each example's
provenance; tacit review conventions as what is learned, with a measured test of where learning
stops transferring; and attributing the shared part to its source as the privacy audit.

**Added to the design**, all exploratory and before the seal: a rules-file comparator and
retrieval at k = 1 and 3 (registered decisions), the Stage 2 exact-match audit, a renamed-identifier
exposure check, and for RQ2 a direct test of the aggregation theorem, user inference as the
final-model baseline and stronger learned attackers (ROADMAP).

### The replication gate implemented beside `design()` (2026-10-05)

`replication()` and `replication_gate()` in `sphragis/experiment/decomposition.py` read the
GitHub family as registered on 2026-10-04. The family takes only Apache, LLVM, .NET and Grafana,
in that order; a Gerrit organization is refused there, as `design()` refuses a GitHub one, and a
registered organization outside the members is reported as not collected.

The members are a constant, `REPLICATION_MEMBERS`, set by the commit that freezes them at Stage 1,
never an argument; until then the gate refuses to read the family, and afterwards it refuses a
cell or a bound for any organization outside them, so none joins later. Each member's bound comes
by level from its own partition simulation (`sensitivity_bounds`), must be a positive finite
number, and must equal the bound its cell was computed under, which `h1_over_partitions` now
records in the cell. The gate also refuses fewer than 1,000 resamples, a resample count that puts
the 0.0125 bound between draws, a missing field, and a p-value that disagrees with its interval
(below 0.0125 exactly when the lower bound is above zero). It reads each verdict from the cell's
two-sided 97.5% interval and r from the partial conjunction at one-sided 0.0125. The 97.5% level
is registered as fixed, not as a Holm step. An empty family has no r.

Each cell now records the organization it was computed for. The checks every reading of an H1
cell needs are one function, `require_readable` in `across.py`, run by both this gate and
`across_organizations`, now in `cells.py` beside the level-key helpers and the registered
test-read constants, so the confirmatory gate does not import its checks from the readings beside
it: filed under the organization it was computed for; its fields; a whole
resample count of at least 1,000, whole at the one-sided level; a p-value in [0, 1]; a finite
interval at the level, low at most high; and a p-value that agrees with the interval. Level keys in both gates, `h1_over_partitions`, `sensitivity_bounds` and
`detectable_effects` pass through one helper, so a cell or bound read back from JSON (string keys)
gives the same reading, and two keys naming one level are refused. The Gerrit gate now refuses a
bound that is not a positive finite number too.

`scripts/partition_pilot.py` takes `--replication` for a GitHub member, reading it at 97.5% alone
whatever the Gerrit Holm family's size, and refuses the flag for any other organization and its
absence for a member, and, once members are frozen, refuses an organization outside them. It
refuses `--hypotheses` beside it, and, before any run is loaded, a resample count the gate would
refuse; a bound the gate would refuse is refused before the cell is computed. Any test-window
read, on either platform, now needs `--sensitivity`, `--sizing` and the registered 10,000 resamples
at bootstrap seed 7, as it needed `--planted`, and a member's only after the freeze (registered
here as "Reading the test window"). Each run's window is read from every half's source with the
parser check 5 uses, so a run with one half on the test window is never taken for development.
`pilot_sizing` refuses a test-window reading or another organization's pilot as the source of K,
and on a test-window read a pilot that does not name its organization: the committed OpenStack and
Wikimedia pilots predate the field, so they are rerun before their test reads. The pilot refuses
another organization's simulation as the source of bounds. The report records the window, the
pilot K came from (`k_from`), the simulation and the K it ran at (`sensitivity`), and the
bootstrap seed; `require_test_read` in `cells.py` checks all of them, and that both sources are at
the read's K, on the report the pilot is about to write (before any verdict is printed) and again
in the gate, so the two hold one rule. The gate adds what is the family's own: a one-cell
simulation, 97.5% alone. Decided here: a member's bound comes from a simulation of one cell at 97.5%
(`--h1-cells 1`), since it is read alone, not as one of an intersection; registered-decisions.md
says so, and the gate checks the report's simulation is of one cell. Without `--replication` the
pilot takes only the four registered Gerrit organizations. The partition simulation reads its levels from the pilot, so the member's bound is at
the same level. The pilot's report no longer carries its own `bounds`, which the cell
now holds. A test runs the script on synthetic runs and reads its report through the gate, and
another writes a cell to JSON and reads it back for each of the three verdicts.

Still chosen when the test window is read, and so open until a committed read plan fixes them
(IMPL): the Holm family's size (`--hypotheses`), the spread target and cell count the bound is
read at, which development pilot calibrated the simulation, and the H2 reading's resamples and
seed. None can be used before in-principle acceptance, since the test window stays sealed until
then. Each run's halves must now all be built from its admissible partition, not only the first.

### A test-window read takes its levels, cells and spread target from the registration (2026-10-05)

What a test-window read still took from the command line (the Holm family's size, the cell count
its bound was simulated for, the spread target, and which development pilot calibrated the
simulation) now comes from the registration. `registered_read(org)` in
`sphragis/experiment/decomposition.py` gives a Gerrit organization the Holm levels of
`design(ADMITTED_ORGANIZATIONS)` and its H1 cell count, a GitHub member 97.5% alone and one cell,
and both the spread K was sized on (`sizing_bound_90`, as "Stated power" states the bounds).
`ADMITTED_ORGANIZATIONS` is None until one commit freezes the admitted set before any test window,
and a read is refused until its organization is frozen. `partition_pilot.py` derives these and
refuses a flag that differs. The report records the spread targets recomputed from the
`--sizing` pilot (`spread_targets` in `partitions.py`, shared with `partition_sensitivity.py`) and
those the simulation was calibrated to, and `require_test_read` and the gate refuse a pair that
differ beyond a relative 1e-9 (the chi-squared bounds pass through libm, whose last bits can differ
between the cluster and the reading machine). That ties the two by content without rerunning the
simulations. Once `ADMITTED_ORGANIZATIONS` is frozen, `decomposition_gate` refuses any other
admitted set.
`require_test_read` checks the report's levels, intervals, spread target and cell count against
`registered_read`. `replication_gate` now takes each member's simulation artifact and reads the
bound from it, where it took a bound from its caller and could only check that bound against the
one the cell recorded. With OpenStack and Wikimedia admitted and no H2 cell, the family is H1 alone
and a test read is at 95%; both levels stay in the simulations, so Qt and Chromium's admission
changes nothing that is already computed. Decided here, and written into the Pass rule: the
registration described only the two-hypothesis case ("both are read on a two-sided 97.5%
interval"), and a review read that as requiring 97.5% even with no H2 hypothesis. Holm with one
hypothesis gives it the whole family-wise level, one-sided 0.025, which is what `decomposition_gate`
has computed since it was written (`holm_levels(len(confirmatory))`); reading H1 at 97.5% then
would spend power on a hypothesis that does not exist. Stage 1's analysis section gets the same
sentence.

### The October 2026 related-work sweep: two RQ2 claims narrowed, nothing pre-empted (2026-10-05)

The 2026-10-04 pass and a sweep of September and October 2026 are now positioned in the papers
intake (papers #54), with a watch list of queries per topic for the weekly sweep. Nothing found
pre-empts the decomposition (own, sibling and foreign over repeated partitions) or the GitHub
replication family. Two RQ2 claims are narrowed (ROADMAP, Plan F). An anonymous ICLR 2027
submission identifies a released LoRA adapter's training document from its weights, so RQ2's
claim is source at the organization unit from the transmitted half of a split, not that adapter
weights reveal their source in general. A second shows a post-hoc privacy audit can measure the
shift between sources instead of leakage; RQ2 therefore attributes between language-matched
organizations and reports the same attack between two disjoint draws from one organization beside
each result. Owner-approved sharing of agent memory exists in deployment, so the owner-declared
boundary is worded as declared per example, by provenance, before training. The Stage 1 report
is RQ1 only and states none of these claims. Anonymous submissions are recorded by OpenReview id
and cited only once public.

### H1's verdict over the admitted organizations' test reads implemented (2026-10-05)

`h1_test_gate` in `sphragis/experiment/decomposition.py` reads H1 the way `replication_gate` reads
the GitHub family. It takes the organizations from `ADMITTED_ORGANIZATIONS`, never from its
caller, and refuses to run before they are frozen. It also refuses while H2 is confirmatory (Qt and
Chromium both admitted), because Holm cannot be read without H2 and H2's test read over partitions
is not built. It takes one `partition_pilot.py` test report and one simulation artifact per
admitted organization, exactly those. Each report is checked by `require_readable` at every
registered Holm level and by `require_test_read` against `registered_read`, and each bound is read
from the organization's own simulation (`_registered_bounds`, shared with `replication_gate`). H1
is the intersection-union over the cells at the registered levels through the existing
`holm_steps`, with `below_sesoi` and the pre-committed reading. With OpenStack and Wikimedia
admitted, H1 is read at 95% on two cells.

Beside the verdict, binding none, are four things. The first is the readings across organizations
(partial conjunction, random effects). The random-effects summary needs two organizations and
positive standard errors. With OpenStack alone admitted, or with a cell whose bootstrap standard
error is zero, it is reported as unavailable with its reason, and the verdict is still read. The
second is the design, the SESOI and the registered bounds, as `decomposition_gate` reports them. The third is
each cell's realised test size against its simulation's projected size. Both gates report it and
list the organizations whose window is smaller than projected in `below_projection`. Such a window
must be reported with the simulation's power at its realised size ("Fetch horizon"), which no
script computes yet (IMPL). The fourth is `meaningful` beside `within_sesoi`, with one
`read_intervals` building both for every gate and for `h1_over_partitions`. `require_test_read`
now refuses a K that is not a whole number. A report with K missing on both sides had passed it as
equal, and the gate then failed with a `KeyError`.

### OpenStack and Wikimedia development pilots rerun to name their organization (2026-10-05)

`partition-pilot-openstack.json` and `partition-pilot-wikimedia.json` were rerun by the current
`partition_pilot.py` on the same 22 runs each, in admissible order. A test read sizes K only on a
pilot that names its organization (`pilot_sizing`), and the earlier artifacts did not. The cell,
its intervals, its per-run values and the sizing are unchanged, so K stays 24 and 16, and each
pilot's per-run spread still matches the calibration its simulation records (`same_calibration`),
as a test read checks. The reruns add the fields the current pilot writes (`org`, `window`,
`p_one_sided`, `bootstrap_se`, `meaningful`) and record the absent bounds per level.

### Power at a test window's realised size implemented (2026-10-05)

"Fetch horizon" registers that a test window holding fewer changes than its simulation projected
is reported beside its verdict with the simulation's power at the realised size.
`scripts/power_at_size.py` computes it. It takes the test report and the simulation the report was
read under, and refuses a simulation whose organization, K, projected size, calibration or bounds
differ from the report's, a report at or above its projection, and a corpus whose rebuild does not
give the simulation's pilot changes and partitions. It reruns the simulation's trials, at its seed,
at the number of changes the cell was read on, at the lift that registered each level's bound and
at the calibrated run shift. Neither the lift nor
the shift depends on the test size, so no calibration or bisection is redone. It records the share
of trials supported at each level and its Monte Carlo standard error, sqrt(p(1 - p) / trials), as
Morris, White and Crowther (Stat. Med. 2019) ask of simulated performance. Power is at the
registered bound, never at an observed effect. Both gates take these artifacts as `powers`, require
one for every organization in `below_projection` and none for any other, check each Monte Carlo
SE against its power and trial count, and report each level's power in the cell's `size`. `partition_sensitivity.py` now records its seed, and the pool and
partition rebuild both scripts use is one function (`pools`).

### Planned before any run: the retrieval comparator on the registered runner (2026-10-05)

The registered comparator (registered decisions, "Comparators and audits"), rebuilt so its contrasts
are the adapters' contrasts with a pool where each adapter was. A first draft (#77, 2026-10-02) was
amended before any generation, after an independent review found three biases. Its pools were whole
halves of unequal size, with a foreign pool twice their size, and closer neighbours in a larger pool
pull sibling minus foreign toward zero. It deduplicated each organization once, where the runner
deduplicates each half. And it pooled the halves in one bootstrap. None of these survives here.

**Method** (`scripts/retrieval_comparator.py`, `scripts/retrieval_read.py`,
`sphragis/experiment/retrieval.py`). A run is one admissible partition, read from the corpus that
partition's adapter run read: its root is taken from the run's committed result
(`retrieval.adapter_run`) and checked against the corpus's own manifest, so nothing is rebuilt. Each
half is read by `window_split`, the function `rq1_pilot.py` now reads every corpus through. Each half's pool
is its adapter's training set: `equalize_training` at the run's seed to the admissible list's size,
less the rows `build_supervised` refuses at 2,048 tokens. Every development-window example is
prompted with its k nearest by BM25 over comments and old code (Unicode words, query terms counted
with their repeats), at k = 1 and 3. Each shot is a prior chat turn pair: the registered prompt as a
user turn and its revised code as the assistant's reply, the format every adapter trained on. The
target's turn is the base arm's prompt unchanged, so no arm is taught a reply format the exact
match would penalize (a first draft labelled each shot's answer "Revised code:", which the model
would copy and `extract_code` would not remove). The pools are its own half's, its sibling half's, and each half of the other
organization's first admissible partition, cut to the same size. The other organization's pools are
averaged per example, as its two adapters are. The base arm and the foreign arms do not depend on the
evaluated organization's partition, so one job computes them for every run, on every example the
first ten partitions score. The generator is the
registered one (Qwen2.5-Coder-7B-Instruct, pinned, greedy, fp32). A pool row repeated verbatim in a
target refuses the job, and every pool is held to test 4 at the registered threshold and rate. A
pool must hold exactly as many rows as its run records its adapter trained on, the run must have
cut its training sets equalized at the pools' seed, and each half must read back with the
examples, dedup and window counts the run recorded, so a corpus rebuilt at the same root is
refused. The adapter runs read beside the comparator must have decoded with its model and output
budget, at one LoRA rank.

**Fixed now.** The first 10 admissible partitions of OpenStack and of Wikimedia (`PARTITIONS`,
Ritzwoller and Romano's least burn-in, `partitions.K_MIN`), the first 10 their adapters ran on, so
the two readings share partitions. Contrasts are read with the registered estimator
(`partitioned_crossed_draws`, runs crossed with changes, halves weighted equally) at 95%, on the
examples every run scored, under the partition design's 1% ceiling on dropped examples. The arms go
through the adapters' own cluster builders (`project_clusters`, `organization_clusters`, now keyed by
`condition`). The contrasts are own minus sibling (H1's counterpart), sibling minus foreign (the
organization contrast's) and own minus none.

**Reading rule**, on own minus sibling at each k. A lower bound above the SESOI (0.01) reads "carries a
half-split contrast", and an upper bound below minus the SESOI reads "reversed". An interval inside
the SESOI band reads "carries none as large as the SESOI". Anything else is inconclusive. Sibling
minus foreign and own minus none are reported, not read. Beside the reading, own minus sibling is
read again without every target whose own or sibling shot is a near-duplicate of it (Jaccard 0.7,
test 4's measure). Projects split whole, so a target's near-duplicate from the training window sits
in its own half's pool, and test 4 tolerates up to 2% of them. Copying one into the prompt would
read as a half-split contrast. If the two readings differ, the contrast is attributed to
near-duplicate shots, not to conventions. The adapters' own minus sibling is read beside it by the same rule,
over the same ten partitions and the same examples, from their committed partition runs (the
22-run development pilot is a different K and is not the comparison). If retrieval carries the contrast and the adapters do not, the own half's
conventions are recoverable at inference time and the adapters at N do not learn them. If neither
does, the half boundary carries no convention either method finds. If retrieval carries none and the
adapters' contrast is meaningful, the adapters carry what retrieval does not. Exploratory: nothing
here binds a verdict.

**Cost**, before it is spent. There are 4 generations an example a partition and 5 an example for the
base and foreign arms. On the pilots' 501 and 711 examples (`examples` in each partition pilot) that
is 22,545 and 31,995 generations, 54,540 in all. At the measured 38-43 tokens a second (job 143201)
and the 256-token ceiling (`MAX_NEW_TOKENS`), decoding is bounded by 90 to 102 GH200-hours. Measured on
a smoke job (222691, OpenStack partition 2, 20 targets a half): 160 generations in 358 s with the
model load included, at most 2.2 s a generation, so the full run is at most about 34 GH200-hours.
The smoke job's pools held exactly the rows its adapters trained on (1,847 and 1,848), and no reply
began with a label or differed between raw and extracted exact match. Dry runs on a login node build every prompt and run test 4 on pools
cut by a character proxy; each GPU job reruns both on the tokenizer's pools before the model loads.
A foreign job's start-up rereads its ten partitions, about 6 minutes in the dry run. Rows are
written as they are generated, so a kill loses one generation.

**Limits of the checks, stated.** The adapter runs record how many rows each adapter trained on,
not which, so a pool's identity with its adapter's training set rests on the count, the corpus
counts and the cut being one deterministic function of them. Adapter runs are found by the TIGRIS
naming (`-s<k>-n<N>`, no cluster tag); a run made elsewhere is a different study by the repo's
naming rule and is not read.

### Planned before any run: the rules-file comparator (2026-10-06)

The registered rules-file comparator (registered decisions, "Comparators and audits"), on the
retrieval comparator's runner, a rules file in each pool's place. Design of record:
`docs/superpowers/specs/2026-10-05-rules-file-comparator-design.md`. Exploratory, binding nothing.

**Distillation** (`sphragis/experiment/rules.py`, `scripts/rules_distil.py`). The base model
(Qwen2.5-Coder-7B-Instruct, pinned, greedy, fp32), not a stronger one, so no second model's prior
about these organizations enters the file. A map pass packs a source into chunks of at most 16,384
tokens and lists, one imperative rule a line, the conventions each states, in at most 1,024 tokens;
an answer that reaches its budget is flagged and its last, possibly cut, line dropped. A reduce pass
merges the lists into one file of at most 2,048 tokens, one training example's length, the context one
retrieved shot takes at k = 1. Two sources, one pipeline. Reviewed changes: each half's pool, the
rows its adapter trained on (checked by row ids against the comparator's pools), each change's
comments, code and revision; the merge keeps a rule only if it recurs in two or more lists, the
promotion rule of industrial rule mining (Qodo's Rule Miner, July 2026: specific, applied by the
author, recurring). Written guides (`scripts/rules_guides.py`, `datasets/rules/`): OpenStack's
`HACKING.rst` at e75bfb3, and MediaWiki's general and documentation pages with the page for every
language that has a file in Wikimedia's training window, most-used language first, as plain text
pinned to their revisions;
MediaWiki's Puppet page soft-redirects to wikitech's Puppet guidelines, read there. A guide states
each rule once, so its merge keeps every rule and only the budget cuts. 1,795 words for OpenStack,
20,699 for Wikimedia's twelve pages.

**Arms.** The file goes in the system turn, after the model's default system prompt, the place
coding agents load a rules file; the user turn is the base arm's prompt unchanged. Distilled own,
sibling and foreign (the other organization's first partition's halves, averaged), over the same
first ten partitions as the retrieval comparator; written own and written foreign, once per
organization; the base arm is the retrieval comparator's.

**Readings**, by the retrieval comparator's rule and estimator. Distilled own minus sibling is
read; sibling minus foreign, own minus none, written own minus written foreign, written own minus
none, and distilled own minus written own (the two sources of a file) are reported. If no file
carries a contrast the adapters carry, that is the answer to why train weights rather than declare
rules.

**Cost**, before it is spent. Distillation: one job per partition (both halves, some ten to
fourteen map calls and one reduce a half) and one per guide. Evaluation: 2 generations an example
a partition, 4 an example once: 12,024 for OpenStack and 17,064 for Wikimedia, about 18 GH200-hours
at the retrieval smoke job's at most 2.2 s a generation.

**Amended before any arm was scored (2026-10-06).** Two distillation smoke jobs at 6a3b230 ran on
the real model: OpenStack's guide (job 223029, 58 s) and OpenStack partition 2's two halves (job
223030, 16 min, thirteen chunks a half). Only the files were read, no arm was generated or scored.
They showed two faults. The guide file stopped at exactly 512 tokens mid-word, a map answer cut by
its budget with nothing recording it; the map budget is now 1,024, and a capped answer is flagged and
its cut line dropped. The mined files were mostly practice any project follows ("use meaningful
variable names", "follow PEP 8"), so the two review prompts now ask the model to leave out general
good practice and keep conventions particular to the organization, naming what they concern; their
topic list drops tests and error handling, and the merge no longer drops rules that name a
function, so the prompts do not contradict that request. A review distillation needs three or more
chunks, so "in two or more lists" reads as recurrence. The guide prompts are unchanged: a written guide is the organization's own declaration, and its rules
are kept as stated. The smoke files are not used; every file is distilled again under the amended
pipeline.

**Amended again before any arm was scored (2026-10-06), after a second smoke read.** At 36ba0d4 the
mined file for OpenStack partition 2's first half (job 223034) listed tools no OpenStack review
names ("use black", "use mypy", "use bandit"): asked for the particular, the model invented it. Ten
of thirteen map answers ran to their budget, and the merge kept 179 rules where it was asked for
recurrence. The guide file (job 223033) was sound: 37 rules from `HACKING.rst`, nothing capped. So
mined rules are now grounded and their recurrence counted in code rather than asked of the model.
Each change in a chunk is numbered; the map lists at most 15 rules, each ending with the numbers
of the changes that show it; a rule is kept only if it cites two or more of its chunk's changes;
three or more lists must keep a rule; the merge keeps at most 40. The pipeline fingerprint is now
the source of `rules.py`, so any change to its prompts, budgets or parsing makes every file
distilled before it refused. The base model stays the distiller if the grounded files hold up;
otherwise a larger model of the same family distils, recorded as a change to the design.

**The distiller changed, before any arm was scored (2026-10-06).** Under the grounded prompts at
73c6422, the base model still could not distil rules from reviews (jobs 223245 and 223246, OpenStack
partition 2 and Wikimedia partition 1). Asked for at most 15 rules a chunk, it listed up to 83;
several chunks kept every rule they listed (55 of 55, 38 of 38), so its change numbers did not show
the rule; and its merge added tools no list named ("use the `helm` package manager", "use the
`prometheus` monitoring tool"). The rules files are therefore distilled by Qwen3.6-27B (2026-04,
Apache-2.0, revision 6a9e13b), the newest dense model of the evaluated model's family that fits one
GH200, in bf16, greedy, thinking off; the evaluated model still generates and scores every arm.
Greedy decoding departs from the card's sampling advice, for a file that reproduces from its
inputs; bf16's run-to-run drift is recorded rather than removed, since a file once written is the
arm's fixed input. The base model's guide file (37 rules from `HACKING.rst`) was sound, but every
file, guide and review alike, comes from the one distiller, so the written and distilled arms
differ by source, not by model.

**Recurrence counted in code, after the distiller's first read (2026-10-06).** At 849c25d,
Qwen3.6-27B mined grounded, organization-specific rules (jobs 223605 and 223606: "use `joinedload`
instead of the deprecated `joinedload_all`", "use `wfMessage()` for user-facing error messages",
"use `statslib` instead of `statsd`") and wrote OpenStack's guide file in 44 rules (job 223607).
But its merge applied "in two or more lists" to one half and not the other: Wikimedia partition
1's halves kept 52 rules and 1. So the merge now keeps every rule and cites the lists each comes
from, and code keeps a rule citing two or more lists, most-cited first, at most 40, cut to the
file budget. A map's first 15 rules are kept, the limit its prompt states, since some chunks
listed more than 40. Files distilled before this are not used.

**Recurrence across lists ranks, it does not filter (2026-10-06).** Counted in code at ba42aed,
"in two or more lists" left one to five rules a half (jobs 224850 and 224851: 3 and 5 for
OpenStack partition 2, 1 and 1 for Wikimedia partition 1): a convention particular to one of an
organization's hundreds of projects seldom recurs across chunks, and the map already holds a rule
to two or more of its chunk's changes. So a merged rule is kept when it cites a list, which keeps
the merge from adding rules, and the most-cited come first, at most 40 within the file budget.
Files distilled before this are not used.

**The pipeline the files are distilled under, as smoke-read (2026-10-06).** At 19320d6 (jobs 225114
and 225115, 42 and 59 minutes on a GH200 for a partition's two halves), generated from the files:

| partition | half | rules | distiller tokens | capped maps |
|---|---|---|---|---|
| openstack p2 | openstack-a | 21 | 473 | 3 of 15 |
| openstack p2 | openstack-b | 24 | 484 | 9 of 14 |
| wikimedia p1 | wikimedia-a | 34 | 687 | 6 of 16 |
| wikimedia p1 | wikimedia-b | 23 | 473 | 7 of 16 |

Every file holds grounded, organization-specific rules within the budget ("use `joinedload` instead
of the deprecated `joinedload_all`", "use `ConnectionProvider` instead of `DBLoadBalancerFactory`").
No arm has been scored.

**The pipeline as reviewed, before the full distillation (2026-10-06).** Four changes after the
smoke read, each from review. The file budget is counted in the evaluated model's tokens, the
model that reads the file, not the distiller's; each smoke file is shorter in them, and none came
near the budget. A map list left empty by the evidence filter no longer goes to the merge (up to
half of Wikimedia's lists were empty and still numbered, so a merged rule could cite one). A merged
rule's citation counts only where one rule of that list holds more than half of its content words
(`rules.grounded`: lower-cased word tokens, contractions split off, identifiers whole, numbers
kept; function, imperative, connective and auxiliary words aside, and the names every Python
file holds, `self` and `None`), and only where the merged rule has two content words or more,
since one shared word is not support. Every case the reviews raised is pinned as a test
with its decision. Three
rounds of hand-built identifier rules (backticks, snake_case, PascalCase) each let a new kind of
token ground unrelated rules; containment is the measure of support that replaced them. On the
smoke merges, replayed: every cited merged rule passes in a list it cites, one in a hundred passes
against the other organization's lists, no invented rule tried ("use black for formatting",
"follow OpenStack hacking rules", "use `in` to test keys") passes, and every file keeps the
same rules, ranked by its grounded citations where the smoke run's code ranked by every citation
(re-derived under the code as merged). Support is lexical, so a merged rule that inverts its source or changes a value in
it would pass; read rule by rule beside its best source, most smoke merges copy a source rule
verbatim, the rest restate one or join two, and none inverts or alters one. A polarity test was
tried and refused faithful rules ("instead of" against "rather than"), so the limit is stated
rather than patched. A rule the merge writes twice (case, spacing and a closing period aside) is kept
once, as its first grounded copy reads, citing every list either copy is grounded in (the threshold held for the copies together), and the file records which
chunk each merged list came from. A written guide's file is held to the same caps as a distilled one (`capped_file`: at most
40 rules, within the budget), so the distilled-against-written contrast does not also compare file
size. The distiller signature now carries the chat-template options, each file records the
model its budget was counted in (the comparator refuses another), and the think-block strip lives
in `rules.py` under the pipeline fingerprint. The arm-side prompts moved to `rules_arms.py`, under
a fingerprint of every arm `rules_arms` builds (keys and prompts, both conditions) for fixed
targets and files, which every rules job records and the
reader holds equal (refusing a job that lacks it), so a change there neither voids the distilled
files nor mixes arms prompted two ways. The rules foreign job also records each target's base
prompt as it would mark it, and the reader refuses a base arm (taken from the retrieval foreign
job) whose rows were prompted otherwise. The full distillation runs this pipeline.

**Smoke6 and the last review, before the full distillation (2026-10-06).** At 21b7ea4, job 226889
(53 minutes) distilled Wikimedia partition 1 through the new paths; generated from its file:

| half | merged rules | kept | evaluated-model tokens | lists merged |
|---|---|---|---|---|
| wikimedia-a | 53 | 40 | 734 | 9 of 16 |
| wikimedia-b | 23 | 23 | 446 | 9 of 16 |

The file records its distiller and the model its budget was counted in, every cited merged rule
is grounded in a list it cites, and one half's merge wrote more rules than the 40-rule cap,
which kept the most-cited. The final review then widened the pipeline fingerprint to the code
outside `rules.py` that distillation runs through (the review and chat rendering, the budget's
value, the guide's paragraph split, now in `rules.py`), dropped the floor of three lists holding
a rule (its reason was recurrence across lists, which now only ranks; a half whose lists hold no
rule is refused), and made the comparator check each file's recorded source, organization,
partition and size, not only its name.

**The written guide's file, as smoke-read and changed (2026-10-06).** Job 226890 distilled
Wikimedia's twelve-page guide at 21b7ea4: its paragraphs packed into two chunks, both map answers
reached their budget, the merge kept every rule in source order, and the 40-rule cap kept the
first 40, every one from the first chunk (the general, documentation and PHP pages). The
JavaScript, Vue, Python, Puppet, CSS, Java, Lua, database and SVG pages reached the file not at
all, by position alone. A guide is now mapped a page at a time, so no page sits in another's
capped tail, and has no merge: its file takes the pages' rules a page at a time in turn, copies
kept once (`rules.guide_file`), so the cap falls on every page alike. OpenStack's guide is one
page. Review-mined files keep their merge, which their recurrence needs. The final review's
other findings are fixed beside it: a refusal is a plain `ValueError` raised in the study's own
files (not a cluster venv's, nor a frozen module's); the distiller loads, outside any refusal,
only when a file is still to be made; each cached part keeps the provenance of the run that made
it; the separator between packed reviews is counted once.

**Every page of a written guide reaches its file (2026-10-06).** Jobs 227100 and 227101
(RUN_TAG=smoke7, at c8f0de2) distilled Wikimedia's guide in 12 chunks, one a page, 2 map answers
capped, and OpenStack's in 1, none capped; each file holds 40 rules (514 and 619 tokens of the
evaluated model). Replayed under 8bd68b1, `rules.guide_file` on the job's map lists, grouped by
`part_pages`, keeps the same rules for both organizations and the per-page counts the job
recorded; Wikimedia's file now reads in page order rather than in turn. Generated from
`rules-guide-wikimedia-smoke7.json`:

| page | rules listed | rules kept |
|---|---|---|
| Manual:Coding conventions | 46 | 4 |
| Manual:Coding conventions/Documentation | 8 | 4 |
| Manual:Coding conventions/PHP | 69 | 4 |
| Manual:Coding conventions/JavaScript | 73 | 4 |
| Manual:Coding conventions/Vue | 27 | 3 |
| Manual:Coding conventions/Python | 7 | 3 |
| Puppet/Coding and style guidelines | 55 | 3 |
| Manual:Coding conventions/CSS | 37 | 3 |
| Manual:Coding conventions/Java | 23 | 3 |
| Manual:Coding conventions/Lua | 10 | 3 |
| Manual:Coding conventions/Database | 3 | 3 |
| Manual:Coding conventions/SVG | 43 | 3 |

The 40-rule cap now falls on every page alike: each holds 3 or 4 of the file's rules, where job
226890's file held none from the JavaScript page on.

### The retrieval comparator read: every own-minus-sibling reading inconclusive (2026-10-06)

The 22 TIGRIS jobs planned on 2026-10-05 (223007 to 223028, pinned at d077d54, every one completed;
logs in `datasets/logs/`), read by `retrieval_read.py` as merged
(`retrieval-reading-openstack.json`, `retrieval-reading-wikimedia.json`), on the development
window over the first ten admissible partitions, 501 and 711 examples, none dropped. The adapters'
row is their own minus sibling over the same partitions and examples (rank 32). Generated from the
artifacts:

| organization | arm | own minus sibling (95%) | reading | without near-duplicate shots | sibling minus foreign | own minus none |
|---|---|---|---|---|---|---|
| openstack | retrieval k = 1 | +0.0220 [+0.0023, +0.0412] | inconclusive | +0.0201 [+0.0010, +0.0389] (4 excluded) | +0.0110 [-0.0090, +0.0318] | +0.1197 [+0.0938, +0.1500] |
| openstack | retrieval k = 3 | +0.0264 [+0.0059, +0.0468] | inconclusive | +0.0248 [+0.0051, +0.0446] (5 excluded) | -0.0005 [-0.0190, +0.0176] | +0.1727 [+0.1432, +0.2071] |
| openstack | adapters, same partitions | +0.0082 [-0.0086, +0.0244] | inconclusive | | | |
| wikimedia | retrieval k = 1 | +0.0054 [-0.0121, +0.0240] | inconclusive | +0.0054 [-0.0121, +0.0240] (0 excluded) | +0.0640 [+0.0434, +0.0853] | +0.1696 [+0.1414, +0.1995] |
| wikimedia | retrieval k = 3 | +0.0092 [-0.0066, +0.0257] | inconclusive | +0.0092 [-0.0066, +0.0258] (1 excluded) | +0.0351 [+0.0164, +0.0546] | +0.2122 [+0.1823, +0.2438] |
| wikimedia | adapters, same partitions | +0.0022 [-0.0130, +0.0182] | inconclusive | | | |

**By the rule fixed before the run, every own-minus-sibling reading is inconclusive**: no lower
bound clears the SESOI (0.01), and no interval sits inside the SESOI band. OpenStack's retrieval
intervals exclude zero at both k, below the SESOI, and the adapters' over the same partitions do
not; the near-duplicate exclusion moves them by at most 0.002, so copied near-duplicates do not
explain them. Wikimedia's retrieval and adapter readings both sit near zero. Reported, not read:
retrieval adds 0.12 to 0.21 exact match over the base model, and for Wikimedia a pool from the
organization's other half beats the other organization's by 0.035 to 0.064, intervals clear of
zero, where OpenStack's is near zero. Exploratory: none of this binds a verdict, and the test
window stays sealed. The question the comparator was registered to answer, whether retrieval at
inference recovers a half-split convention the adapters do not, has no answer here, since neither
method shows a half-split contrast as large as the SESOI on either organization's development
window.

### H1's AI-trailer and backport sensitivities implemented, read on the development pilots (2026-10-06)

Two of the readings registered beside the pass rule (registered decisions, 2026-10-02) recompute an
H1 cell without a set of examples. `scripts/sensitivity_ids.py` lists them per organization and
window from the corpus the partitions were built from (`corpus-v3`, deduplicated and split as the
study loads it): examples whose (project, Change-Id) `ai_trailers.py` flagged, and examples whose
(project, Change-Id) sits only on backport branches (`sphragis.corpus.backports`, now the one rule
`backport_share.py` reads too). `partition_pilot.py --without NAME=FILE` reads the cell again
without them, on the same runs, levels, seed and draws, beside the cell and binding nothing, and
both gates carry the readings. On
the development pilots (`partition-pilot-<org>-sensitivities.json`, 22 runs each; the registered
cell reproduces the committed pilots exactly), generated from the artifacts:

| organization | reading | examples | H1 at 95% |
|---|---|---|---|
| openstack | registered | 501 | +0.0051 [-0.0073, +0.0175] |
| openstack | without ai assisted (40 of 45 listed removed) | 461 | +0.0056 [-0.0075, +0.0191] |
| openstack | without backport only (0 of 0 listed removed) | 501 | +0.0051 [-0.0073, +0.0175] |
| wikimedia | registered | 711 | +0.0008 [-0.0111, +0.0137] |
| wikimedia | without ai assisted (0 of 0 listed removed) | 711 | +0.0008 [-0.0111, +0.0137] |
| wikimedia | without backport only (0 of 2 listed removed) | 711 | +0.0008 [-0.0111, +0.0137] |

The listed sets match the earlier counts (45 AI-flagged OpenStack development examples, 0 and 2
backport-only); 5 of OpenStack's 45 and both of Wikimedia's backports are not among the examples
the partitions score, which per-half deduplication and the projects the split excludes account
for. Removing OpenStack's AI-flagged examples moves its cell by less than a thousandth. The third
registered sensitivity, reviewer exposure, is defined on the organization contrast (sibling minus
foreign), which the partition design's H1 does not read; it is implemented with the H2 read, if
Qt and Chromium are admitted.

After two review rounds: both gates refuse a test read that lacks either registered sensitivity; a
listing records every example it was made from, and the pilot refuses one that does not cover the
cell's examples; `removed` counts examples that left the cell. The searches are bounded by merge
date and the windows by creation date, so `sensitivity_ids.py` also counts examples the searches
never reached (changes merged on or after the search bound, or never): none, on either
organization's development window. What runs today is the development window: the corpus loader
refuses the sealed test window, as the runner does. `ai_trailers.py --through-test` searches
through the test window to the day of the fetch and tallies it, but only once every seal records
acceptance, so the test window's listing follows the unsealing.

### The rules-file comparator read: no rules file carries a half-split contrast (2026-10-07)

The 44 TIGRIS jobs pinned at 05465f1, every one completed (logs in `datasets/logs/`): 22
distillations, 229778 and 229779 the written guides and 229780 to 229799 the first ten admissible
partitions of each organization (19.2 GH200-hours, 40 to 85 minutes a partition), and 22
`ARMS=rules` evaluations, 229800 to 229821, each queued behind the files it reads (12.0
GH200-hours). Read by `retrieval_read.py --arms rules` (`rules-reading-openstack.json`,
`rules-reading-wikimedia.json`) with the retrieval foreign jobs as the base arm. The adapters'
row reproduces the retrieval read's exactly, so both reads cover the same partitions and
examples. Generated from the artifacts:

| contrast, 95% | openstack | wikimedia |
|---|---|---|
| distilled own minus sibling (read) | +0.0019 [-0.0033, +0.0072] | -0.0006 [-0.0040, +0.0023] |
| distilled sibling minus foreign | -0.0021 [-0.0109, +0.0068] | -0.0005 [-0.0059, +0.0047] |
| distilled own minus none | -0.0105 [-0.0215, +0.0006] | -0.0013 [-0.0074, +0.0043] |
| written own minus written foreign | -0.0039 [-0.0147, +0.0065] | +0.0056 [+0.0012, +0.0116] |
| written own minus none | -0.0112 [-0.0230, +0.0013] | +0.0011 [-0.0051, +0.0073] |
| distilled own minus written own | +0.0008 [-0.0075, +0.0082] | -0.0024 [-0.0070, +0.0012] |
| adapters own minus sibling | +0.0082 [-0.0086, +0.0244] | +0.0022 [-0.0130, +0.0182] |

> **Superseded on 2026-10-08 for the reported contrasts.** At the registered decoder (penalty 1.0)
> the read contrast is unchanged, but the reported ones are not: see "The rules files against no
> file and against each other, at penalty 1.0" below.

**By the rule fixed before the run, distilled own minus sibling carries no contrast as large as
the SESOI on either organization**: both intervals sit inside the SESOI band (0.01), and they are
narrower than the retrieval arm's or the adapters'. Reported, not read: neither a distilled file
nor the written guide lifts exact match over the base model (OpenStack's estimates are near minus
the SESOI, intervals touching zero); a file from the organization's other half does no better than
the other organization's; and the distilled and written files score alike. The one interval clear
of zero is Wikimedia's written own minus written foreign, +0.0056, below the SESOI. The adapters'
own minus sibling stays inconclusive, so the plan's question (does any file carry a contrast the
adapters carry) has no adapter contrast to compare against on the development window; what the
read does show is that a rules file in the system turn moves the 7B model's revisions by less than
the SESOI. Exploratory: nothing here binds a verdict, and the test window stays sealed.

Nineteen logs carry one tokenizer notice, a 45,388-token sequence against the model's 32,768:
every Wikimedia partition's distillation and evaluation but partition 5's, and OpenStack's foreign
evaluation, which builds Wikimedia's pools. `build_supervised` tokenizes each example whole before refusing any over 2,048
tokens, so that example is left out of the pools as it is out of the adapters' training sets, and
no model reads it. Some retrieval jobs' logs carry the same notice.

### The contamination battery read against blind baselines: the windows separate without the model (2026-10-07)

`# research(2026-10)`. `scripts/contamination_blind.py`, `datasets/results/contamination-openstack-6mo-blind.json`.
The battery compares a pre-cutoff window with a post-cutoff one, and the windows differ in time as
well as in exposure. Duan et al. (COLM 2024, arXiv:2402.07841) attribute membership attacks' apparent
success on such splits to "a distribution shift, such as when members and non-members are drawn from
the seemingly identical domain but with different temporal ranges", and Das, Zhang and Tramèr
(IEEE SPW 2025, arXiv:2406.16201, read from the paper) show "blind attacks -- that distinguish the
member and non-member distributions without looking at any trained model -- outperform
state-of-the-art MI attacks", with a bag of words and date detection. The Stage 1 novelty review
(papers#64) flagged that the battery reads a near-zero gap as inconclusive but has no rule for a gap
away from zero.

Their two blind attacks, on the battery's own scored examples (the six-month OpenStack windows,
hunks with context; 1,971 post and 2,502 pre over 1,674 changes in 264 projects), beside the
battery's membership scores. Separation is the AUC that a post-cutoff example looks more
post-cutoff than a pre-cutoff one; a membership score's post-likeness is its negation. The bag of
words is trained out of fold, five folds grouped by change, and its scores are averaged over 20 fold
seeds: one fold draw is one draw, and the single-seed AUCs run 0.657 to 0.691 (median 0.672).
Intervals resample whole changes, one resample for every arm. 72 projects appear only in the post
window and 97 only in the pre, so a project's own vocabulary can carry the classifier; the
sensitivity rows group folds and resampling by project instead (single seeds 0.523 to 0.609, median
0.591). Generated from the artifact:

| separation, AUC | estimate | 95%, resampling changes (by project: projects) |
|---|---|---|
| bag of words, folds by change, mean over 20 fold seeds | 0.683 | [0.644, 0.719] |
| latest year in the text | 0.504 | [0.496, 0.512] |
| Min-K%++ (registered) | 0.541 | [0.515, 0.566] |
| Min-K% | 0.530 | [0.496, 0.563] |
| Gap-K% | 0.533 | [0.506, 0.558] |
| bag of words minus Min-K%++ | 0.142 | [0.100, 0.183] |
| by project: bag of words | 0.597 | [0.548, 0.645] |
| by project: bag of words minus Min-K%++ | 0.056 | [0.011, 0.106] |

**A classifier that never sees the model separates the windows better than every membership score
does, under either grouping.** The registered Min-K%++ separates them a little (its interval clears
0.5), but a bag of words over the same text separates them more, so the battery's membership gap
cannot be read as exposure: the windows differ in content by more than the scores move. Grouping by
project narrows the margin to a third and leaves it above zero. Dates carry nothing here; only
165 of the scored texts hold a year. This keeps the reading the report already commits to (a flat gap is
inconclusive) and closes the case it left open. What it does not show is that Min-K%++ reads the
drift itself; a within-project separation would test that, and is not needed for the rule.

**For Stage 1.** Register the blind baseline beside the battery, its unit fixed now: folds grouped
by change, scores averaged over 20 fold seeds, intervals resampling changes, and the by-project
reading reported beside it. A membership statistic is read as evidence of exposure only when its
separation exceeds the bag of words', the interval of the difference above zero; otherwise the
battery reports that exposure cannot be told from the windows' drift. On this pilot that reading is
the latter.


### The hosts' terms re-read: AOSP's git host is permitted, GitHub waits for GitHub's word, and the IRB determination is due now (2026-10-08)

> **Superseded on 2026-10-14.** AOSP's git host, like every googlesource host, now waits for its
> maintainers' written permission (entry of that date, "Google's git hosts need ...").

`# research(2026-10)`. AJ asked for the open terms questions to be settled from current sources.
Everything quoted here was read on 2026-10-08, and an independent review checked each quotation
against its source.

**AOSP.** The 2026-09-29 decision returned AOSP through the NoteDb route "once its host's terms
allow bulk fetching". They do.

- Google's Terms of Service (effective 2026-07-30) prohibit "using automated means to access content
  from any of our services in violation of the machine-readable instructions on our web pages".
- android.googlesource.com's robots.txt disallows `/?format=TEXT`, `/?format=JSON`,
  `/new-password`, the `+archive`, `+blame` and `+log` views, and tarballs. A git fetch requests
  none of them.
- AOSP's download documentation provisions automated access: "each IP address that's used to
  access source is associated with a quota", and authenticated access gets a quota per user.

The review UI, android-review.googlesource.com, serves `Disallow: /`, and REST collection from it
stopped on 2026-09-23. robots.txt rules apply to the host that serves them (RFC 9309), and the git
host serving the same records publishes its own, path by path, which leave fetching open. One could
read the review UI's rule as the operator's wish about the records themselves; the study reads the
rules of the host it contacts, as `GIT_PERMITTED` already recorded. The same reading covers
chromium.googlesource.com, which stays refused as recorded on 2026-09-22: a choice to wait for
permission before collecting at Chromium's scale, not a reading of the terms.

One check comes before AOSP is admitted as a client. In 2025 Google moved Android's active
development to internal branches, and from 2026 it publishes source to AOSP twice a year (Android
Authority; The Register, 2026-01-08). The training window (2024-11 to 2025-09) spans that change,
and the development and test windows follow it, so the public review stream may move from Google's
reviewers to external patches inside the study's windows. AOSP's data audit reports merged changes
and inline-commented changes per month, and the share by reviewers seen before the change, before
it enters a cell.

**GitHub.** The route's code comment and the 2026-10-01 entry said GitHub's Acceptable Use Policies
allow research use of "public information". Section 7 is narrower: "Researchers may use public,
non-personal information from the Service for research purposes, only if any publications resulting
from that research are open access". Its conditions apply whether information is "scraped,
collected through our API, or obtained otherwise", and its use "must comply with the GitHub Privacy
Statement". That statement defines personal data as "information that is directly linked or can be
linked to you" and counts among it what users provide, "such as code". A review comment can be
linked to its author by searching for it, and the CJEU held in EDPS v SRB (C-413/23 P, 2025-09-04,
under Regulation 2018/1725, whose definition the GDPR shares) that comments expressing their
authors' views relate to those authors. Pseudonymisation does not change that for the study, which
holds the salt.

So the research clause does not plainly cover review threads, and section 8 adds duties for
personal information rather than a permission: use it only "for the purpose for which that User has
authorized it", secure it, and answer removal requests. Read that literally, the clause covers
almost no GitHub research, since even code counts as personal data; mining GitHub review threads is
nonetheless common practice. The study does not settle the question by its own reading:

- GitHub's written confirmation is requested; AJ sends the request.
- Collection continues, since API access within its limits is permitted and a refusal can be met
  by deleting what was collected.
- Until GitHub answers, the GitHub organizations stay out of every published figure, as Qt and
  Chromium do until theirs.

Whatever the answer, the handling is the same. Gold and Krinke (MSR 2020, read from the authors'
copy; extended in EMSE 27, 2022) call anonymising repository data "almost impossible" but hold that
"anonymisation and pseudonymisation should still be used to lower the risk", and recommend an ethics
section in every paper.

- Accounts, addresses and @-mentions of a thread's participants are pseudonymised at ingestion.
- No review text is published. Committed results carry change identifiers and code, both the
  corpus's reference hunks and model outputs; the dataset's own record waits on the licence per
  host, the withdrawn-changes decision and a takedown contact (ROADMAP, Zenodo item).
- An author's reviews are removed on request from the corpus and every later release
  (`docs/protocol.md` gives the address; the tool is a ROADMAP item).
- Every paper states these in its ethics section.

**GDPR.** The study is run from RIT's Rochester campus, and no EU campus takes part, so its
processing is not carried out in the context of an EU establishment (Article 3(1)). That leaves
Article 3(2)(b), monitoring the behaviour of people in the Union. Recital 24 tests that by whether
people are "tracked on the internet", including profiling to analyse or predict "personal
preferences, behaviours and attitudes". The study measures conventions by organization and project
and reports nothing about any individual; the planned reviewer analysis uses pseudonyms only to
group examples. On that reading the study falls outside 3(2)(b). It does not rely on that reading,
and keeps the safeguards Article 89(1) asks of research anyway: minimisation, pseudonymisation at
ingestion, and no release of review text.

**Human subjects.** RIT Policy C05.0 says "The IRB shall determine what research is exempt" and
"Before a research project involving human subjects is conducted, the protocol must be reviewed and
approved by the IRB."

> **Corrected later on 2026-10-08.** The first version of this paragraph said a determination was
> due now. It overreached: C05.0's review applies to human-subjects research, and this study is
> not that under the federal definition RIT's HSRO applies. A human subject is someone about whom a
> researcher obtains information "through intervention or interaction with the individual" or
> obtains "identifiable private information" (45 CFR 46.102(e)(1)). Private information is behaviour
> where one "can reasonably expect that no observation or recording is taking place" or information
> one "can reasonably expect will not be made public" (46.102(e)(4)). The study contacts no one, and
> it reads review comments that their authors posted publicly on open-source hosts. A written
> "not human subjects research" determination from hsro@rit.edu is optional, a record to cite in
> the ethics section, not a precondition.

### The checkpoint's repetition penalty, measured: plain greedy is registered (2026-10-08)

`# research(2026-10)`. `scripts/decoder_read.py`, `datasets/results/decoder-penalty.json`. The three
rescored partition runs ran at 3264e08, the pre-rebase copy of 09e1511, through the first
`--reuse-adapters`, which records no test 3. Qwen2.5-Coder-7B-Instruct's
pinned `generation_config.json` sets `repetition_penalty: 1.1`, and transformers 5.17.0 adds its
processor whether or not it samples, over the prompt's tokens as well as the output's. Every
result before this entry therefore decoded greedy at 1.1, while the registration says greedy. A
code refinement is mostly a copy of the code under review, and a penalty on prompt tokens penalises
the copy. Measured on stored adapters, rescored with only the decoder changed
(`decoder_check.sbatch`, `decoding_check.sbatch`, fp32):

- **The control reproduces.** OpenStack partition 2 rescored at 1.1 in a new job keeps every
  prediction of the stored run in every arm, and the calibration adapter rerun greedy at 1.1 keeps
  all 449 and 488. Rescoring isolates the decoder.
- **Without the penalty, exact match rises, most for the base model.** On partition 2 the base
  model goes from 0.031 to 0.078 on half a and 0.053 to 0.061 on half b; on partition 3 from 0.036
  to 0.059 and 0.045 to 0.075. Adapter arms move by -0.006 to +0.036. The base arms change 59 to
  63% of their predictions, the adapter arms 37 to 47%.
- **Per-run contrasts move, partition 3's by more than the SESOI.** Partition 2's own-minus-sibling
  on half a goes from 0.000 to -0.008 and half b stays at +0.041, its interval now above zero;
  partition 3's half a goes from +0.024 to +0.041 (interval above zero) and half b from +0.018 to
  0.000. Both runs' pilot verdicts move from fail to mixed.
- **The planted calibration reverses.** With the annotation on 25.1% of training refinements, the
  adapter emitted it on 0.628 and 0.650 of greedy outputs at 1.1. Sampled at temperature 1 without
  the penalty, the adapter's unaltered distribution, it emits 0.243 and 0.219, near the trained
  rate; at 1.1, 0.501 and 0.467. Greedy without the penalty emits 0.029 and 0.020. The penalty
  made the overshoot, and plain greedy decoding, being mode-seeking, drops a minority convention.

**Decided by standard: plain greedy, penalty 1.0, passed explicitly** (`model.REPETITION_PENALTY`).
It is what the registration describes and the neutral value, the 1.1 came with a checkpoint
tuned for chat sampling rather than chosen, and it distorts exactly what the study measures, how
much of a convention an adapter reproduces. Stage 1 is not submitted, so the registered decoder
can still change; the cost is inference only, since adapters are reused. A result without a
recorded penalty reads as 1.1 (`runs.UNRECORDED_REPETITION_PENALTY`), and runs decoded differently
are refused together by `runs.merge` and `partition_pilot.py`.

**Rescored at 1.0 before anything is read again:** every development partition run and its
planted variants on both organizations, which re-derives K, the sensitivities and the pilot
figures; the calibration ladder's emission readings; the retrieval and rules comparators, whose
cache key now carries the penalty; and the contamination battery's guided completion. The
determinism measurement behind the fp32 registration is repeated at 1.0. Plain greedy's
suppression of a minority convention bears on what the calibration ladder can show, and is read
when it is rerun.

### Every stored partition run rescored at penalty 1.0: H1 stays inconclusive and K falls (2026-10-08)

`# research(2026-10)`. The reruns the decoder entry above called for. Every development partition
run and its planted variants on both organizations (76 runs, `rq1-partition-*-rp1.0.json`) and both
placebo runs the H1 simulation reads (`rq1-placebo-*-rp1.0.json`) were rescored with their adapters
reused (`decoder_check.sbatch`, pinned at ddb3d1b and 121d0c6). Partition 2's and partition 3's
rescorings, run a second time in new jobs, kept every prediction, so rescoring at 1.0 reproduces
across jobs in fp32. The retrieval and rules comparators were run again at 1.0 (44 jobs,
`*-rp1.0.json`, pinned at 3903b90) and read with `retrieval_read.py`, which takes the `-rp1.0`
adapter runs. Own minus sibling throughout, the pilots' at 97.5%:

| reading | at 1.1 | at 1.0 |
|---|---|---|
| Openstack H1 pilot, 22 runs, 97.5% | +0.005 [-0.009, +0.019], K 24 | +0.002 [-0.012, +0.016], K 19 |
| Wikimedia H1 pilot, 22 runs, 97.5% | +0.001 [-0.013, +0.015], K 16 | +0.006 [-0.005, +0.018], K 13 |
| Openstack retrieval, k = 1 | +0.022 [+0.002, +0.041], inconclusive | +0.012 [-0.005, +0.028], inconclusive |
| Openstack retrieval, k = 3 | +0.026 [+0.006, +0.047], inconclusive | +0.017 [+0.000, +0.034], inconclusive |
| Wikimedia retrieval, k = 1 | +0.005 [-0.012, +0.024], inconclusive | +0.009 [-0.004, +0.024], inconclusive |
| Wikimedia retrieval, k = 3 | +0.009 [-0.007, +0.026], inconclusive | +0.012 [-0.003, +0.027], inconclusive |
| Openstack distilled rules file | +0.002 [-0.003, +0.007], carries none as large as the SESOI | -0.003 [-0.009, +0.003], carries none as large as the SESOI |
| Wikimedia distilled rules file | -0.001 [-0.004, +0.002], carries none as large as the SESOI | -0.001 [-0.006, +0.004], carries none as large as the SESOI |

`partition-pilot-<org>-rp1.0.json`, `-sensitivities-rp1.0.json` (the AI-trailer and backport
sensitivities) and `-k-rp1.0.json` (the cell read at its new K) are the 1.0 counterparts. The run
spread falls at 1.0, so the sized K falls with it. No reading changes category: H1, retrieval and
the adapters stay inconclusive, and the distilled rules files still carry no contrast as large as
the SESOI.

**The contamination battery at 1.0** (`contamination-openstack-6mo-with_context-rp1.0.json`) runs in
the dtypes of the stored `-gapk` run (membership in bf16, guided completion in fp32), on another
node. The membership gaps agree to three decimals (Min-K% -0.130, Min-K%++ -0.075, Gap-K% -0.056), and Min-K%++ separates the
windows at AUC 0.541 in both, so the blind-baseline reading stands. Guided completion's gap moves
from +0.003 to +0.008, still near its floor.

**Not rebuilt, and why.** The calibration ladder (`calibration-marker-*`) predates the fp32
registration and records no LoRA rank, so rescoring would change its dtype too and `--reuse-from`
refuses it; the partition-level planted runs, outcome-neutral test 5 for H1, are rescored above
instead. The `-stopping` pilot and simulation were written by an earlier `partition_pilot.py` and
are superseded by the fixed K. **Still running:** the H1 simulations on the 1.0 pilots and placebo
runs (SPORC 21829169 and 21829170), and the determinism check at 1.0 on two nodes.

### fp32 still reproduces across nodes without the penalty (2026-10-08)

`# research(2026-10)`. `scripts/determinism_check.py`, `datasets/results/determinism-sym-0-gh-a-001-rp1.0.json` and
`determinism-sym-0-gh-a-082-rp1.0.json`, the base model over the same 150 prompts at penalty 1.0 in two jobs on two
nodes (TIGRIS 239444 and 243769, the second excluding the first's node rather than waiting on the
node the 1.1 measurement used). fp32 differs on 0 of 150 predictions between the jobs; bf16 differs on
3 to 5 between them and on at most 1 within one process. The fp32 registration holds
under the registered decoder.

### The rules files against no file and against each other, at penalty 1.0 (2026-10-08)

`# research(2026-10)`. `rules-reading-openstack-rp1.0.json`, `rules-reading-wikimedia-rp1.0.json`. The
read contrast, distilled own minus sibling, keeps its reading at penalty 1.0 (the rescoring entry
above). The contrasts the 2026-10-07 read reported but did not read move, and three now lie wholly
beyond the SESOI. Each is a 95% interval over the first ten admissible partitions:

| contrast | OpenStack, 1.1 | OpenStack, 1.0 | Wikimedia, 1.1 | Wikimedia, 1.0 |
|---|---|---|---|---|
| distilled own minus none | -0.0105 [-0.0215, +0.0006] | -0.0241 [-0.0401, -0.0089] | -0.0013 [-0.0074, +0.0043] | -0.0107 [-0.0207, -0.0014] |
| written own minus none | -0.0112 [-0.0230, +0.0013] | -0.0240 [-0.0396, -0.0096] | +0.0011 [-0.0051, +0.0073] | +0.0197 [+0.0059, +0.0345] |
| written own minus written foreign | -0.0039 [-0.0147, +0.0065] | -0.0274 [-0.0455, -0.0120] | +0.0056 [+0.0012, +0.0116] | +0.0397 [+0.0247, +0.0564] |
| distilled own minus written own | +0.0008 [-0.0075, +0.0082] | -0.0001 [-0.0080, +0.0084] | -0.0024 [-0.0070, +0.0012] | -0.0303 [-0.0452, -0.0167] |

At the registered decoder a distilled file lowers exact match on both organizations, both intervals
below zero. The written guides split: Wikimedia's raises exact match over no file and
beats OpenStack's guide on Wikimedia code by about four times the SESOI, while OpenStack's lowers
it and loses to Wikimedia's guide on OpenStack code. These remain reported, exploratory contrasts:
the rule fixed before the run reads only distilled own minus sibling. That a written guide can carry
an organization-level difference the distilled files do not is the question the comparator was
added to ask, and on Wikimedia it now has a development-window answer to test.

### Check 5 fails at the registered decoder: plain greedy drops a half-rate convention (2026-10-09)

`# research(2026-10)`. The planted partition runs rescored at penalty 1.0 (`rq1-partition-*-plant*-rp1.0.json`),
read by `neutral.planted_convention`, the registered outcome-neutral test 5, beside their 1.1 originals.
Emission is how often an adapter writes its own half's marker on its own half's test window, averaged
over the arms:

| planted run | emission at 1.1 | emission at 1.0 | check 5 at 1.1 | check 5 at 1.0 |
|---|---|---|---|---|
| OpenStack, planted in 50% | 0.800 | 0.393 | 10 of 10 | 0 of 10 |
| OpenStack, planted in 25% | 0.578 | 0.017 | not registered | not registered |
| Wikimedia, planted in 50% | 0.818 | 0.244 | 10 of 10 | 2 of 10 |

At 1.1 the adapters wrote the marker more often than it was planted, and check 5 passed every run.
At 1.0 they write it less often than it was planted, and check 5 fails on 18 of 20 runs. The penalty
amplified the convention, as the calibration entry found (0.628 against 0.243 sampled), and plain
greedy decoding keeps only an adapter's most likely output, so a convention it learned at half the
rate is not that output on most examples. The registered positive control fails at the registered
decoder, so Stage 1 cannot go out with both as they stand.

**What the instrument can see.** Greedy exact match credits a convention only where an adapter
adopts it as its most likely output. A convention a team applies in half its refinements is then
invisible to H1, whatever the adapter learned. Three ways forward, none chosen yet:

1. Keep plain greedy and plant the control at a majority rate, stating that H1 tests conventions an
   organization applies in most of its refinements. The fraction must come from a measurement made
   before it is registered, and the change from 0.5 is disclosed as made after this pilot.
2. Keep the plant at 0.5 and change the estimand to expected exact match under sampling at
   temperature 1, which follows the learned rate (0.243 sampled against 0.251 planted, calibration
   entry). A larger change: sampling variance, more generations per example, every reading redone.
3. Return to the checkpoint's 1.1. It passes check 5 only by distorting what an adapter learned,
   which is the reason it was dropped.

**Next, a measurement for option 1:** the first ten admissible partitions of each organization
planted at 0.75 and read at 1.0 (`partition_run.sbatch PLANT=0.75`). Whether greedy detects a 75%
convention bounds what option 1 can claim. The choice among the three is AJ's.

### Planned before any likelihood result is read: H1 on the reference's log-probability (2026-10-09)

`# research(2026-10)`. Decided with AJ after the check-5 failure above: H1's primary per-example score
becomes the mean log-probability per token of the held-out reference under each arm
(`likelihood_score.py`, `logprob_per_token`), with greedy exact match kept as a registered
secondary. Held-out log-likelihood is the log score, a strictly proper scoring rule (Gneiting and
Raftery, JASA 2007), and comparing per-author language models by the perplexity they assign a text
is the established attribution method (Huang, Murakami and Grieve, PLOS ONE 2025, authorial language
models). It needs no decoder, so it cannot drop a convention learned at a minority rate the way
greedy decoding does. Sampling-based exact match was rejected: greedy beats the average sample on
most benchmarks and sampling adds variance that can reorder models (Song et al., NAACL 2025), and
temperature 0 was best for code refinement in a 2024 replication (arXiv:2412.02789).

Fixed now, before the 76 likelihood jobs (`likelihood-partition-*-rp1.0.json`) are read:

1. **Per-example score.** Mean log-probability per token, so each example weighs equally as in exact
   match. Within an example the own-minus-sibling difference is the total log-likelihood ratio over
   the reference's token count, which shrinks an edit inside a long hunk; the total log-probability
   (`--metric logprob`) is reported beside it as a sensitivity, deciding nothing.
2. **Check 5 on likelihood.** The planted-at-0.5 runs pass when the registered gate, read on
   `logprob_per_token`, gives `pass` (both halves' binding intervals above zero), on every run as
   for exact match, with check 6 still read on exact match (the adapters must generate).
3. **The SESOI, by anchor.** No published threshold exists for a likelihood gain, so the SESOI keeps
   its cost-benefit meaning, one more exact refinement per hundred review comments (0.01 in exact
   match, 2026-09-30 entry), carried into likelihood units by the exchange rate between the two
   scores on the positive control: SESOI_lik = 0.01 * (adapter minus base, logprob_per_token) /
   (adapter minus base, exact match), each the mean over every adapter arm on its own half in the
   46 unplanted development runs of both organizations. The positive control is not H1's contrast,
   so this rate is fixed without reading own minus sibling. It sets K through xi as the
   exact-match SESOI did.
4. **No H1 likelihood verdict, margin or K is reported** until the SESOI above is computed and
   committed; `partition_pilot.py` reports them as unregistered on any metric `metric_sesoi`
   gives no SESOI for until then.

### H1 on likelihood: check 5 passes at half and a quarter, and OpenStack carries a contrast (2026-10-09)

`# research(2026-10)`. Read under the rules fixed in "Planned before any likelihood result is read" above,
committed (ea562bf) before the 76 likelihood jobs were pulled. `likelihood-partition-*-rp1.0.json`,
`likelihood-sesoi.json` (74e8195, computed by rule 3 as fixed in ea562bf, which leaves no free
parameter; the job logs committed with it print each run's arm means),
`partition-pilot-<org>-likelihood.json` and `-likelihood-total.json`.

**The SESOI** carried from exact match by the positive control: adapters raise the per-token
log-probability of their own half's references over the base model by
0.4372 nats and exact match by 0.2384, over 92 arms in 46 runs, so
SESOI = 0.01 * 0.4372 / 0.2384 = 0.0183 nats per token.

**Check 5 on likelihood passes.** Planted in half of each half's refinements: OpenStack 10 of 10,
Wikimedia 10 of 10 (greedy exact match: 0 of 10 and 2 of 10). Planted in a quarter, below what
check 5 requires: OpenStack 10 of 10. The measure sees a convention learned at a minority rate.

**Greedy exact match planted at 0.75** (`rq1-partition-*-plant0.75.json`, `partition_run.sbatch PLANT=0.75`, 20 runs, the measurement the
check-5 entry queued for option 1): every run's own verdict is `pass` (own minus sibling near +0.2),
and every run fails check 5 on test 6, because a sibling adapter that writes its own marker on
nearly every output never matches the other half's references exactly, so its exact match is 0,
which test 6 reads as degenerate. Greedy exact match therefore detects a convention applied in
three refinements of four and not one applied in half; likelihood, scored at half and a quarter,
detects both.

**H1 on the development window, likelihood** (22 runs an organization, own minus sibling in nats per
token, the registered Holm levels; total log-probability, the registered sensitivity, and greedy
exact match, the registered secondary, beside it at 97.5%):

| organization | 97.5% | 95% | inside the SESOI band | total log-probability, 97.5% | exact match, 97.5% |
|---|---|---|---|---|---|
| OpenStack | +0.0231 [+0.0081, +0.0402], supported | +0.0231 [+0.0097, +0.0376], supported | no | +0.740 [+0.243, +1.351] | +0.002 [-0.012, +0.016] |
| Wikimedia | +0.0058 [-0.0004, +0.0125], inconclusive | +0.0058 [+0.0003, +0.0117], supported | yes | +0.161 [+0.033, +0.293] | +0.006 [-0.005, +0.018] |

OpenStack's adapters assign their own half's references more probability than the sibling half's
adapters do, at both levels; the estimate is above the SESOI and the lower bounds are below it. Wikimedia's
contrast is positive at 95% and sits inside the SESOI band at both levels. Total log-probability
agrees in direction on both. Exact match reads both as inconclusive, as before. K, sized on the
likelihood pilot's run spread at the SESOI, falls to the floor of 10 on both. This is the
development pilot, not a confirmatory read; the confirmatory cells read the sealed test window.

**Still to do before Stage 1:** the H1 sensitivity simulation on likelihood (`partition_sensitivity.py`
simulates exact match from the placebo run; it needs the metric), and the manuscript's H1 measure,
SESOI, K and check 5 rewritten from these readings.

### The H1 simulation on likelihood: detectable effects below the SESOI, and a null that runs hot at K = 10 (2026-10-09)

`# research(2026-10)`. `partition-sensitivity-<org>-rp1.0-logprob_per_token.json` (TIGRIS 251070 and 251061,
pinned at e6fc180), `scripts/partition_sensitivity.py --metric logprob_per_token`. The pool is each
pilot's 22 runs averaged per example and shrunk toward the mean contrast by the share of its spread
that is not noise (OpenStack 0.958, Wikimedia 0.701); each simulated run adds the change-by-run
noise measured on its pilot (per example 0.1291 and 0.1320, shared by a change
0.0162 and 0.0249) and a run shift calibrated to the pilot's per-run spread. A first
version that put all run-to-run spread in the run shift, and one that kept 1/22 of the noise in the
truth, were reviewed and replaced before these runs. K = 10 on both, the floor the SESOI sizes; planned
changes 2017 and 2848. Detectable effect at one to three cells, in nats per token:

| organization, spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| OpenStack, pilot estimate | 0.0000 | 0.0102 to 0.0112 | 0.0094 to 0.0104 | 0.0073 | 0.0177 |
| OpenStack, sizing bound 90 | 0.0016 | 0.0103 to 0.0113 | 0.0094 to 0.0105 | 0.0085 | 0.0208 |
| OpenStack, pilot upper 99 | 0.0050 | 0.0118 to 0.0131 | 0.0110 to 0.0121 | 0.0112 | 0.0217 |
| Wikimedia, pilot estimate | 0.0040 | 0.0067 to 0.0075 | 0.0063 to 0.0070 | 0.0095 | 0.0185 |
| Wikimedia, sizing bound 90 | 0.0064 | 0.0091 to 0.0102 | 0.0084 to 0.0096 | 0.0195 | 0.0325 |
| Wikimedia, pilot upper 99 | 0.0085 | 0.0116 to 0.0132 | 0.0107 to 0.0122 | 0.0243 | 0.0390 |

Every detectable effect is below the SESOI (0.0183), and every simulated null reads inside the SESOI band,
so on likelihood the SESOI can serve as the equivalence bound, which on exact match it could not.
**But Wikimedia's null runs hot at K = 10**: at the 90% sizing bound its one-sided false-positive rate
exceeds the nominal 0.0125 and 0.025, and more so at the 99% point. OpenStack's stays at or below
nominal. With ten runs and Wikimedia's run-level spread the crossed interval is too narrow; the K
formula sizes reproducibility, not coverage.

**K rule, fixed here before any further simulation is read:** each organization's K is the larger of
the reproducibility K (`partitions.runs_needed` at the SESOI) and the smallest K in {10, 12, 15, 20,
25, 30, 35, 40} at which the simulated null's one-sided false-positive rate at the 90% sizing bound
is at or below nominal at both Holm levels, 4,000 null trials each
(`partition_sensitivity.sbatch RUNS=<K> NULL_ONLY=1`). The detectable effects are then simulated
again at that K.

### Wikimedia's K under the coverage rule: 20 (2026-10-09)

`# research(2026-10)`. `partition-sensitivity-wikimedia-rp1.0-logprob_per_token-k<K>-null.json`
(TIGRIS 255027 to 255033, pinned at 642f6d9), null only, 4,000 null trials per K, at the 90% sizing
bound; K = 10 is the full simulation above. The rule fixed in the previous entry reads this grid.

| K | null false positive, 97.5% | null false positive, 95% | within nominal |
|---|---|---|---|
| 10 | 0.0195 | 0.0325 | no |
| 12 | 0.0165 | 0.03025 | no |
| 15 | 0.0135 | 0.0245 | no |
| 20 | 0.0095 | 0.022 | yes |
| 25 | 0.0105 | 0.0215 | yes |
| 30 | 0.01075 | 0.02325 | yes |
| 35 | 0.013 | 0.02175 | no |
| 40 | 0.01 | 0.02225 | yes |

The smallest K within nominal at both levels is 20, and the reproducibility K is 10, so **Wikimedia's
K is 20**. OpenStack's null is within nominal at K = 10, so its K stays 10. The grid is not monotone:
K = 35 exceeds the 97.5% nominal by 0.0005, inside one Monte Carlo standard error at 4,000 trials
(0.0018). The rule takes the smallest passing K and is not re-read on that excursion. The detectable
effects are simulated again for Wikimedia at K = 20 (`RUNS=20`, TIGRIS 256458).

**What the noise model can misplace, measured.** `averaged_truth` takes every within-change
cross-product as noise shared by a change. A shift favouring one half's adapter cancels between
the halves in a real run, so redrawing it per change only widens the simulated interval, the
conservative direction. A shift the whole run shares in the contrast is real run-to-run spread
that the simulation would redraw per change and shrink with size, the anti-conservative direction.
`scripts/run_shift.py` (`run-shift-<org>-likelihood.json`) measures the second: the variance of a
run's mean residual over the pilot's 22 runs, less what the change noise implies
(per_example²/N + shared²·Σn²/N²), with its one-sided 90% upper bound. On OpenStack the estimate
is -2.4e-06, none beyond noise, and its upper bound 7.1% of the shared
variance; on Wikimedia 1.4e-05, 2.3% of the shared variance, upper bound
6.2%. At those upper bounds the variance moved onto a run's mean is
3.3e-07 on OpenStack and 1.6e-07 on Wikimedia, against
4.7e-06 and 2.5e-06 if all of the shared part were run-wide (for OpenStack
that worst case is a tenth of the run variance at the 90% sizing bound at the pilot's 206 changes,
and a larger share at the projected 2017). The misplacement is therefore negligible. The
OpenStack floor (simulated spread 0.0065 at sigma_run 0 against a pilot estimate of 0.0054) is
the spread partitions and change noise produce on their own, above the pilot's point estimate but
inside its interval and below the sizing bound of 0.0068, not a misplaced run shift.

**Still to do before a test read:** the gate takes K only from the
pilot's `sizing.runs` (10 on both), so a read at Wikimedia's K = 20 would be refused until the K
coverage rule has a registered K source; and the gate's `within_sesoi`, `meaningful` and
`below_sesoi` readings use exact match's 0.01 on every metric, not likelihood's 0.0183 (the pass
and bounded verdicts read the simulation's bounds and are unaffected).

### The gate reads K from the coverage rule, and every SESOI reading from the registered metric (2026-10-10)

`# research(2026-10)`. Closes the two items left "still to do" above.

**K.** `scripts/k_coverage.py` applies the K coverage rule (`partitions.coverage_runs`, the grid
`partitions.K_GRID`) to an organization's likelihood pilot and its simulations, and writes
`k-coverage-<org>-likelihood.json`, which `partition_pilot.py --sizing` takes as the K source of
a test read, and the only one it takes: `partition_pilot.py` and `require_test_read` refuse a
pilot's own sizing there. OpenStack K = 10 (the reproducibility K, its null within nominal
there), Wikimedia K = 20 (reproducibility K 10, coverage K 20). The rule refuses a grid point of another
organization, metric, pilot calibration, projected size or null-study count, a K off the grid or
repeated, and a gap below the first K that holds; K values above it are recorded and decide
nothing. A test reproduces each committed artifact from the committed pilot and grid.

**The registered metric.** `cells.REGISTERED_METRIC` is `logprob_per_token`, and a test read is
refused unless the read, its K source and its bounds were all made on it. `h1_test_gate`, the
replication read and `decomposition_gate` now take their SESOI from `metric_sesoi` (0.0183 nats
per token on the registered metric), so `within_sesoi`, `meaningful` and `below_sesoi` no longer
compare likelihood intervals with exact match's 0.01. `metric_sesoi` moved beside `SESOI` in
`decomposition.py`, reads `likelihood-sesoi.json` from the repository root rather than the working
directory, and raises when that artifact is missing instead of reporting the metric unregistered.

### Wikimedia at K = 20: detectable effects below the SESOI, the null within nominal at the sizing bound (2026-10-10)

`# research(2026-10)`. `partition-sensitivity-wikimedia-rp1.0-logprob_per_token-k20.json` (TIGRIS
256458, pinned at 642f6d9, `RUNS=20`), the simulation the K coverage rule queued. Pool, noise
and shrinkage as at K = 10; 1,000 trials and 4,000 null trials a point, 2,848 planned changes.
Detectable effect at one to three cells, in nats per token:

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0000 | 0.0037 to 0.0041 | 0.0034 to 0.0038 | 0.0035 | 0.00725 |
| pilot estimate | 0.0037 | 0.0050 to 0.0054 | 0.0046 to 0.0050 | 0.00575 | 0.01375 |
| sizing bound 90 | 0.0062 | 0.0067 to 0.0073 | 0.0062 to 0.0067 | 0.0095 | 0.022 |
| pilot upper 99 | 0.0085 | 0.0083 to 0.0091 | 0.0077 to 0.0084 | 0.01325 | 0.02475 |

Every detectable effect is below the SESOI (0.0183), and below its K = 10 value at every spread
point. At the 90% sizing bound the null reads false positives within nominal at both levels, as
the coverage rule required. At the pilot's 99% upper spread the 97.5% rate, 0.01325, exceeds the
nominal 0.0125 by 0.00075, inside one Monte Carlo standard error at 4,000 trials (0.0018).
Reproducibility failure is 0 at every point. The simulated null reads bounded in at least
0.9752 of trials at the registered two cells, and 0.94875 at worst (one cell, 97.5%, 90% lower spread).

**The registration now quotes the registered metric.** `registered-decisions.md` ("Interval the
gate reads", "Number of runs", "Stated power"), the interval paragraph of `outcome-neutral.md`, and
the estimand and development-window reading of `protocol.md` are rewritten on likelihood, from the
likelihood pilots, these simulations (OpenStack at K = 10, Wikimedia at K = 20) and the
`k-coverage-<org>-likelihood.json` K sources; `harvest.py` asserts every figure against them. A
claim's new `after` option counts a small integer such as a K only where its prefix precedes it,
so "K = 10" is not satisfied by every other 10 on the page.

### Registration figures follow the registered decoder and corpus v3 (2026-10-10)

`# research(2026-10)`. Three figures on the registration pages and the Stage 1 manuscript came from
different artifacts. Each now reads the one its registered setting produced: guided completion and
the contamination table from `contamination-openstack-6mo-with_context-rp1.0.json` (penalty 1.0);
the bf16 determinism statement from the 1.0 rerun (2026-10-08 entry), stated as status with the
counts left to that entry; and leakage from `window-report-openstack-v3.json`, the corpus v3 build
the frozen manifests count and `neutral.py` and `project_windows.py` cite. The manuscript's leakage paragraph
quoted the earlier `window-report-openstack.json` build and is repointed to v3.

### A test read refuses a run whose outcome-neutral battery did not hold (2026-10-10)

`# research(2026-10)`. The halt rule ("any outcome-neutral test failing halts the study") was
enforced on the unplanted runs only for leakage, which writes `halted` into a run and
`partitions.partition_run_windows` refuses; a failed positive control, manipulation check or
non-degeneracy check was recorded in the run's battery and never read. Registered-report guidance
applies a registered exclusion rule by the procedure fixed at Stage 1, never case by case
(the TU Delft and JBEF Registered Reports guidelines), so the gate now does it: every run a test read
takes must carry a battery that held (`neutral.recorded_battery`, `neutral.battery_holds`), the
likelihood rescorings through the generation run named in `scored_from`, and
`cells.require_test_read` refuses a report that does not record one for every run file. A
rescoring borrows the battery only of the run it scored (`neutral.SCORED_IDENTITY`: model, rank,
seeds, training size, corpora), and a planted run, check 5's, is refused as one of H1's runs. A
development read records each run's battery without refusing. All 46 unplanted development runs
resolve a battery that held, so no reading changes.

### Qt answers the permission request: details through gerrit-admin (2026-10-14)

Qt answered QTQAINFRA-8064 on 2026-10-14: the ticket is In Progress, and its assignee
wrote that the purpose "sounds reasonable" and asked for the details to go to Qt's Gerrit
administrators by email. The request sent to them the same day asks for the inline comments and
revisions of changes from October 2024 to October 2026, the pilot through test windows
(`corpus/windows.py`), fetched by one client at 2 seconds between requests, with a pause on any
5xx and the identifying User-Agent `cli.USER_AGENT`; no review text is published, and an author
can ask to be removed.

This is not yet permission in writing, so nothing changes in the design of record: Qt stays out
of `REST_PERMITTED`, no Qt fetch runs, and held Qt data stays out of every confirmatory cell.
Qt is admitted if the terms are agreed before the Stage 1 report is submitted (2026-11-20), with
its host entry paced at those terms.

### Planned before any adapter d_org on s is read: H2 as a Qt cell against a C++-matched foreign adapter (2026-10-14)

`# research(2026-10)`. Decided in the research-question review of 2026-10-14 (AJ's full-auto
grant; the host questions at the end stay his), and revised the same day after an independent
review. The mock review panel ranked H2 resting on two pending permissions as the likeliest reason
for a continuity acceptance (papers PR #85, `org-house-style/REVIEW-PANEL.md`, item 1), and the
registered rule makes H2 exploratory with near certainty: Chromium's infra-dev list has sent only
an automatic reply to the request of 2026-09-23, and its freeze by 2026-10-23 is also blocked on
cutting chromium/src below the project and on sub-month fetching past the host's 10,000-result cap
(Plan A).

**What was already known.** No adapter d_org on s exists on any corpus: the decomposition pilots
ran no H2 cell. Two related readings do, and both were in view when this was decided: the retrieval
comparator's sibling-minus-foreign readings on OpenStack and Wikimedia (2026-10-06), and RQ2's
source-attribution pilots on held Qt and AOSP client updates, which found no organization signal
within C++ beyond content and project at 64 examples a client and one for AOSP, not Qt, at 128 and
256 (2026-09-18 and Plan F). The second is why AOSP
comes last in item 1.

**Checked and rejected.**

- *A language-matched pair inside the admitted hosts.* Wikimedia's registered halves hold 153 and
  60 `.py` training examples of 2,094 and 2,095 (`split-criteria-wikimedia.json`), and OpenStack's
  hold no PHP, so neither can train a foreign adapter at N = 1,850 in the other's language.
  Wikimedia's sibling-minus-foreign retrieval reading against OpenStack, +0.0640 [+0.0434,
  +0.0853] at k = 1 (2026-10-06 entry), bounds the language confound from above, since it also
  holds any organization effect.
- *OpenDev's namespaces as organizations.* It reopens H1's registered OpenStack cell (splits, K,
  simulations), and the namespaces share a host, CI and foundation.
- *Full Chromium by 2026-10-23.* Three blockers in nine days, at the scale the study chose to wait
  on (2026-10-08 entry).

**Fixed now**, before any adapter d_org on s is read:

1. **Cells and source.** If Qt and Chromium are both admitted as evaluated organizations (rule
   unchanged), H2 is that pair, each cell matched as in 3. Otherwise, if Qt is admitted, H2 is one
   confirmatory cell, Qt, against the first of these sources whose host is admitted for this use
   when the first H2 development contrast is read, and whose pool covers every matched draw in 3:
   (a) Chromium, with its maintainers' permission; (b) Fuchsia, from Qt's own training-window
   months, live and never read by this study; (c) AOSP, changes created 2024-10-01 to 2025-03-26,
   before `aosp-main` went read-only. Fuchsia's and Chromium's git hosts serve AOSP's robots.txt
   line for line (read 2026-10-14). Otherwise H2 has no confirmatory cell, as before.
2. **Estimand.** "C++" means `CPP_SUFFIXES` throughout (`.h` included, `.c` not). The confirmatory
   H2 cell reads Qt's held-out C++ examples, the estimand `cpp_supplement` computes today; the
   whole-hunk d_org is reported beside it and decides nothing. H1's Qt verdict stays on all of Qt's
   examples. The joint shares, the total s(O_a) - s(P_x) and a restricted d_proj are read for Qt on
   its C++ examples, reported only, since the joint bootstrap needs one example set.
3. **Matched foreign arm.** For each run and each evaluated half, the foreign adapter trains on N
   examples from the source: as many C++ examples as that run's sibling draw holds, the rest from
   the source's other files, drawn with the run's training seed. Sibling and foreign then match in
   total and in C++ examples. The pool has to cover the draws of all 40 admissible splits. It is
   deduplicated against Qt like any organization, and the foreign pool against Qt's evaluated test
   window joins check 4 at the sibling's threshold (2% at Jaccard 0.7); a pool over it leaves H2
   exploratory and does not halt H1. Filtering foreign training
   data toward the target has precedent in Turhan et al.'s nearest-neighbour filter of
   cross-company data (EMSE 14(5), 2009, doi:10.1007/s10664-008-9103-7).
4. **AOSP's projects**, if AOSP is the source: the projects in its manifest at `android-15.0.0_r1`
   whose tree at that tag is more than half C++ by code-file count (read from git, no review
   data), taken in descending order of their NoteDb change count until the pool covers every
   draw. The ten projects fetched over REST on 2026-09-18 are too few for a draw in this span
   (counted on held data, which enters no figure).
5. **Qt's admission** needs its terms in writing and its cells' bounds simulated and committed
   before submission; the gate already refuses a cell without bounds. H1 then has three cells,
   so every cell's simulation is rerun at three.
6. **K and bounds** for the H2 cell come from its own development pilot and simulation. A cell
   whose detectable effect is δ or more at K = 40 is read supported or inconclusive, never
   bounded. Qt's joint read on its C++ examples takes the larger of its H1 and H2 K, since every
   run trains own and sibling adapters. The H2 test-window read over partitions goes through
   `require_test_read`.

   > **Superseded later on 2026-10-14.** The second sentence of item 6 ("never bounded") gave way
   > to the bounded reading at the SESOI (entry below); the rest of item 6 stands.
7. **Vocabulary.** Both hypotheses are reread on identifier-renamed references (panel item 5),
   which matters most for H2: Qt's sibling knows Qt's API and no foreign adapter does. The
   foreign source's reviewer overlap with Qt is reported beside the exposure analysis.

> **Superseded on 2026-10-14.** No googlesource git host is in `GIT_PERMITTED` until its
> maintainers grant permission in writing (entry of that date).

Open, AJ's: which hosts are admitted for the foreign draw (Fuchsia's and Chromium's git hosts
before infra-dev answers; AOSP's is in `GIT_PERMITTED`), and whether the pending HSRO protocol
(IRB0000393) needs an amendment naming the source.

### The gate reads H2's confirmatory cell on C++ examples against the matched foreign arm (2026-10-14)

`decomposition.design(admitted, foreign_source, h2_withdrawn=...)` implements item 1 of the plan
above: the pair both ways when Qt and Chromium are admitted, otherwise one Qt cell against
`foreign_source`, one of `FOREIGN_SOURCES`, refused without Qt admitted. No read takes the source
from a caller: `registered_design` reads `FOREIGN_SOURCE`, set by the commit that fixes the source
before the first H2 development contrast, and `H2_WITHDRAWN`, set if the foreign pool fails check
4, which leaves H1 alone at the whole family level. The gate, both supplements, `registered_read`
and `h1_test_gate` all read it, so no source can be tried against a contrast and then chosen.
Every confirmatory H2 cell reads its organization's C++ examples (`H2_POPULATION`, filtered lazily
through `Restricted`, so rows of organizations H2 does not read are never parsed) against the arm
`foreign_arm(source, sibling)` names, one per evaluated half (`matched_clusters`, through
`paired_clusters`). `decomposition_gate` keeps H1's verdict on every example and takes the joint
shares, the sum and H1 restricted to C++ on the C++ examples, labelling each cell and joint
reading with its population; exploratory cells are unchanged. `whole_hunk_supplement` replaces
`cpp_supplement`: the same matched contrast over every example, reported only. An H2 development
read also needs H2 bounds, which only the H2 simulation supplies, so none can run yet. The matched
sampler and the partition jobs that train the foreign arms are the next step; no H2 contrast has
been run.

### The bounded reading becomes a one-sided equivalence test at the SESOI (2026-10-14)

`# research(2026-10)`. A cell read bounded when its upper bound fell below the effect its
simulation says it detects at its Holm level: a margin set by the design's size, not by what
matters. Equivalence bounds are set by the smallest effect size of interest (Lakens, Social
Psychological and Personality Science 8(4), 2017; Lakens, Scheel and Isager, AMPPS 1(2), 2018,
which also describes bounds at the smallest effect a study has the power to detect), and this
study has a justified SESOI, δ (2026-09-30 and 2026-10-09 entries). So a cell now reads bounded
when its upper bound at its Holm level lies below δ (`decomposition.cell_verdict`, `margin`):
one-sided, since both hypotheses are directional, so a reversed effect still reads bounded. A
cell's simulation stays required before a test read, as its power, not its margin; a cell
without one is still never read bounded.

Power of the new reading under a true null, from the registered simulations: the share of null
studies whose interval lies inside ±δ (`null_reads_absent`; every such study reads bounded or, if
its lower bound clears zero, supported, so the bounded share is at least this share less the
false-positive rate) is 1.0 at both Holm levels and every spread target, for OpenStack at K = 10
(`partition-sensitivity-openstack-rp1.0-logprob_per_token.json`) and Wikimedia at K = 20
(`partition-sensitivity-wikimedia-rp1.0-logprob_per_token-k20.json`).

Decided after the development pilots were read, and disclosed as such in the Stage 1 design
history. On the 22-run likelihood pilots (`partition-pilot-<org>-likelihood.json`), OpenStack's
+0.0231 [+0.0081, +0.0402] at 97.5% is supported under either margin. Wikimedia's +0.0058
[-0.0004, +0.0125] at 97.5% read inconclusive against its registered detectable effect, 0.0071,
and would read bounded against δ, 0.0183; at 95%, the level H1 alone is read at, it is supported
([+0.0003, +0.0117]) under either margin. That 97.5% cell is the only development verdict the
change moves. The change makes a bounded reading reachable wherever the interval excludes δ,
which is its purpose; the development window never stands for the test window. It supersedes
the second sentence of item 6 of the H2 plan above: a cell whose detectable effect is δ or more now reads bounded when
its interval excludes δ, which an equivalence test permits whatever its power. The Stage 1 design
history states the change and its timing (papers PR #88, `org-house-style/sections/30-rq.tex`).

### Google's git hosts need their maintainers' written permission, as Qt's REST API does (2026-10-14)

`# research(2026-10)`. The 2026-10-08 entry admitted android.googlesource.com on its own robots.txt,
which leaves git fetching open (RFC 9309 ties a robots.txt to the scheme and authority it is
served from, sections 2.3 and 2.3.1.2), and set aside the reading that the review site's
`Disallow: /` expresses the operator's wish about the records themselves. That reading is the
stronger one: RFC 9309 says its rules "are not a form of access authorization" (section 1), so
compliance with a robots.txt does not settle whether collection is wanted, and Gold and Krinke
(EMSE 27, 2022, section 4.2.5) extend a mining study's compliance to a platform's terms and
conditions, citing a platform's demand that researchers stop collecting data it had not
permitted. The study asked Chromium's infra-dev list on 2026-09-23, mentioning the AOSP data
already held, and has had only an automatic reply; AOSP's own maintainers were not asked. So every googlesource git host is refused until its
maintainers grant permission in writing: `GIT_PERMITTED` refuses android, chromium and fuchsia
(fuchsia added), and every host's pacing floor now applies whether or not it is permitted.

This sets what "admitted for this use" means in item 1 of the H2 plan above: H2's foreign source is
the first of Chromium, Fuchsia and AOSP whose maintainers grant written permission before the first
H2 development contrast, in that order whatever order they answer in. Drafts to Fuchsia's discuss
list, to AOSP's android-contrib list, and a narrowed follow-up to Chromium's infra-dev list (about
2,000 changes over git each) are with AJ. Data
already held from these hosts stays out of every figure until then and is deleted on refusal.

### The matched foreign draw implemented (2026-10-14)

`holdout.matched_foreign_draw` builds item 3 of the H2 plan: for one run's sibling draw it takes as
many in-language rows from the foreign pool as the sibling holds and fills the rest from the
pool's other rows, each stratum shuffled by the run's training seed and the sibling it is matched
to (a refinement of item 3's "the run's training seed", so a run's two foreign adapters get
independent draws). A pool that repeats an example id is refused, since repeats would count as
capacity. A pool that cannot cover a draw is
refused, never trained smaller, since that is a source that does not qualify. The partition jobs
call it once a source's maintainers grant permission and its pool is built; no foreign draw has
been made.

### Qt grants the REST API in writing; its host joins `REST_PERMITTED` (2026-10-15)

Qt's Gerrit administrators answered the 2026-10-14 request by email on 2026-10-15
(QTQAINFRA-8064): requests at a 2-second interval are fine, an identifying User-Agent works for
them, and they asked for the address the requests come from, which was sent the same day (the
collector's own address; a change is announced before collection resumes). If their automated
systems block the client, they unblock it on request. codereview.qt-project.org is now in
`REST_PERMITTED` at those terms: 2 s between requests and one client machine-wide. The 15-minute
quiet period after any 5xx is ours, as long as Wikimedia's, since Qt's firewall once outlasted
25 minutes of silence (`pacing.Pacer`). robots.txt still reads `Disallow: /`; the written grant
is what opens the host.

This is the permission the 2026-10-14 entry waited on, and it settles only the fetch. Qt is not
yet admitted: `ADMITTED_ORGANIZATIONS` is set in one commit after 2026-11-20 (IMPL item 2), and
before then Qt's fetch of the four windows, freeze, split check, development pilot for K and
both cells' simulations must land (IMPL item 3d). Qt's confirmatory test window is collected only
after in-principle acceptance, so it can only come from a fetch made under these terms.

### The label audit read on OpenStack's items alone (2026-10-15)

The audit sampled OpenStack and Qt alike, and the Stage 1 text quoted agreement pooled over all
383 items, so a published figure rested partly on Qt's review records, fetched before Qt granted
permission. `scripts/label_audit_by_org.py` reads the committed agreement report again on one
organization's items through the same function as the pooled reading
(`label_audit_agreement.readings`), so every pair is read: the five labels, valid against the
rest, outside names, the model raters on the human's items, the human pairs without the answers
reported as slips, and the halves of the human check. The report keys labels by example id in
sorted neutral-id order and slips by neutral id; the ids are rebuilt from that order, and the
whole pooled reading is recomputed from them and refused unless every pair reproduces the report
(all do, to 1e-12). Valid shares are the report's own per-organization rates.

On OpenStack's 191 items (`label-audit-v2-openstack.json`): rater A labels 82.7% valid,
95% Wilson interval [76.7%, 87.4%]; rater B 84.8% [79.0%, 89.2%]; the human 85.7% of 77
[76.2%, 91.8%]. The model raters agree on 86.4%, κ 0.533, AC1 0.853; the human agrees with A on
80.5% (κ 0.249, AC1 0.792; without the slipped answers κ 0.312 on 71) and with
B on 79.2% (κ 0.230, AC1 0.777; without them κ 0.191). On the 77 checked items the model
raters agree at κ 0.568, and the human's agreement with A reads κ 0.278 on the first half of the
check and 0.227 on the second. The pooled reading's conclusions hold on OpenStack alone:
same-family model raters agree with each other more than with the human, so the model labels
stand for the corpus's valid share, not for one example's label. The Stage 1 draft quotes these
figures from papers branch `p4/panel-writing`.

### Planned before any planted quote-style result is read: the exchange rate on a code-level convention (2026-10-15)

`# research(2026-10)`. δ is carried from exact match to s at the rate of the adapters' gain over
the base model on each scale (0.4372 / 0.2384 over 92 own-half development arms, 2026-10-09), and
most of that gain is the adapter learning the task's output format, which says little about the
rate for small differences between adapters (Stage 1 review panel, item 15). This measures the
rate on a convention of the kind the study asks about, fixed here before any run:

1. The convention: each half of a partition run writes its Python refinements in its own quote
   style, half a single and half b double, on plain literals only (`planted.to_single`,
   `to_double`: literals found by Python's tokenizer, single-line, holding no quote or backslash,
   never prefixed or inside an f-string; a fragment that does not tokenize is left alone), in
   every window
   (`placebo_corpus.py --plant-convention quotes`, jobs `PLANT_CONVENTION=quotes`, tagged
   `-plantquotes<f>`). In PHP or shell the quotes differ in meaning, so only `.py` rows are
   eligible, about one in twelve of OpenStack's refinements on each side; Wikimedia has too few, so the
   rate is read on OpenStack and stands for both organizations, as the registered rate does.
2. The runs: OpenStack's first ten admissible splits at f = 1.0, and its first five at f = 0.5,
   each scored by `likelihood_score.py`.
3. The rate (`planted_exchange.py`): on each half's held-out examples the plant changed, own minus
   sibling adapter in s and in exact match; the rate is the summed gain in s over the summed gain
   in exact match across every half of the ten f = 1.0 runs, with a 95% percentile interval from
   resampling runs. The five f = 0.5 runs give the same rate again, as a check that it does not
   depend on the dose.
4. The rule: if the f = 1.0 interval excludes the registered rate 1.834, δ is carried at the
   planted rate, disclosed in the Stage 1 design history as a change made after the development
   pilots were read, and every bound on δ is recomputed. If it includes 1.834, the registered
   rate stands and the planted rate is reported beside it as a check. If exact match moves by
   nothing, no rate is read and the registered rate stands; if more than 1% of resamples move it
   by nothing, no interval is read and the registered rate stands. A Python fragment the
   tokenizer cannot read (a hunk cut inside a call or a string) is never planted, so the planted
   examples lean toward whole statements, and each half's realised share is reported.

### Wikimedia's corpus v3 frozen; the dataset's funnel published (2026-10-15)

The 2026-10-01 entry calls the OpenStack and Wikimedia v3 corpora frozen, but only OpenStack's
copy (`corpus-v3/openstack` on TIGRIS) carried the freeze manifest and splits; Wikimedia's held
its raw, built and refined months alone. No result depends on it, since every partition job
deduplicates the organization itself (`placebo_corpus.py --dedup-org`). The dedup, split, freeze
and verify stages were run on a copy of `corpus-v3/wikimedia` at 2dad2a1: they keep 5,513 of 5,699
refined examples (117 exact copies and 69 near duplicates removed), split as 582 pilot, 4,184
train and 747 development, which is `window-report-wikimedia-v3.json` exactly, and verify passes.
The manifest and splits were added to `corpus-v3/wikimedia` beside the files already there, byte
for byte.

`scripts/dataset_funnel.py` reads each frozen manifest and writes what every filtering rule
removed, in pipeline order and in each row's unit (changes, comments, hunks or examples), over the
months the build read, with each manifest's digest (`dataset-funnel.json`); the new docs page `dataset.md` states the
rules and shows that table, regenerated from the artifact and held to it by a test. Wikimedia's
build counted no comment from an account tagged as a bot (its bots post change-level messages),
and OpenStack's months were collected before ingestion kept the tag (2026-09-23), so the rule
could not run there and its row reads not counted; the template rule, which found no bot comment
in OpenStack's examples, carries the bot filter; Qt's bots comment inline under ordinary
accounts, and there it is what removes them. Qt joins the funnel once its fetch under the
2026-10-15 grant is built.

### A REST build can ask only what the host has not answered (2026-10-15)

A REST build asks the host for each change's comments and, for each anchored comment, a diff, and
under Qt's granted interval those requests set how long its build takes. `build --fewer-requests`
asks less: a change whose snapshot records `total_comment_count` 0 (Gerrit counts every inline
comment across a change's patch sets there) is not built and is counted as `uncommented_by_count`
in the month's drops, and each diff is asked once per change however many comments sit on that
file and patch set (a failed request is not remembered). The flag is off by default, so every
build without it, OpenStack's and Wikimedia's included, is as before; a month built with it says
so by carrying the `uncommented_by_count` key, even at zero.

It is not identical to the full build. The count is the snapshot's, taken at fetch, while a full
build reads comments live, so a comment posted between fetch and build on a change fetched at
zero is not read; and a diff that would have failed on a later identical request is answered from
the first. It is used only on a host for which a probe has asked the comments of a sample of
changes recorded at zero, under that host's terms, and every answer was empty; the probe and its
result are logged before the build.

### s split by token class: OpenStack's development contrast is not vocabulary alone, and it sits in the edit (2026-10-15)

`# research(2026-10)`. Review panel item 5 asked whether s measures an organization's vocabulary
rather than its conventions, since a sibling adapter has seen the organization's names and a
foreign one has not. `likelihood_score.py` now classes each target token as identifier or other
and as changed or copied, and stores each class's contribution to the mean per token
(`sphragis/experiment/tokens.py`): identifiers are Pygments' names other than the language's
builtins, a token touching one counting as one, so *other* is conservative; only the languages
these corpora hold are lexed, with the suffixes Pygments misreads pinned, and anything else reads
as text; changed or copied comes from aligning lines and then, within replaced lines, words and
symbols with the reviewed hunk. The contributions add back to s within fp32 rounding:
identifier, other and end, or changed, copied and end. This replaces the Stage 1 draft's plan to
reread both hypotheses on identifier-renamed references: renaming moves every arm off the
distribution it was trained on and removes naming conventions, which are house style too.

All 44 development runs the likelihood pilots read were rescored (PR #136, jobs pinned at
0c4f764). Of their 79,992 rows, 79,989 reproduce their stored log-probability exactly and three,
in one Wikimedia job, differ by at most 2e-6 nats, fp32 rounding; the whole-s pilots reproduce
`partition-pilot-<org>-likelihood.json`, OpenStack exactly and Wikimedia within 1e-11.

Development H1 own minus sibling, all 22 runs per organization, at the pilot's settings
(`partition-pilot-<org>-likelihood-split-<component>.json`, 95% crossed intervals; whole s:
OpenStack +0.0231 [+0.0097, +0.0376], Wikimedia +0.0058 [+0.0003, +0.0117]):

| Part of s | OpenStack | Wikimedia |
|---|---|---|
| identifier | +0.0122 [+0.0040, +0.0224] | +0.0011 [-0.0020, +0.0043] |
| other (not a name) | +0.0100 [+0.0013, +0.0203] | +0.0045 [-0.0001, +0.0095] |
| end token | +0.0008 [-0.0002, +0.0020] | +0.0001 [-0.0010, +0.0011] |
| changed by the revision | +0.0213 [+0.0094, +0.0352] | +0.0063 [+0.0017, +0.0113] |
| copied from the reviewed hunk | +0.0009 [-0.0023, +0.0037] | -0.0007 [-0.0030, +0.0015] |
| other and changed | +0.0093 [+0.0017, +0.0192] | +0.0047 [+0.0007, +0.0090] |

On OpenStack the part outside names carries 43% of the contrast, and its interval excludes
zero at 95%; so do Wikimedia's changed part and its other-and-changed part. Almost all of each
organization's contrast is in tokens the revision changed; the copied code carries none.
Exploratory and development-window only: it decides nothing, and the test window will be read
the same way as a registered secondary reading. Rows a lexer may have misread (identifier class
changing when each line is lexed alone, or error characters) were dropped from every arm and the
reading repeated: no estimate changed sign and no interval's verdict moved.

### Qt's fetch under its grant, and the comment-count probe its build waits on (2026-10-15)

Qt's fetch under its 2026-10-15 grant finished the same day: the pilot, train and development
months, 2024-10 to 2025-10, from the collector at the announced address, at 2 s, one client, with
no stop. A first probe asked Qt for the comments of 60 changes its snapshots record at
`total_comment_count` 0 and of 10 above zero: all 60 returned none and all 10 returned some. Sixty
empty answers bound the share of zero-count changes that carry comments only at about 5% (95%,
one-sided), too loose for a skip applied to about half of Qt's changes, and the script that wrote
that result was edited after it ran, so the result is not kept.

`scripts/comment_count_probe.py` now samples the rows the build skips: every month's rows the
build's own `cli.uncommented` reads as uncommented, a change recorded at zero in one month and with
comments later included as its zero row, 300 of them spread over the months in proportion to each
month's zero rows, and three rows above zero from every month as a control. It records a failed
request rather than stopping, resumes from the answers it has kept, and writes the 95% upper bound
on the share of skipped rows that carry comments (about 1% for 300 empty answers) and the digest
of the raw snapshots it asked from. `build --fewer-requests` refuses to run without `--count-probe`:
a probe for that organization that holds, bounds the share at 1% or less, and asked the snapshots
the build reads. Qt's build started at 13bd2a4 with the flag, before that refusal existed; the
probe runs from committed code once the build releases Qt's single-client claim. If it does not
hold, Qt is built again without the flag, which the build's mode check makes a rebuild of every
month.

### Chromium grants the REST API: its pool becomes H2's foreign source (2026-10-16)

`# research(2026-10)`. Chromium's infra-dev list answered the narrowed request of 2026-10-15, about
2,000 merged changes with their inline review comments created 2024-11 to 2025-08 from one client
at no more than one request a second, on 2026-10-15 (18:28 PDT), from a Chrome Infra address: "There
are no concerns with hitting Gerrit's REST API at such a rate." The thread is titled for
chromium-review and android-review, and AJ reads the answer as covering both. The request named
NoteDb over git; the answer names the REST API, which is the route used here. That scope is a
foreign pool, not Chromium as an evaluated organization, whose full corpus stays blocked as on
2026-10-14 (chromium/src's 18,509 merged changes a month against the host's 10,000-result cap).

By item 1 of the H2 plan (2026-10-14), H2's foreign source is the first of Chromium, Fuchsia and AOSP
whose maintainers grant written permission before the first H2 development contrast, so it is
Chromium, provided its pool covers every matched draw (item 3); `decomposition.FOREIGN_SOURCE` is
set by the commit that checks that coverage, not here. AOSP's held data stays out of every figure,
since the source is Chromium's.

**The pool, fixed before any of its yield is read:**

1. *Host and route.* chromium-review.googlesource.com over REST (`cli.REST_PERMITTED`, 1 s between
   requests, one client, five minutes quiet after a 5xx), into `datasets/gerrit-granted`, beside
   Qt's. The grant's scope is in code (`cli.GrantScope`): the transport answers only listings that
   name v8/v8 and nothing wider, `fetch` refuses other projects, other months and an earlier
   cutoff, `build` refuses REST reads without a cap of 170 or less and any month outside the grant,
   and `resume_when_allowed.sh` refuses the host, since it builds uncapped. The git route stays
   refused (`notedb.GIT_PERMITTED`): `fetch_chromium.sh` fetches whole projects through 2025-10.
2. *Project.* v8/v8 alone: of the five C++ projects that cleared the 2026-09-22 selection rule, the
   one with the largest projected C++ yield after chromium/src (2,387 examples over the ten training
   months if every human change were read, C++ 0.791 of files), reviewed on chromium-review. chromium/src is outside the grant's scale and
   the cap above.
3. *Months.* 2024-11 to 2025-08, cutoff 2024-11-01, each fetched whole (its query pages list changes
   with their comment counts).
4. *Reads.* `build --fewer-requests --read-cap 170`: each month reads at most 170 commented changes,
   drawn in the order of `sha256("20261016:<number>")` (`cli.READ_CAP_SEED`); the rest are counted as
   `over_read_cap`, a row of the dataset funnel. Not the lowest numbers: a month lists the changes
   last updated in it, so its lowest numbers are the oldest, longest-open ones; on Qt's granted
   snapshots, the 170 lowest commented numbers of each month from 2024-12 to 2025-10 had median
   days open of 15 to 66 against 0.4 to 1.9 for all commented changes (independent review). V8's
   listing carries `total_comment_count` (one in-scope request, 2026-10-16), so the comment-count
   probe can run: with its 300 zero-count rows and 30 controls (`comment_count_probe.py`, required
   by `--fewer-requests`), the study reads at most 2,030 changes, the grant's "about 2,000"; a
   control the cap also draws is read once, so the count can be lower. The cap holds per month and
   per build mode: a rebuild in the other mode draws from another candidate set, so the pool is
   built once, with `--fewer-requests`.
5. *Then.* refine, dedup, split as for any organization; the pool is deduplicated against Qt, and
   check 4 compares it with Qt's evaluated test window at 2% at Jaccard 0.7. If the pool cannot
   cover every matched draw, the source falls to Fuchsia, as item 1 says, and is not widened past
   the grant.

### Chromium's V8 pool, read within its grant, cannot cover a matched draw (2026-10-16)

`# research(2026-10)`. The pool fixed in the entry above, collected at 64a059c
(`datasets/logs/chromium-v8-pool-2026-10-16/`, raw snapshots in `datasets/gerrit-granted/chromium`,
backed up):

| stage | v8/v8, 2024-11 to 2025-08 |
|---|---|
| merged changes listed, created from 2024-11-01 | 7,885 |
| skipped: the listing records no comment (`uncommented_by_count`) | 3,683 |
| skipped: past the 170-a-month cap (`over_read_cap`) | 2,502 |
| changes read | 1,700 |
| examples built | 756 |
| after refinement (71 the reviewer's own suggested edit) | 685 |
| after deduplication (13 exact, 13 near copies) | 659 |

The comment-count probe held (`comment-count-probe-chromium.json`: none of 300 zero-count rows
carried a comment, every control did, upper 95% bound 0.0099), so the 1,700 reads plus its 330
are the grant's "about 2,000". V8's inline comments are mostly not a reviewer's on code a later
patch set changed: of the comments the build read, 4,441 sat on the commit message or patch set,
2,818 were the author's own and 1,242 lay outside any hunk the next patch set changed.

A matched foreign draw is N = 1,850 examples, so 659 cannot cover one, and at this yield the
whole 2,000 changes would give about 780. By item 5 of the pool rule the pool is not widened past
the grant, and by item 1 of the H2 plan the source falls to the next of Fuchsia and AOSP whose
maintainers grant written permission before the first H2 development contrast, in that order.
Fuchsia has not answered. AJ reads Chromium's infra-dev answer as covering android-review (entry
above), so AOSP is the source unless Fuchsia grants first, with its projects and window as item 4
of the H2 plan fixes them. The V8 pool stays held, enters no figure, and is reported as the source
tried first.

### Qt's corpus under its grant: the count probe holds, the split qualifies, 40 partitions are admissible (2026-10-17)

`# research(2026-10)`. Qt's months 2024-10 to 2025-10, fetched under the 2026-10-15 grant from the
announced address, were built with `build --fewer-requests` (started at 13bd2a4, before the probe
gate existed), then refined, deduplicated, split, frozen and verified (2026-10-16, 23:34), and
backed up. The probe the 2026-10-15 entry made a precondition then ran from committed code
(`comment-count-probe-qt.json`, from 8.47.98.37): none of the 300 zero-count rows it asked carried
a comment and every control did, so the share of skipped changes with comments is bounded at
0.0099, under `COUNT_PROBE_BOUND`, and the build stands without a rebuild.

The frozen corpus (`datasets/gerrit-granted/qt`, copied to TIGRIS as `corpus-v3/qt`, manifest
sha256 090d39a0…) holds 1,147 pilot, 7,493 train and 809 dev examples, the test window sealed; its
column joins the dataset funnel (`dataset-funnel.json`, `docs/dataset.md`), whose new first step
counts the 27,858 changes the build skipped because their listing records no comment.

The registered split qualifies (`split-criteria-qt.json`, against OpenStack's corpus v3): 37 and 36
projects, 3,798 and 3,705 training examples, the largest project at 0.498 and 0.440 of its half,
and a file-suffix total variation of 0.278 against OpenStack's ceiling of 0.319. `training_size.py`
reads Qt's own N as 2,900; every run trains at OpenStack's 1,850, the size floor
`admissible_partitions.py` takes. 40 partition seeds are admissible of the first 81
(`admissible-partitions-qt.json`), so K up to 40 is available. The development pilot follows: the
first 22 admissible seeds, run k at training seed k, each scored by `likelihood_score.py` after its
decoder check, as OpenStack's and Wikimedia's were. Qt is permitted, not admitted: its cells'
bounds are simulated and committed before submission, as the gate requires.

### The dataset's own record lists example ids, never review text (2026-10-17)

`# research(2026-10)`. With Qt and Chromium granted, this fixes what the dataset's Zenodo record
may hold. The ROADMAP's Zenodo item had left it waiting on the licence per host, the
withdrawn-changes decision and a takedown contact.

Each grant answered a request that promised the review text stays unpublished:

- Qt (request to gerrit-admin 2026-10-14, granted 2026-10-15): "No review text is published, and
  any author can ask to be removed."
- Chromium (infra-dev, 2026-09-23): "no raw data is redistributed"; the narrowed request granted
  2026-10-15: "no review text is published, and anyone can have their reviews removed on request."
- `docs/protocol.md` registers the same promise for every host.

A record carrying review text would sit outside both grants and the protocol, and Zenodo's
request-access gate does not change that: an approved request still hands the text over. Zenodo's
Terms of Use (v1.3, read 2026-10-17) make the uploader "exclusively responsible" for the content
and require it to be "suitable for open dissemination", in compliance with privacy and data
protection law. Gold and Krinke (EMSE 27, 2022, section 4.2.5, read from the authors' copy) add
that a withdrawal "may require the withdrawal and deletion from datasets derived from the original
data". A copy of the text on Zenodo would be one more derived dataset to chase.

The record holds, per admitted organization:

- every example's id (`org:change_id:path:patch_set:start`, as `build.py` writes it), with its
  window and its half in each registered partition;
- the corpus manifest, whose window hashes are taken over exactly those ids, and the build-rules
  version, so a rebuild can check that it reproduced the same corpus;
- no account pseudonyms, since a pseudonym links one person's comments across the corpus.

The code that rebuilds the corpus from the hosts is the software record (`v0.1.0`); a rebuild checks
itself against the listed ids through the manifest's window hashes. The grants in
`cli.REST_PERMITTED` are AJ's, not a reuser's: a clone lists Qt as permitted, so the code does not
stop a third party from fetching it. The record's description therefore says that rebuilding a host
whose robots.txt disallows its review UI (Qt, and AOSP if it enters) needs that host's own
permission.

What this settles:

- **Licence.** The record carries ids, counts and hashes, not host content, so one licence covers
  it: CC BY 4.0.
- **Withdrawn changes, in the release.** A change its host now answers 404 for does not rebuild,
  so it leaves every rebuilt copy without a purge. Whether the raw snapshots keep its metadata
  stays AJ's call (ROADMAP).
- **Takedown.** The contact is the address `docs/protocol.md` already gives. A removal drops the
  author's example ids from the next version.
- **Timing.** One record at Stage 2, all windows together, since the test ids stay sealed until
  then. Stage 1's availability statement cites the software record.
- **GitHub organizations.** Their ids wait on GitHub's answer, as their figures do.

### The planted quote-style rate excludes the registered one: δ is carried at 1.614 (2026-10-16)

`# research(2026-10)`. The runs of the 2026-10-15 plan, read once each by `planted_exchange.py`
(`planted-exchange-openstack-quotes1.0.json`, `-quotes0.5.json`):

| dose | runs | planted held-out examples | own minus sibling, summed s | summed exact match | rate (nats per token per exact refinement) | 95% |
|---|---|---|---|---|---|---|
| f = 1.0 | 10 | 486 | 151.74 | 94 | 1.614 | [1.479, 1.756] |
| f = 0.5 | 5 | 125 | 25.94 | 11 | 2.358 | [1.791, 4.620] |

No f = 1.0 resample moved exact match by nothing; one of the 10,000 at f = 0.5 did, below the 1%
past which no interval is read. The f = 1.0 interval excludes the registered rate 1.834, so the
rule applies as written: δ is carried at the planted rate, 0.01 × 1.614 = 0.0161 nats per token
in place of 0.0183, a change made after the development pilots were read and disclosed as one in
the Stage 1 design history. `likelihood_sesoi.py` now applies the rule itself and records both
rates (`likelihood-sesoi.json`: `rate_source` planted, `positive_control_rate` 1.8337, which
reproduces the registered value).

The dose check does not reproduce the rate: the f = 0.5 interval lies wholly above 1.756, and it
contains the registered rate 1.834 that the f = 1.0 interval excludes. It rests
on 11 exact refinements against the f = 1.0 reading's 94, and a ratio of sums whose denominator is
that small is skewed upward, which fits its long upper tail, but the check was registered to show
the rate does not depend on the dose and it does not show that. It is reported as a failed check,
not explained away: it says the rate at small differences between adapters, which is what δ
measures, may be higher than the f = 1.0 reading. A higher rate means a larger δ in s, so the
f = 1.0 rate is the smaller margin of the two. It is the stricter one for a bounded reading (a
reading bounded below it is bounded below the other) and for the check that detectable effects lie
below δ; for a meaningful reading, whose lower bound must clear δ, the smaller δ is the easier bar.

Every bound on δ is recomputed: the two development pilots on the registered metric
(`partition-pilot-{openstack,wikimedia}-likelihood.json`, rebuilt by their recorded inputs; at the
old SESOI they reproduce the committed files to 1e-12, Wikimedia's drift being the fp32 rescoring
of 2026-10-15), whose verdicts and `within_sesoi` readings do not change and whose sizing still
clamps K at 10; K coverage, which reads no SESOI and keeps K = 10 and K = 20; and the two full
simulations at those K, rerun at the new SESOI, whose results follow in this entry's PR. The
simulations K coverage reads besides those two (Wikimedia's at K = 10 and the null grid,
`-k12-null` to `-k40-null`) keep the 0.0183 they were run at; the rule reads only their null
false-positive rates, which do not depend on δ, so they are not rerun.

The two full simulations at the new δ (`partition-sensitivity-openstack-rp1.0-logprob_per_token.json`,
TIGRIS 293410, K = 10; `partition-sensitivity-wikimedia-rp1.0-logprob_per_token-k20.json`, TIGRIS
293411, K = 20; both pinned at 27eb4f3, the commit above before its rebase onto main, whose code
differs from the rebased commit only in files neither simulation imports; 1,000 trials and 4,000
null trials a point) reproduce
every detectable effect, null false-positive rate and bounded-null share of their 2026-10-10 runs
exactly, since none of them reads δ. The one reading δ moves is the share of null studies whose
interval lies inside ±δ, in nats per token:

| organization | spread point | sigma_run | detectable, 97.5% | detectable, 95% | null inside ±δ, 97.5% | null inside ±δ, 95% |
|---|---|---|---|---|---|---|
| OpenStack | pilot lower 90 | 0.0000 | 0.0102 to 0.0112 | 0.0094 to 0.0104 | 1 | 1 |
| OpenStack | pilot estimate | 0.0000 | 0.0102 to 0.0112 | 0.0094 to 0.0104 | 1 | 1 |
| OpenStack | sizing bound 90 | 0.0016 | 0.0103 to 0.0113 | 0.0094 to 0.0105 | 1 | 1 |
| OpenStack | pilot upper 99 | 0.0050 | 0.0118 to 0.0131 | 0.0110 to 0.0121 | 0.999 | 0.9995 |
| Wikimedia | pilot lower 90 | 0.0000 | 0.0037 to 0.0041 | 0.0034 to 0.0038 | 1 | 1 |
| Wikimedia | pilot estimate | 0.0037 | 0.0050 to 0.0054 | 0.0046 to 0.0050 | 1 | 1 |
| Wikimedia | sizing bound 90 | 0.0062 | 0.0067 to 0.0073 | 0.0062 to 0.0067 | 1 | 1 |
| Wikimedia | pilot upper 99 | 0.0085 | 0.0083 to 0.0091 | 0.0077 to 0.0084 | 1 | 1 |

Every detectable effect lies below δ = 0.0161 at every spread point, one to three cells and both
levels, so δ still serves as the equivalence margin. The share inside ±δ falls below 1 at one
point only, OpenStack's 99% upper spread (0.999 and 0.9995, from 1.0), which leaves the
2026-10-14 entry's statement that it is 1.0 everywhere true of Wikimedia and of OpenStack's other
three points.

### Qt's development pilot on its granted corpus: H1 supported on likelihood, K = 10 (2026-10-18)

`# research(2026-10)`. Qt's 22 development runs, the k-th on the k-th admissible partition at
training seed k and N = 1,850, each chained `partition_run` -> `decoder_check` ->
`likelihood_score` at the registered decoder (TIGRIS 298699 to 298764, pinned at faa8e8d), read
by `partition_pilot.py` in admissible order (`partition-pilot-qt-likelihood.json`,
`partition-pilot-qt-rp1.0.json`):

| metric | runs | estimate | 97.5% | verdict | 95% | verdict | changes (examples) | K sized |
|---|---|---|---|---|---|---|---|---|
| likelihood, nats per token (registered) | 22 | +0.0101 | [+0.0032, +0.0183] | supported | [+0.0042, +0.0172] | supported | 403 (800) | 10 |
| exact match (secondary) | 22 | +0.0028 | [-0.0089, +0.0141] | inconclusive | [-0.0076, +0.0127] | inconclusive | 403 (800) | 13 |

Every run's outcome-neutral battery was recorded and held, and the aggregation is reproducible.
"Supported" is read here without bounds. The K sized is the floor: the formula gives 1.25 runs and
`runs_needed` clamps it to 10. Qt's simulation, which sets its detectable effects and its K under
the coverage rule, and its planted check 5 runs are queued on TIGRIS and follow in their own PR. As
for the other organizations, the development window does not stand for the test window.

**Test window.** `window-report-qt-v3.json` reads the granted corpus; the committed
`window-report-qt.json` (2026-09-23) read the held corpus from before the grant and stays as that
record. `project-windows-qt-v3.json`: 2,951 training changes over 10 months, 0.968 captured,
304.7 a month; the development window predicted at 430 against 409 observed (+5.1%, inside the
15% tolerance, so the check holds); the test window projected at 3,589 changes over 12 months at
a 2027-01 fetch.

**A continuous simulation reads no placebo.** `partition_sensitivity.py` resamples the pilot's
runs on a continuous metric and read the placebo run only to check its decoder. `--placebo` is now
required only for exact match (still checked when given), so Qt needs no placebo run on its
granted corpus, and the committed Qt placebo, from the held corpus, is not read.

**Qt's generation runs are not committed.** Their `prediction` fields are model text, and a
prediction can repeat the example's review comment word for word, which the grant ("no review
text is published") and `docs/protocol.md` exclude. The likelihood rescorings, which carry ids and
scores only, are committed and are the runs the pilot reads; the generation runs stay on the
cluster and the collector machine, and `.gitignore` keeps them out of every clone, under a test
that no tracked Qt or Chromium result carries a prediction. The likelihood pilot reads their
batteries through `scored_from`, so rerun where they are not held it records each battery as not
recorded rather than refusing; the exact-match pilot lists them as its runs and cannot be rerun
from the repository at all. Whether the generation runs already committed for
OpenStack and Wikimedia keep their predictions is AJ's decision (ROADMAP).

### The GitHub route's digest restored; network-bound digests pinned (2026-10-18)

`# research(2026-10)`. A comment edit to `sphragis/corpus/github.py` in #107 (2026-10-08) moved
`GITHUB_RULES` from 56b5374b852d17d7, the digest every GitHub month records, to f89b7378b3675611,
so the loader on `main` refused all of Apache's, LLVM's and .NET's months as "fetched under other
GitHub route rules". The collector runs an older checkout and never saw it. `github.py` is
restored to its 6804898 bytes, which brings the digest back; the comment's reading of GitHub's
Acceptable Use Policies is the older one, and the 2026-10-08 entry above stays the current word.
The loader then reads every Apache, LLVM and .NET month. It is the second time the route's digest
moved under collected months (a code change in #101, restored in #102, was the first), so
`tests/unit/corpus/test_rule_pins.py` pins `BUILD_RULES` and `GITHUB_RULES` to the digests the
collected months record, and `FETCH_RULES` to the code the git route's first fetch will record; a
deliberate rules change updates its pin in the same commit as the rebuild it implies.
`RULES_VERSION` stays unpinned, since a label change is re-refined from disk.

### AOSP as H2's foreign source: the grant's reading, and the census fixed before any count is read (2026-10-18)

`# research(2026-10)`. By item 1 of the H2 plan (2026-10-14) H2's foreign source fell to AOSP when
V8's pool came up short of one matched draw (2026-10-16), unless Fuchsia grants first; it has not
answered. What was asked and answered, from the thread itself: the request of 2026-09-23, titled
"Research use of the Gerrit REST API (chromium-review, android-review)", asked to read
chromium-review over REST and to keep using the android-review data collected earlier; the
narrowed request of 2026-10-15 asked for about 2,000 merged changes with their inline comments
over git, from one client at no more than one request a second; Chrome Infra's answer of the same
day reads in full "There are no concerns with hitting Gerrit's REST API at such a rate." Asked on
2026-10-18 whether that answer extends to AOSP's pool, AJ answered that it does: it is read as a
rate, one client at no more than one request a second, for the pool item 4 of the H2 plan fixes.
The reading is recorded here as his, beside the words it rests on.

**In code.** `notedb.GIT_PERMITTED` opens android.googlesource.com as a written grant
(`grants.holds_grant`, so only on the collector that holds it) scoped to one ref,
`refs/tags/android-15.0.0_r1` (`AOSP_CENSUS_TAG`): `refused_by_permission`, which every network
command of the git route passes through, refuses `ls-remote`, object ids, change and branch refs,
and any fetch other than `Repo.fetch`'s own arguments around a depth-1 read, blob-less or not
(`--tags`, `--all`, a refspec on the command line, more history), and any refspec line that is
empty (git reads it as HEAD) or holds whitespace, so the NoteDb route itself stays closed and
reads no review record. The host is one client at a time machine-wide: the git route now takes
the REST route's host lock (`hosts.claim_host`, moved out of `cli`), and a failed request holds
every later process quiet for five minutes. Pacing is the git route's: one git operation at a
time, the next waiting out every HTTP request the last one made (`Pacer.charge`), so requests
average no more than one a second; the two or three requests of one fetch go back to back. The
written-grant check is one function for both routes (`grants.unheld`). The git route never asked for
a held grant before; it now does for every host, and since `notedb.py` is a `FETCH_RULES` source
its pin moves with this commit (no git-route month records the digest yet). android-review's
REST permission, scoped to the projects the census names and the window item 4 fixes, comes in
the commit that records the census, before any of its changes is listed.

**The census, fixed now** (`scripts/aosp_census.py`, before any tree is read):

1. *Projects.* Every `<project>` in `default.xml` at the tag, in `platform/manifest`. One whose
   revision or remote is not the manifest default's, or whose name could leave its scratch
   directory, is recorded and not read, and so is one the host holds no tag for; a manifest whose
   default revision is not the tag, or that includes, removes, extends or nests projects, is
   refused. Any other fetch failure stops the run, since the host may be refusing the client,
   and the next run asks that project again; no census is written that read no project, and a
   project the host sent blobs to is refused.
2. *Files.* Each project's tree at the tag, read by a depth-1, blob-less fetch (trees only, no
   file contents) paced at one request a second and ledgered per request
   (`datasets/logs/aosp-census/ledger.jsonl`). Symlinks and submodule entries are not files.
3. *Code file.* A file whose lowercased suffix a GitHub Linguist language of type `programming`
   lists, unless a language of another type lists that suffix as its own primary extension, or
   whose name Linguist lists as a programming language's filename (`code-files-linguist.json`,
   from `languages.yml` at Linguist v9.7.0, sha256 7c2bc5b5...). Linguist is what GitHub's own
   language statistics use, and its `type` is what keeps data, markup and prose out of them. Of
   the 60 suffixes both kinds list, the exception drops the 28 another type holds as primary:
   `.md` is Markdown's and not GCC's machine descriptions, `.sql` is SQL's; `.rs` stays code,
   since XML lists it but not first. 938 suffixes and 178 file names; every suffix in
   `CPP_SUFFIXES` is among them, which the script checks. A suffix of more than one dot (17 of
   them, `.h.in`, `.cmake.in`) is matched on the end of the file name, as Linguist matches it.
4. *C++-majority.* C++ files (`CPP_SUFFIXES`, the H2 estimand's definition, `.h` included and `.c`
   not) more than half a project's code files. A C project's headers therefore count toward C++,
   as they do in the estimand.
5. *Order.* Item 4's "NoteDb change count" is read as the merged changes created in the pool's
   window (2024-10-01 to 2025-03-26) that android-review's REST listing returns for the project.
   Item 4 was written when git was the only route considered; the count is now the population a
   fetch draws from, where a NoteDb ref count would rank projects by history outside the window
   and cost the host a listing of every change ref. Projects are taken in descending order of it,
   ties by name, until the built and deduplicated pool covers every matched draw.

**What the pool must cover.** `scripts/foreign_need.py` reads each of Qt's 40 admissible
partitions as `partition_run.sbatch` trains it (the placebo corpus at that seed, each half cut to
N = 1,850 at `rq1_pilot.py`'s split seed) and records, per half, the C++ and other examples of
its draw; the pool needs the largest of each over all 80 draws (`foreign-need-qt.json`). Each
rebuilt partition the 22 development runs trained on is checked against them: every half's
training and held-out counts must equal the run's recorded ones (`--runs`).

### H2's matched foreign arms join the partition runs (2026-10-18)

`# research(2026-10)`. Item 3 of the H2 plan (2026-10-14) in the runs, before any foreign pool
exists or any arm is trained. An H2 run is one H1 partition run with two arms added:
`scripts/foreign_arms.sbatch` reuses the halves' adapters from the run's decoder-checked
result (`decoder_check.sbatch`'s `-rp` output), trains one adapter per evaluated half on
`decomposition.matched_foreign_arms`' draw from the source's pool (`holdout.foreign_pool`: its
refined examples deduplicated as one corpus, refused if any row reaches the sealed window),
saves it beside the halves' adapters, and generates every arm again at the registered decoder
(`rq1-<partition>-foreign<source>-rp<rp>.json`). Each arm draws as many C++ examples as the
sibling half's training draw and the rest of N from the pool's other files
(`holdout.matched_foreign_draw`, seeded by the run's training seed and the sibling), and is
scored on its evaluated half alone (`walk`'s `foreign`), under the key
`decomposition.matched_clusters` reads. The halves' adapters are the H1 run's own, so the
sibling arm an H2 contrast reads is the one H1 read. Outcome-neutral test 4 checks each arm's
draw against its half's held-out set at the sibling's threshold, and test 3 each arm's training;
test 2 does not apply, since an arm is not its half's own adapter. `likelihood_score.sbatch`
with `FOREIGN_SOURCE` scores the arms on their half.

**The development read.** `partition_pilot.py --hypothesis H2 --foreign-source <source>` reads
Qt's H2 cell over its runs as H1's is read (`h1_over_partitions`, the crossed runs-by-changes
interval, K sized by `runs_needed`), on `partitions.h2_contrast`: each evaluated half's sibling
adapter against the arm matched to that sibling, on the half's C++ examples only. It refuses a
run that does not carry both arms for the source, any organization but Qt, the test window,
and the inputs only H1 has registered (`--replication`, `--without`, `--planted`,
`--sensitivity`). H2's bounds come from its own simulation, which reads this pilot and follows.

**Guards added after review.** A pool is read only inside its source's registered span
(`decomposition.FOREIGN_SPANS`: AOSP 2024-10-01 to before 2025-03-27, Chromium's V8 months, Fuchsia
over Qt's training window) and is identified by the digest of its example ids; an H2 cell's runs
must all record one pool, and an arm reused from a stored run only from that run's pool. A draw
that copies one of its half's held-out pairs verbatim is refused, as an own half's is; the pool's
deduplication against Qt is a step of its build, still to come with AOSP's pool. A K is read only for the cell it was sized for
(`partitions.pilot_sizing`'s `cell`), so H1's pilot or coverage artifact never sets H2's K. A
freshly trained adapter records its weights' digest, a reused one is refused when its weights
differ from the recorded ones, and a foreign arm is never trained over a saved one. The SESOI's
positive control reads only the OpenStack and Wikimedia runs that fixed it
(`likelihood_sesoi.CONTROL_ORGS`): Qt's runs, committed since, and any H2 run would otherwise move
a rate already used, and a test now checks the committed SESOI's 46 files are what it reads. A run
past K is held to the cell's floor of ten changes a half.

### The GitHub family frozen and split-checked: Apache and .NET qualify, LLVM and Grafana cannot (2026-10-18)

`# research(2026-10)`. Apache's, LLVM's, .NET's and Grafana's pilot, train and development windows
(2024-10 to 2025-10, all thirteen months collected) were deduplicated, split, frozen and verified on
2026-10-18 from `main`'s code with `github.py` at the bytes they were fetched under (#153), their
manifests copied to `datasets/gerrit-github/<org>/manifest.json` and the corpus backed up to the
cluster (`make backup-github`, every file compared by sha256: 436 identical). Each was then checked
as Qt was: the registered split against OpenStack's corpus v3 (`split-criteria-<org>.json`), its own
training size, recorded beside the registered N it trains at (`training-size-<org>.json`), and the
admissible list at N = 1,850 (`admissible-partitions-<org>.json`, or `-refused.json` for a search
that ended short).

| organization | projects per half | largest project's share of its half | suffix TV (ceiling) | split qualifies | own N | admissible at N = 1,850 |
|---|---|---|---|---|---|---|
| Apache | 243, 243 | 0.168, 0.099 | 0.140 (0.319) | yes | 13,800 | 40 of the first 41 seeds |
| LLVM | 16, 20 | 0.796, 0.310 | 0.164 (0.319) | no | 3,250 | 0 of the first 48 seeds |
| .NET | 51, 51 | 0.476, 0.302 | 0.277 (0.319) | yes | 2,450 | 40 of the first 45 seeds |
| Grafana | 53, 61 | 0.735, 0.222 | 0.336 (0.319) | no | 1,050 | 0 of the first 2,016 seeds |

By the registered rule (registered-decisions: "each a member only if its pilot, train and
development windows are frozen and its split meets the criteria at the registered N by
2026-11-20"), Apache and .NET are members and LLVM and Grafana are not. LLVM fails on the
largest-project criterion alone: its projects are its repositories and, in `llvm/llvm-project`, the
top-level directories (`github.py`, named 2026-10-01 and implemented in #82 on 2026-10-04, before any
split was read), and the `llvm`
directory holds 0.40 of LLVM's training examples. No admissible partition can exist: each project
goes to whichever half has fewer training examples so far, so the halves differ by at most the
largest project, the half holding `llvm` holds at most half the training examples plus half of
`llvm`'s, and `llvm` is then 0.57 or more of its half, above the 0.5 the criterion allows. The
search over the first 48 seeds bears it out, every seed failing that criterion
(`admissible-partitions-llvm-refused.json`; the full search to seed 2,000 was stopped, since the
bound holds for every seed). Grafana fails on size first: its two halves, each deduplicated as the
runner trains it, hold 1,675 and 1,685 training examples (the frozen window, deduplicated across the
organization, holds 3,359), fewer than the 3,700 two halves of N = 1,850 need, so no partition can
qualify; its registered split also fails the largest-project and language-mix
criteria (`grafana/grafana` holds 0.735 of its half), and the full search to seed 2,016 found none
(`admissible-partitions-grafana-refused.json`). `admissible_partitions.py` now writes a search that
ends short under a `-refused` name with every seed it checked, rather than exiting with nothing
written, so the refusal is a record and no reader can take a short list for an organization's own.
The definitions are not changed after the splits were read; LLVM and Grafana are reported as
checked and not qualifying, and the family is read over its two members.

### Planned before any H2 development contrast is read: how H2's cell is simulated (2026-10-18)

`# research(2026-10)`. Item 6 of the H2 plan (2026-10-14) gives H2's cell its own K and bounds
from its own development pilot and simulation. `partition_sensitivity.py` simulates a pilot read
by `partition_pilot.py --hypothesis H2` as it simulates H1's, with three differences fixed now:

1. *Contrast.* The pool averages each change's sibling-minus-matched-foreign outcome over the
   pilot's runs (`power.averaged_truth` with `h2_arms`), the arms `decomposition.matched_clusters`
   reads, and the change-by-run noise and shrinkage are measured on that contrast.
2. *Rows.* Only C++ examples (`is_cpp`) enter the pool, the population the cell is read on.
3. *Planned changes.* The cell reads a window's C++ examples, so the planned test size is the
   projected test changes times the share of the pilot's changes carrying a C++ example, from its
   first run's examples (`cpp_change_share`), rounded down.

Everything else is H1's: the admissible partitions pooled, K from the pilot's sizing or `--runs`
for the coverage rule's grid, the four calibration points, δ, and the levels the pilot was read
at. H2 is one cell, so its bound is read at one cell (`plan_cell`), on a continuous metric and
without a placebo; a plan of fewer than 20 C++ changes is refused, since the gate reads no half
of fewer than ten. The K coverage rule
(`partitions.coverage_runs`) now refuses a grid point simulated for another cell than its pilot's
(hypothesis and foreign source, `cells.cell_of`), so H1's grid never sizes H2's K, nor H2's H1's;
a K coverage artifact of H2's cell names it (`hypothesis`, `foreign_source`).
`partition_sensitivity.sbatch` with `FOREIGN_SOURCE` reads
`partition-pilot-<org>-foreign<source>-likelihood.json` and writes under a name of its own, so H1's
and H2's simulations never claim one result, and the script refuses a pilot of another cell than
the one named. `run_shift.py` reads the pilot's cell's contrast and refuses another cell's
simulation, and an H1 read takes no bounds simulated for H2.

### An outside review read: layout-only revisions become a registered sensitivity, and review concentration is reported (2026-10-18)

`# research(2026-10)`. AJ passed on a review of the study by another model (2026-10-16), with the
instruction to weigh it against current work and act on what holds up. A search on 2026-10-18
(identifiers checked through arXiv's export API and Crossref; papers intake, same date) read each
point. Two changed the study, here; one is a rival-map and related-work matter (papers intake);
two are for later (ROADMAP: preference learning, a larger checkpoint); and the rest were already
covered: the reviewer confound by the registered exposure moderation (2026-10-01), H2's language
match by the C++ population and the matched arm (2026-10-14), the GitHub family's heterogeneity
by its reading as a replication that binds no verdict (2026-10-04), and the unit of evidence, one
anchored comment and its hunk, which the Stage 1 report's scope already states (a sentence naming
edits across files and patch sets as outside it was drafted and cut for the six-page limit).

**Layout-only revisions, registered before any reading without them.** The review asked whether
what an adapter learns is what a formatter or linter would enforce. Review data is known to fix
mostly evolvability rather than function (Beller et al., MSR 2014; Mäntylä and Lassenius, TSE
2009), and no standard flag for a formatting-only revision was found: CodeReviewQA
(arXiv:2503.16167) filters by keywords in the comment. So the rule is this study's
(`sphragis/experiment/layout.py`), and it judges whitespace by the language's own tokens, as
structural diff tools compare code by its syntax rather than its lines: an example is layout-only
when its revision keeps every character of the hunk but whitespace and, read in place between the
hunk's unchanged lines (alone where neither version reads there), tokenizes the same; where the rule
cannot tell, the example is kept. Python is read by `tokenize`, with strings, f-string text and each
block's indentation compared exactly; C, C++, Java, Go, JavaScript, TypeScript, PHP, JSON, SQL and
QML by their Pygments tokens, strings and preprocessor lines exact, symbols a character at a time
with a space that keeps two from reading as one operator kept, and line breaks kept where one can
end a statement; a file whose whitespace can be structure or content (CSS, Scala, shell, Makefile,
YAML, reStructuredText, Markdown, a patch, text) is never layout-only, nor a hunk read in place with
a string left open to the end (it may sit inside a string opened before its context) or holding
markup. Corrected before this entry was committed, over two independent reviews: a first rule
(characters once whitespace was removed, Python by tokens without their spaces, indentation compared
by block within the hunk) marked string rewordings (an f-string's `{provider} : ` to `{provider}: `,
"can not" to "cannot"), statements moved into or out of a block, and a shell test that only runs
once a space is added (`[ -n "$HOST_NAME"]` to `[ -n "$HOST_NAME" ]`, in a patch) as layout; the
second review found CSS selectors (`.a .b` and `.a.b` lex alike), self-documenting f-string fields
(`{port_id = }` prints its spacing), strings inside C preprocessor lines and hunks inside a string
opened before their context read as layout. Each is now a test case the rule refuses; the second
review's cases occur in none of the development examples either rule listed, the first review's do.
Each cell is now also read without layout-only examples, a third registered sensitivity beside the
AI-assisted and backport-only ones (`cells.REGISTERED_SENSITIVITIES`, `sensitivity_ids.py`,
registered decisions "Readings beside the pass rule"), binding no verdict. On the development
windows, of the revisions that keep every character but whitespace, the listings drop 1 of
OpenStack's 22 (Python; of its other 9 Python revisions, 6 leave a string open read in place and 3
tokenize differently, an f-string reworded and two statements re-indented in rows without context;
12 are in files read as whitespace-sensitive) and 20 of Wikimedia's 36 (13 of 14 in PHP, 5 of 6 in
JavaScript, both in JSON; none of the 13 in whitespace-sensitive files, Scala's among them, nor its
one in Python), 1 of 515 and 20 of 747 examples (`sensitivity-ids-<org>-dev.json`, `whitespace_only`
by rule, regenerated from corpus v3; every other id they list is unchanged). Qt's listing waits on
its AI-trailer search, which Qt's test read needs anyway. The linters' other rules stay a ROADMAP
item.

**Review concentration, reported.** The review asked whether a house style is a few reviewers'
habits. `reviewer-overlap.json` now carries, beside exposure, how concentrated review is over each
organization's training examples in a half, an example credited to every reviewer of its change,
read as Hajari et al. read reviews per reviewer (arXiv:2312.17236): the Gini coefficient of
examples per reviewer is 0.68 on OpenStack (505 reviewers), 0.64 on Wikimedia (320) and 0.73 on
Qt (364), and the top tenth of reviewers are credited with 52%, 46% and 55% of the examples. Rerun
on corpus v3, every field the 2026-10-01 entry read reproduces exactly for OpenStack and Wikimedia,
and Qt's development examples share a sibling-half reviewer at 95% (754 of 791). Review is
concentrated enough that the exposure moderation registered on 2026-10-01 is the reading that
separates a reviewer's habit from the organization's; this adds no test.

### s split by token class on Qt: its development contrast is not vocabulary alone either (2026-10-18)

`# research(2026-10)`. The split of 2026-10-15 read on Qt's 22 development runs, at the pilot's
settings (`partition-pilot-qt-likelihood-split-<component>.json`, 95% crossed intervals; whole s
+0.0101 [+0.0042, +0.0172]). The parts add back to the whole within 1e-9:

| Part of s | Qt |
|---|---|
| identifier | +0.0045 [-0.0000, +0.0104] |
| other (not a name) | +0.0056 [+0.0019, +0.0093] |
| end token | +0.0001 [-0.0004, +0.0006] |
| changed by the revision | +0.0062 [+0.0023, +0.0104] |
| copied from the reviewed hunk | +0.0038 [-0.0003, +0.0097] |
| other and changed | +0.0044 [+0.0017, +0.0073] |

The part outside names carries 55% of Qt's contrast and its interval excludes zero, as do the
changed part and the other-and-changed part; the identifier part's lower bound sits just below
zero (-0.00005). Unlike OpenStack and Wikimedia, Qt's copied part is not near zero: +0.0038, its
interval just holding zero. Exploratory and development-window only, as on the other two.

The 2026-10-15 check, read again on all three organizations and now an option
(`partition_pilot.py --lexer-sure`, 2026-10-19): every example whose row in any arm a lexer may
have misread (error characters, or an identifier class that changes when each line is lexed
alone, `tokens.lexer_unsure`) leaves every arm of every run, and the reading is repeated
(`partition-pilot-<org>-likelihood[-split-<component>]-lexer-sure.json` at 2435fb0,
`prov/lexer-sure`, 95% crossed intervals, the table from `scripts/log_tables.py`):

| Part of s | OpenStack | Wikimedia | Qt |
|---|---|---|---|
| examples dropped | 11 of 501 | 20 of 711 | 70 of 800 |
| s on the same rows | +0.0233 [+0.0099, +0.0384] | +0.0056 [-0.0000, +0.0116] | +0.0116 [+0.0050, +0.0192] |
| identifier | +0.0126 [+0.0044, +0.0229] | +0.0011 [-0.0021, +0.0044] | +0.0051 [+0.0002, +0.0118] |
| other (not a name) | +0.0099 [+0.0008, +0.0206] | +0.0043 [-0.0003, +0.0095] | +0.0065 [+0.0025, +0.0106] |
| end token | +0.0008 [-0.0002, +0.0021] | +0.0002 [-0.0010, +0.0012] | +0.0001 [-0.0005, +0.0007] |
| changed by the revision | +0.0216 [+0.0094, +0.0357] | +0.0062 [+0.0015, +0.0111] | +0.0073 [+0.0030, +0.0117] |
| copied from the reviewed hunk | +0.0009 [-0.0025, +0.0037] | -0.0007 [-0.0030, +0.0015] | +0.0043 [-0.0003, +0.0108] |
| other and changed | +0.0093 [+0.0012, +0.0193] | +0.0045 [+0.0005, +0.0089] | +0.0051 [+0.0021, +0.0083] |

No part changes sign on any organization. On OpenStack and Wikimedia no part's interval changes
whether it holds zero, which the 2026-10-15 entry stated without an artifact. Qt loses far more
rows, and its identifier part's interval moves to exclude zero, [+0.0002, +0.0118]; the part
outside names carries 56% of s on the same rows. s itself involves no lexer, so its row is only
the parts' sum on the rows kept, a subset of each pilot rather than a check of it: on that subset
Wikimedia's 95% interval reaches just below zero (lower bound -0.00004).

### Qt's simulation at K = 10, its K under the coverage rule (15), and its planted check 5 (2026-10-18)

`# research(2026-10)`. `partition-sensitivity-qt-rp1.0-logprob_per_token.json` (TIGRIS 299502,
pinned at b41de03), `scripts/partition_sensitivity.py --metric logprob_per_token`, no placebo. The
pool is the pilot's 22 runs averaged per change and shrunk by 0.834; each simulated run adds the
change-by-run noise measured on the pilot (per example 0.1287, shared by a change 0.0240) and a run
shift calibrated to the spread point. 403 calibration changes, 3,589 planned, 1,000 trials and
4,000 null trials a point, δ = 0.0161. Detectable effect at one to three cells, in nats per token:

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0000 | 0.0046 to 0.0054 | 0.0043 to 0.0049 | 0.003 | 0.00725 |
| pilot estimate | 0.0017 | 0.0051 to 0.0058 | 0.0047 to 0.0053 | 0.0035 | 0.01 |
| sizing bound 90 | 0.0044 | 0.0073 to 0.0082 | 0.0067 to 0.0076 | 0.0135 | 0.02525 |
| pilot upper 99 | 0.0064 | 0.0095 to 0.0105 | 0.0088 to 0.0100 | 0.02 | 0.03275 |

Every detectable effect is below δ, and the simulated null reads bounded in at least 0.9495 of
trials at every point. As on Wikimedia, the null runs hot at K = 10 at the 90% sizing bound: 0.0135
against the nominal 0.0125 at 97.5%, and 0.02525 against 0.025 at 95%.

**K under the coverage rule** (2026-10-09). `partition-sensitivity-qt-rp1.0-logprob_per_token-k<K>-null.json`
(TIGRIS 299503 to 299508, pinned at b41de03), null only, 4,000 null trials per K, at the 90% sizing
bound; K = 10 is the full simulation above. K = 40 (299509) reached its time limit and wrote
nothing; the rule needs no K above the first that holds. `k-coverage-qt-likelihood.json`:

| K | null false positive, 97.5% | null false positive, 95% | within nominal |
|---|---|---|---|
| 10 | 0.0135 | 0.02525 | no |
| 12 | 0.012 | 0.02575 | no |
| 15 | 0.0105 | 0.01825 | yes |
| 20 | 0.0065 | 0.02025 | yes |
| 25 | 0.00775 | 0.01725 | yes |
| 30 | 0.00925 | 0.01925 | yes |
| 35 | 0.00875 | 0.01975 | yes |

The smallest K within nominal at both levels is 15, and the reproducibility K is 10, so **Qt's K is
15**. K = 12 holds at 97.5% and fails at 95% (0.02575). Qt's detectable effects at K = 15 are
simulated again (`RUNS=15`, TIGRIS 300725, pinned at 6bebf23) and follow in their own entry.

**Check 5 passes on Qt, 10 of 10.** Each half's own marker planted in half its refinements
(`PLANT=0.5`), ten runs on the first ten admissible partitions at N = 1,850, each chained
`partition_run` -> `decoder_check` -> `likelihood_score` (TIGRIS 299002 to 299031, pinned at
409e2da, an ancestor of b41de03 that differs from it in no code the chain runs, only in two of its
job scripts' comments), read by `neutral.planted_convention`: every
`likelihood-partition-qt-*-plant0.5-rp1.0.json` reads `pass` on both halves, with each half's own
adapter ahead of its sibling's by 0.36 to 0.56 nats per token. The likelihood reading detects a
convention learned at half rate on Qt as it did on OpenStack and Wikimedia.

### AOSP's census read, and android-review's REST scope (2026-10-19)

`# research(2026-10)`. The census fixed in the entry above ran at c2f19bf (#154) on this machine
under the git grant, 2026-10-19 01:03 to 04:29 UTC (`aosp-census.json`,
`datasets/logs/aosp-census/ledger.jsonl`). All 1,425 of the manifest's projects were read at
`android-15.0.0_r1`, none left unread, and 263 are C++-majority. 45 tree reads failed on their
first try, each after about 135 seconds, and were read on a retry (two on a third try); no read
was given up, so no five-minute quiet was set. The ledger's 1,473 git reads made 4,278 HTTP
requests, about three in 0.4 seconds a read, each read then charged a second a request
(`Pacer.charge`), so the run never averaged more than one request a second, as the 2026-10-18
entry sets the pace; over its 3 hours 26 minutes it averaged 0.35. The 263 are the scope's projects, prebuilt and kernel-header repositories among them, as
the code-file rule counts their headers; the order fixed above, not this list, decides which are
fetched.

**What the pool must cover, read.** `foreign_need.py` over Qt's 40 admissible partitions, each
rebuilt partition checked against the 22 development runs' training and held-out counts
(`foreign-need-qt.json`): a draw's C++ share runs from 0.499 to 0.707 over the 80 draws, so the
pool must hold at least 1,308 C++ examples (seed 58's `qt-b`) and 926 others (seed 71's `qt-a`),
after its build, refinement and deduplication.

**android-review's REST permission, scoped to the census.** `cli.REST_PERMITTED` opens
android-review.googlesource.com as a written grant under AJ's reading of Chrome Infra's answer,
one client at no more than one request a second, quiet five minutes after a 5xx, scoped
(`cli.GrantScope`) to the census's C++-majority projects (`census_projects`, read from
`aosp-census.json`, so no list is copied) and to changes created from 2024-10-01 to before
2025-03-27, with no read cap, since the answer sets a rate, not a count. AOSP's git host and its
review host are one client: both routes claim the same lock (`hosts.CLAIM_AS`).

**What a scoped fetch and build now do.** A scoped host answers no OR (`out_of_scope_listing`), so a
fetch of several projects lists each alone and merges them into the month's snapshot, refusing a
change listed twice; a month whose grant ends inside it (2025-03, to the 26th) is fetched and its
later-created changes dropped and counted (`created_after_grant`, `cli.grant_months` for fetch and
build alike); and the build and the comment-count probe both refuse a month holding a REST row of
a project the grant does not name or of a change created outside its window (`cli.outside_grant`),
since a change's comments and diffs are asked by number, which names neither (a snapshot held from
before the grant would otherwise reach past it). Corrected before this entry was committed: an
independent review found the probe asked by number with no scope check and the build checked the
project but not the creation date, and a second found `scripts/host_scoping.py` asking
chromium-review by number past V8's grant, the same gap a third time. So the guard is now in the
transport: a scoped host is asked about one change only once its caller has admitted it
(`cli.admit`, which checks the change against the grant), and a path that forgets fails closed.
`host_scoping.py` refuses a month outside its grant and admits only changes created inside it,
and `--month` and `--cutoff` are read as `YYYY-MM` and `YYYY-MM-DD` only, since the grant's dates
compare as strings. `scripts/pool_order.py` ranks the scoped
projects by their merged changes created inside the grant, from listing snapshots, ties by name,
with the commented changes beside each as feasibility; a month lists the changes last updated in
it, so a change updated after the grant's last month is in no listing.

### Qt's sensitivity listing: its AI-trailer search, its release branches read into the backport rule (2026-10-19)

`# research(2026-10)`. Qt's test read needs its development and test listings of the three
registered sensitivities (`cells.REGISTERED_SENSITIVITIES`), which needed two readings first.

**AI trailers.** `scripts/ai_trailers.py` ran over Qt's granted REST API on 2026-10-18 (three
`message:` searches at the granted 2 s, from the address Qt's administrators were given), by the
rules of the 2026-10-01 entry, bounded by `mergedbefore:` the test window's start
(`ai-trailers-qt.json`, apart from `ai-trailers.json` so OpenStack's and Wikimedia's searches stand
as read). The searches nominated no `Assisted-By`, 151 `Generated-By` and 3 `Co-Authored-By`
changes. One merged commit message carries a trailer naming a tool (a `Co-Authored-By` naming
Claude, in `qt-creator/qt-creator`), and it holds none of Qt's 1,147 pilot, 7,493 train or 809
development examples; none of the 151 carries a `Generated-By` trailer naming a tool or a
community script. Qt set no disclosure rule in these windows: a QUIP on AI-assisted
contributions was started on the development list in 2026-07 (Qt development list,
"AI-generated contributions to Qt", 2026-07-20), after them, so the flag reads voluntary
disclosure only, as on Wikimedia.

**Release branches.** The backport rule (`sphragis.corpus.backports`, registered 2026-10-02 as
changes "only on release, maintenance or deployment branches", for "the traceable route by which
code older than the checkpoint enters") named the branches as OpenStack and Wikimedia name them, and
none of Qt's: its listing would have held no backport whatever Qt's history. Qt's branch names, read
from its raw snapshots, are now in it: version lines (`6.8`, `6.8.1`, and Qt Creator's `15.0`),
`lts-` lines, Design Studio's `qds/4.7` and `qds-4.6`, and the Yocto releases Qt's layers keep
(every one from Dunfell on, so a later line reads too). `dev`, `master`, `qds/dev` and
`upstream-master` are development, as are the `N-based` lines Qt WebEngine's Chromium fork develops
on, whose examples are Qt's own patches (its few `[Backport]` picks of upstream fixes there, one
training example, are not read as backports); the eight changes on `N.N-tr` lines, whose role Qt
does not document, are left out. The version-line form also matches three version-named branches in
Wikimedia's corpus (`2024.1`, `0.2.49`, `2025.03`; 11 changes, none holding an example), and
`release_N` now needs a version and nothing after it (OpenStack's one such branch is
`release_1.0.0`).

**Merge-up projects.** Corrected before this listing was committed, over two independent reviews: a
first reading counted 157 Qt development backports, 154 of them Qt Creator's and Qbs's own changes.
Those projects land a change on the release line and merge the line up into master ("The minor
version branch is regularly merged up to Master", Qt Creator's submission policies,
wiki.qt.io/Submit-Policies, read 2026-10-19), so a change on a release branch alone is the original,
not a pick of one, and the registered purpose, older code entering, excludes it. Qt's modules
develop the other way: on `dev`, with a bot that picks a merged change to the release lines its
`Pick-to:` footer names (Qt development list, "Finishing the transition to the cherry-pick model",
2020-05). So the rule reads a project as merge-up when its development branch carries a merge of a
release branch, from the raw changes' merge subjects (`Merge branch 'X'`, and Qbs's `Merge X into
master`; `backports.merge_up_projects`): Qt Creator (99 such merges) with its telemetry plugin and
perfparser, Qbs (33), the installer framework and `qttranslations`, and none of OpenStack's or
Wikimedia's, whose merges run the other way, `master` into `deployment` or into a feature branch.
That set is registered as found (`backports.MERGE_UP`, registered decisions), so a merge in a later
window cannot move a test read. In a merge-up project a change on release branches alone is never
backport-only, and possibly one only when it sits on more than one line. Rerun over all three
organizations (`backport-share.json`, which records each organization's registered and found
merge-up projects), every OpenStack and Wikimedia count is unchanged; Qt's:

| | backport, no original in the corpus | possibly a backport |
|---|---|---|
| Qt pilot | 7 of 1,147 (0.6%) | 502 (43.8%) |
| Qt train | 4 of 7,493 (0.05%) | 3,079 (41.1%) |
| Qt dev | 3 of 809 (0.4%) | 300 (37.1%) |

The first column, the registered sensitivity's, is as small as OpenStack's and Wikimedia's (at most
1%); the second is three to seven times theirs (6.2% to 12.1%), as Qt's bot picks a fix to release
lines under its own Change-Id. The rule reads branches, so it is a bound, not a list of picks: Qt's
3 development backports are one qtbase change on `6.10` (680411, created 2025-09-29) that fixes a
class `dev` had removed two months earlier (664927), an original on the release line that the rule
cannot tell from a pick.

**Qt's development listing** (`sensitivity-ids-qt-dev.json`, from Qt's granted corpus): no
AI-assisted example, 3 of 809 backport-only, and 36 layout-only (30 of 30 in C++, 1 of 1 in Java, 5
of 5 in QML, 0 of 3 in `.ts` files, which in Qt are Linguist translations and hold markup; none of
the 14 in files the rule does not read; each of the 36 read is a re-wrap, a re-indent in a brace
language or a spacing fix). Its test listing is built after acceptance, with `ai_trailers.py
--through-test`.

### AOSP's pool, read over six months of listings, cannot cover every matched draw (2026-10-19)

`# research(2026-10)`. Under android-review's grant (#159), from a worktree at 8927f22 on this
machine, as the 2026-10-18 entry fixed the steps. The listings of the 263 census projects over the
grant's six months (2024-10 to 2025-03) ran 2026-10-19 02:00 to 02:42 and hold 12,499 merged changes
created inside the grant, 3,074 of them with an inline comment, ranked by item 4's count
(`pool-order-aosp.json`; `platform/packages/modules/Bluetooth` 1,745, `platform/external/perfetto`
1,565). The comment-count probe holds (none of the 300 zero-count changes asked carries a comment
and every control does; `comment-count-probe-aosp.json`), so the build read the commented changes
alone (`--fewer-requests`), 02:50 to 04:41, with no comment or diff error in any month (logs in
`datasets/logs/aosp-pool-2026-10-19/`). It gave 2,227 examples; refined and deduplicated as one
corpus, as the foreign arms read it (`holdout.foreign_pool`, 56 exact and 29 near duplicates
removed), the pool holds 2,039: 1,071 C++ and 968 others (`foreign-pool-coverage-aosp.json`).

What the pool must hold is 1,308 C++ examples and 926 others (`foreign-need-qt.json`). It holds the
others but not the C++: it covers 32 of the 80 draws and is 237 C++ examples short of the largest.
The order fixed above was read to its end, so no prefix of it covers, and the deduplication against
Qt's examples, which could only shrink the pool, was not run. By the 2026-10-14 entry a pool that
cannot cover a draw is refused, never trained smaller, so AOSP does not qualify as H2's source, as
Chromium's V8 pool did not (2026-10-16). By item 1 of the H2 plan Fuchsia is the one source left, if
its maintainers grant before the first H2 development contrast and its pool covers every draw; the
request of 2026-10-15 has no answer. Until a source qualifies `FOREIGN_SOURCE` stays unset, and by
the registered decisions, with no foreign source covering every matched draw H2 has no confirmatory
cell and H1 is the whole family, read at one-sided 0.025. The AOSP pool stays held, enters no
figure, and is reported as the source tried second.

### AOSP's later months listed, decided after the six-month pool was read (2026-10-19)

`# research(2026-10)`. Recorded before any example of the later months is read. The entry above was
committed at 05:01 EDT with the pool read over six months of listings. An independent check of it
then found what the 2026-10-18 entry had said in passing: a month lists the changes last updated in
it, so a change created inside the grant and last updated after 2025-03 was in no listing, and "read
across its whole grant" was not true. At 05:16 (1679f61) the scope's listings were extended through
the month before the sealed test window (`GrantScope.listed_through`, `cli.last_open_month()`:
2024-10 to 2025-10 by last update; a change updated on or after 2025-11-01 stays unlisted). The run
started at 05:34.

This is not a wider grant: the projects, the creation window (2024-10-01 to 2025-03-26) and the rate
are unchanged, and a fetch still keeps only changes created inside the window; it reads the rest of
the changes the grant already named. It is a reading decided after the six-month result was seen,
and is reported as such. If the pool covers every matched draw only with the later months, whether
it may be H2's confirmatory source is AJ's decision, recorded with his reason before any H2
development contrast; if it does not cover either way, the entry above stands.

Fixed now for the reading that follows: item 4's order is ranked again over the 13 listed months
(`pool_order.py`, superseding the six-month `pool-order-aosp.json`); the comment-count probe is
rerun over them (`comment-count-probe-aosp.json` superseded, the six-month one kept at
`prov/aosp-pool-6m`); the pool is cut at the shortest prefix of that order whose refined examples,
deduplicated as one corpus and against Qt like any organization's, cover the draws of all 40
admissible splits (the 2026-10-14 entry's item 3), each prefix deduplicated as built rather than the
whole pool once. Chromium's V8 pool is not listed again: its grant is about 2,000 changes, and at
its yield (659 examples from 1,700) the whole of it would give about 780, below one draw's N = 1,850
whatever its months.

**Read.** The 13 listed months hold 12,551 merged changes created inside the grant, 52 more than the
six; the probe holds again over them (`comment-count-probe-aosp.json`), and the build gives 2,251
examples. Refined and deduplicated, the pool holds 2,062 (1,078 C++, 984 others), and cleared of
copies of Qt's 9,449 unsealed examples, 2,056 (1,076 C++, 980 others;
`foreign-pool-coverage-aosp.json`, its `stop_rule`). That covers 34 of the 80 draws and none of the
40 partitions, and the whole order does not cover, so no prefix does: AOSP does not qualify with the
later months either, and the question this entry leaves to AJ does not arise.

### Fuchsia admitted as H2's foreign source; its scope and stop rule fixed before any of its data is read (2026-10-19)

`# research(2026-10)`. Chromium's V8 pool (2026-10-16) and AOSP's (entries above) cannot cover every
matched draw. AJ reads Chrome Infra's infra-dev answer of 2026-10-15 (no concerns with Gerrit's REST
API at one client and no more than one request a second, in a thread titled for chromium-review and
android-review) as covering fuchsia-review too (2026-10-19), as he read it for AOSP. By item 1 of
the H2 plan Fuchsia, second in its order, is then H2's source if its pool covers every matched draw.
Fuchsia's review data has not been read by this study. Fixed now, before any of it is:

1. *Host.* fuchsia-review.googlesource.com joins `REST_PERMITTED` as a written grant held on this
   machine: one client, one request a second, quiet five minutes after a 5xx. Its robots.txt is
   `Disallow: /` (read 2026-10-19), which the answer supersedes as for AOSP.
2. *Window.* Item 1(b)'s: Qt's training window, changes created 2024-11-01 to 2025-08-31
   (`FOREIGN_SPANS`), listed through the month before the sealed test window (2025-10) by last
   update, as AOSP's listings were in the end, so a change created in the window and updated later
   is read.
3. *Projects.* Item 1(b) restricts by months alone, so the scope is every code project the host
   lists (`/projects/?type=CODE`, active and read-only, its own meta projects aside), read once
   before any change is listed (`scripts/gerrit_projects.py`, `fuchsia-projects.json`).
4. *Order and stop.* AOSP's: projects ranked by the merged changes created in the window that the
   listings return (`pool_order.py`), ties by name, built in that order; the pool is the shortest
   prefix whose refined examples, deduplicated as one corpus and against Qt's unsealed examples,
   cover the draws of all 40 admissible partitions (`foreign_pool_coverage.py --order --against`).
   The comment-count probe gates `--fewer-requests`. If no prefix covers, Fuchsia does not qualify
   and H2 has no confirmatory cell (registered decisions).
5. *Guards.* The project list is read once (an existing artifact is refused without `--overwrite`)
   and refused if empty, truncated (`_more_projects`) or naming a project a `project:` query could
   misread (`cli.rest_project_name`); a scoped host answers only the requests the client builds for
   it (`cli.out_of_scope_request`), so the list is asked only of a scope defined by it.

### Qt's detectable effects at K = 15 (2026-10-19)

`# research(2026-10)`. `partition-sensitivity-qt-rp1.0-logprob_per_token-k15.json` (TIGRIS 300725,
pinned at 6bebf23), `scripts/partition_sensitivity.py --metric logprob_per_token --runs 15`, no
placebo: the K = 10 simulation's pool, change-by-run noise and shrinkage (0.834), 403 calibration
and 3,589 planned changes, 1,000 trials and 4,000 null trials a point, δ = 0.0161. Detectable effect
at one to three cells, in nats per token:

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0000 | 0.0043 to 0.0051 | 0.0040 to 0.0048 | 0.00375 | 0.0095 |
| pilot estimate | 0.0016 | 0.0046 to 0.0052 | 0.0042 to 0.0049 | 0.00375 | 0.01225 |
| sizing bound 90 | 0.0044 | 0.0064 to 0.0071 | 0.0060 to 0.0066 | 0.0105 | 0.01825 |
| pilot upper 99 | 0.0064 | 0.0080 to 0.0088 | 0.0073 to 0.0082 | 0.01425 | 0.025 |

Every detectable effect is below δ, and the simulated null reads bounded in at least 0.95325 of
trials at every point. At the 90% sizing bound, the point the coverage rule reads, the null holds
nominal at both levels (0.0105 against 0.0125 at 97.5%, 0.01825 against 0.025 at 95%), the same
draw as the null-only K = 15 run (seed 43, identical rates at every point), not a second check;
at the pilot's upper 99% point it reaches 0.025 at 95%, the nominal rate. Fifteen runs narrow the
sizing-bound effect from 0.0073 to 0.0082 at K = 10 to 0.0064 to 0.0071. The test read at K = 15
takes Qt's cell bounds from this simulation (`cells.sensitivity_bounds`; a record at another K is
refused).

### Fuchsia's months listed whole; its host refuses a project list (2026-10-19)

`# research(2026-10)`. fuchsia-review answered the one `/projects/?type=CODE` request (2026-10-19,
through the granted transport, nothing written) with 405, Method Not Allowed. Gerrit documents that
endpoint for anonymous GET
(https://gerrit-review.googlesource.com/Documentation/rest-api-projects.html), so the googlesource
front end does not serve it; the git host's machine-readable repository index is disallowed by its
robots.txt (`/?format=TEXT`, `/?format=JSON`, read 2026-10-19), so it is not read. Item 3 of the
registration above named the project list as the means, and the scope it fixed is every code project
in Qt's training months. Fixed now, still before any change is read:

1. *Scope.* `GrantScope.every_project`: every project the host shows an anonymous reader, its own
   `All-Projects` and `All-Users` aside (`cli.HOST_PROJECTS`, which hold access rules and accounts,
   never code). A month is listed whole, `status:merged after:<month> before:<next month>`, with no
   project named; the transport's allowlist admits that form only for such a scope and only for a
   month the grant covers (`cli.out_of_scope_listing`), and under such a scope refuses any listing
   that names a project, since a name can be Gerrit syntax (`project:{x}OR{y}` reads as an OR of
   two brace phrases, Gerrit's `Query.g`,
   https://github.com/GerritCodeReview/gerrit/blob/master/antlr3/com/google/gerrit/index/query/Query.g).
   On every scoped host it now also refuses a day or probe time that is not a calendar date
   (`cli.month_listing`): Gerrit parses dates leniently, so `before:2025-10-99` would read into
   the sealed test window (`JavaSqlTimestampHelper`,
   https://github.com/GerritCodeReview/gerrit/blob/master/java/com/google/gerrit/json/JavaSqlTimestampHelper.java).
   No such request was ever sent; the client builds neither form. A month the host would truncate
   (10,000 results) is refused, never kept short (`gerrit.fetch_changes`); were one refused, the
   listing that replaces it is registered here before that month's changes are read.
2. *Rows.* A fetched month keeps only changes created in the grant, of a covered project and on a
   named branch outside `refs/meta/` (`cli.covers_change`); the rest are read with the listing,
   dropped before anything is written and counted as `not_code_changes`, recorded for every month.
   Admission, the build and `pool_order.py` read coverage through that one rule, the build's grant
   check with its own reason for a branch that holds no code. `refs/meta/config` holds a project's
   access rules and is the only branch of a permissions-only project, which is what `type=CODE`
   would have left out ("projects created with the `--permissions-only` flag",
   https://gerrit-review.googlesource.com/Documentation/cmd-ls-projects.html), so no such project
   is ranked; the other `refs/meta/` refs (dashboards) hold no code either. Hosts read by project
   or without a scope are unchanged: Qt's REST listings, read without one, do hold
   `refs/meta/config` changes, and none of its examples comes from one (checked 2026-10-19 against
   `datasets/gerrit-granted/qt`, raw listings by change number against its examples).
3. *Order and stop.* Unchanged: projects ranked by the merged changes created in the window that the
   listings return, ties by name, and the shortest prefix that covers all 40 partitions. A project
   the listings never return has no change to rank and no example to add. `pool_order.py` reads
   each snapshot's recorded listing through the same parser and refuses one that is not that
   month's.
4. `scripts/gerrit_projects.py` and its artifact are withdrawn; nothing else asks a host for its
   project list.

### Model text withheld from published results; keyed digests in its place (2026-10-19)

`# research(2026-10)`. The protocol says no review text is published (`docs/protocol.md`), yet the
committed generation runs carried the model's `prediction`, which repeats its example's review
comment word for word when the model copies it (ROADMAP, "predictions in published generation runs",
2026-10-18). AJ asked for the researched recommendation (2026-10-19). Decided and done:

1. *Scope.* Model text whose prompt held review comments, or which summarizes them: generation rows'
   `prediction` (every results file), the determinism checks' `passes`, and the review
   distillations' `map_lists`, `rules`, `file` and `reduce_answer`
   (`sphragis.measure.withhold.ALWAYS` and `IN_DISTILLATION`), found by an object's shape and not
   its file's name. Left in place, because their prompts held no review text: the contamination
   battery's completions of code and the rules read from organizations' written guides. The bot
   audits (`data-audit-*.json`) listed short real review comments as `candidate_unregistered_bots`
   text; `scripts/data_audit.py` now writes their change counts only and prints the texts, and the
   three artifacts lost the field in place. The AOSP audit entry described two of them by kind
   with their counts, which the artifacts still hold; it no longer quotes them.
2. *Digest.* Each text becomes HMAC-SHA256 under a 256-bit key held off the repository
   (`SPHRAGIS_PREDICTION_KEY`), in a field named `<field>_hmac`. Anyone can compare digests, so equal
   texts show as equal across runs, fields and files; the key is needed only to test a guessed text
   against one. The key protects only text that was never committed: this key is burned for any
   later publication, because the texts sit in history beside its digests at the same paths and row
   order (`BURNED_KEY_IDS`; `load_key` refuses it), and the next published result is digested under
   a new key. A plain SHA-256 was the first recommendation and is not
   enough: the comments are public on their hosts, so anyone could hash each one and match the
   digests, the dictionary case of EDPB Guidelines 01/2025 on pseudonymisation (fn. 23; keyed
   one-way functions, paras 88-90). The key length and its single use follow NIST SP 800-224 (ipd),
   R2 and R6. Masking only the overlapping spans was passed over: a paraphrase leaks past a span
   match. So was a slow password-hashing function as the building block, which the guidelines advise
   where hash functions are used (para. 89): the dictionary here is the hosts' public comments,
   small enough to hash through even at a slow function's cost once the key is known, so the
   protection is the key's secrecy (para. 90).
3. *Where the texts are.* The full texts stay in the cluster's results root and in an archive of the
   files as they were at d3363d5 (`full-text/datasets-results-d3363d5.tar.gz` beside the cluster's
   results; SHA-256
   `a68611f66d704a7da008febd9ce9ee9060cb2712e8155e0b029a0b2505bc19f7`), for release under a
   data-use agreement. `decoder_read` and
   `determinism_check --compare` compare the digests of two copies made under one key id, and
   refuse one published and one plain copy, or two key ids; the digested files give the same
   `decoder-penalty.json` and the same determinism tables (2026-09-18, 2026-10-08) as the full texts.
   The readers that need text (`decoding_check`, `retrieval_comparator`'s rules) refuse a published
   copy (`require_text`).
4. *History.* Every commit from 96695eb (2026-09-20) up to the one this change merges onto still
   carries the texts, and stays:
   rewriting pushed history does not reach clones, forks or caches (GitHub, "Removing sensitive data
   from a repository") and would break the provenance tags; the comments they can repeat are public
   on OpenStack's, Wikimedia's and Qt's hosts. The data-availability statement names the range.
   Stage 1 is not yet submitted, so this is a change to the plan, not a deviation from an accepted
   protocol; ICSE 2027's open-science policy allows withholding on privacy grounds with a statement.
5. *Done.* `scripts/withhold_text.py` rewrote the tracked results in place; `withheld-text.json`
   records the files, fields, counts and key id. `tests/unit/test_published_review_text.py` refuses
   any tracked `.json` or `.jsonl` file, anywhere in the repo, that still carries such text, holds a
   `*_hmac` value that is not a 64-digit hex digest, or lists bot-audit comments; it refuses a
   Qt or Chromium generation run, plain or digested, outside the 13 files committed before the
   rule, and trips on each shape a run is published in. (Amended 2026-10-19: 20 files, every
   written-grant host; see "The published-text guard reads a granted host from its content".)

Sources:

- EDPB Guidelines 01/2025 on pseudonymisation:
  https://www.edpb.europa.eu/system/files/2025-01/edpb_guidelines_202501_pseudonymisation_en.pdf
- NIST SP 800-224 (ipd), HMAC: https://csrc.nist.gov/pubs/sp/800/224/ipd
- GitHub, removing sensitive data:
  https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository
- ICSE 2027 open-science policy:
  https://conf.researchr.org/track/icse-2027/icse-2027-icse-2027-open-science-policies

### GitHub's family enters results under its research clause (2026-10-19)

`# research(2026-10)`. The 2026-10-08 entry kept the GitHub organizations out of every published
figure until GitHub answered a request for written confirmation that its Acceptable Use Policies
cover research on public pull-request review threads. AJ sent it on 2026-10-10 to GitHub's privacy
team ("Research use of public pull-request review comments"); the one reply is that inbox's
automatic one, which routes data-subject, account and takedown requests and answers no research
question. AJ decided on 2026-10-19 that the study does not wait on it: the hold was the study's own,
stricter than GitHub's stated terms and than the field's practice.

1. *The terms.* The Acceptable Use Policies, section 7 (read 2026-10-19): "Researchers may use public,
   non-personal information from the Service for research purposes, only if any publications
   resulting from that research are open access", whether "scraped, collected through our API, or
   obtained otherwise". Section 8 adds duties for personal information, not a permission step: use
   it only "for the purpose for which that User has authorized it", and comply with the Privacy
   Statement.
2. *What the study meets.* Every publication has an open-access copy (arXiv, and OSF for the
   registration); accounts, addresses and @-mentions are pseudonymised at ingestion; no review text
   is published, and model output that could repeat one is released only as a keyed digest
   (2026-10-19); an author's reviews are removed on request.
3. *The field.* GitHub pull requests and their reviews are standard material for mining studies
   (SmartSHARK's mining-challenge dataset ships them, arXiv 2102.11540), and the ethics guidance the
   study follows asks for pseudonymisation and an ethics section, not a platform's sign-off (Gold and
   Krinke, EMSE 27, 2022, entry of 2026-10-08).
4. *What changes.* The family is read as registered, a separate replication at its own fixed level
   with its members fixed at the Stage 1 freeze (`REPLICATION_MEMBERS`; Apache and .NET qualify,
   2026-10-18), and now enters published figures. The removal-on-request script becomes required
   before any release that carries GitHub data (ROADMAP). A refusal from GitHub, should one come, is
   met by deleting what was collected.

Sources:

- GitHub Acceptable Use Policies:
  https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies
- SmartSHARK mining-challenge data: https://arxiv.org/abs/2102.11540
- Gold and Krinke, ethics in mining software repositories: https://doi.org/10.1007/s10664-021-10057-7

### Qt's simulations reproduced at later code (2026-10-19)

`# research(2026-10)`. Qt's simulations ran at 6bebf23 and b41de03, before #154 to #162 changed
`partition_sensitivity.py`, `cells.py` and `partitions.py` for H2. `partition_sensitivity.py` was run
at 6bebf23 and at 27f5454 on Qt's pilot with the job's smoke settings (20 trials, 40 null trials, 4
calibration trials, K = 15, seed 43): every field the two outputs share is identical, and the later
one only adds `hypothesis`, `foreign_source` and `cpp_change_share`. The H1 path the simulations
took is unchanged, so their artifacts stand for the code on `main`; the one later change on that
path, `pilot_sizing`'s refusal of a lexer-sure reading (#163), is not reached by these inputs.

### Chromium re-read as a rate grant: its pool registered again, every code project, before any of it is read (2026-10-19)

`# research(2026-10)`. Chrome Infra's answer of 2026-10-15 reads in full "There are no concerns with
hitting Gerrit's REST API at such a rate." The "about 2,000 merged changes" were the study's own
narrowed request, and the 2026-10-16 pool rule wrote them into the grant: its read cap (item 4,
`--read-cap 170`), v8/v8 alone because "chromium/src is outside the grant's scale and the cap"
(item 2), and "not widened past the grant" (item 5). AJ reads the answer as a rate, one client at no
more than one request a second, as he read it for AOSP (2026-10-18) and Fuchsia (2026-10-19), and
decided on 2026-10-19 that the cap was self-imposed. V8's pool came up short under that cap
(2026-10-16), and read uncapped it would still be short of the others a draw needs (an audit of the
raw listings, 2026-10-19: about 155 other examples against 926).

Item 1 of the H2 plan names H2's source as the first of Chromium, Fuchsia and AOSP, "in that order
whatever order they answer in", whose host is admitted for this use when the first H2 development
contrast is read and whose pool covers every matched draw. No H2 development contrast has been read
(`FOREIGN_SOURCE` is unset), and a pool's size is not an H2 outcome, so Chromium is read again first.
This replaces items 2, 4 and 5 of the 2026-10-16 pool rule; it is a change made after V8's and
AOSP's pools were read and before Fuchsia's coverage is, and the Stage 1 report states it so. Fixed
now, before any chromium-review change past V8's is read:

1. *Scope.* Item 1(b)'s, as for Fuchsia: changes created in Qt's training window (2024-11-01 to
   2025-08-31), listed through the month before the sealed test window (2025-10) by last update,
   every code project the host shows an anonymous reader (`GrantScope.every_project`: its own
   projects and `refs/meta/` changes aside), no read cap.
2. *Listing.* A chromium-review month holds more merged changes than the 10,000 the host serves for
   one query (chromium/src alone, about 18,500), so each month is listed in consecutive two-day
   ranges (`GrantScope.listing_days`), each refused rather than kept short if the host would truncate
   it. A range so refused is listed again as two halves, down to one day, decided here.
3. *Order.* The ranking listings name no project; projects are ranked by the merged changes created
   in the window that they return, ties by name (`pool_order.py`), as for AOSP and Fuchsia.
4. *Pool and stop.* The pool is built in that order: each project of the prefix is listed again by
   name over the same ranges into the pool's own root, built, refined and deduplicated as one corpus
   and against Qt's unsealed examples, and the pool is the shortest prefix that covers the draws of
   all 40 admissible partitions (`foreign_pool_coverage.py --order --against`). The comment-count
   probe, on the pool's root, gates `--fewer-requests`; if it does not hold, every listed change of
   the prefix is read. If no prefix covers, Chromium does not qualify and the source is the next of
   Fuchsia and AOSP whose pool covers.
5. *Pace.* One client, one request a second, five minutes quiet after a 5xx. Chrome Infra's answer
   is read as that rate for chromium-review, android-review and fuchsia-review together, so no two
   of them are read at once: Chromium's listings start after Fuchsia's build ends. The code holds
   all three, and AOSP's git host, to one client (`hosts.CLAIM_AS`): a claim on any of them takes
   the shared lock and each host's own (`hosts.lock_names`), which code from before the shared
   claim locks, so a second process, old or new, is refused and a 5xx pause either writes is read
   by both; one process's transport paces them as one host (`hosts.claim_name`).
6. *Names.* Under a scope of every project a listing may name a project only if the name reads as
   itself in Gerrit's query grammar (`cli.rest_project_name`, no Gerrit keyword); a brace phrase or
   any other syntax is refused, as on 2026-10-19. This replaces the refusal of any listing that
   names a project in the entry "Fuchsia's months listed whole" (2026-10-19), for both scopes of
   every project, Chromium's and Fuchsia's: `--project` and the transport now admit a name that
   reads as itself.

### The published-text guard reads a granted host from its content (2026-10-19)

The guard of "Model text withheld from published results" (item 5) knew a Qt or Chromium run by its
file name only. Read by content, the tree holds seven more Qt runs of the 13 exceptions' class:
`rq1-pilot.json`, `rq1-pilot-equalized.json`, `rq1-pilot-fp32-pilot.json` and `rq1-windows.json`
(96695eb, 2026-09-20), and `rq1-windows-r256.json`, `rq1-windows-s2-r256.json` and
`rq1-windows-s3-r256.json` (2026-09-22). Each was committed from Qt's records held before its grant
(2026-10-15), its predictions published as digests, and `scripts/rq1.sbatch` names a run without
its org. They join the exceptions: 20 files, and nothing else in the tree is flagged.

1. *Hosts.* The rule covers every host the registry opens by written grant (`cli.REST_PERMITTED`,
   `notedb.GIT_PERMITTED`): Qt, Chromium, AOSP and Fuchsia. AOSP and Fuchsia are read under Chrome Infra's answer to
   Chromium's request, which promised that no review text is published. The set is read from the
   registry (`withhold.granted_orgs`), not listed by hand.
2. *Detection.* A file is a granted host's if any part of its path names a granted org or a name
   the registry's hosts give it (any case, or glued after `foreign`), if it holds one's example id
   (`{org}:I...`) or host name, or if it names one as a key, as an `org:` prefix, or in a field
   naming an organization (`org`, `foreign`, `source`, `against` and the like). Outside the
   exceptions such a file may not carry model text, a digest of it, or a plain hash of a text the
   study generated (`rules_files`, `fingerprint`, `base_marks`); the provenance hash of a raw
   snapshot (`raw_digest`) stays. The guard and `scripts/withhold_text.py` apply one set of
   refusals (`withhold.refusals`), and the script checks every input before it writes any output.
3. *Exceptions.* Each is pinned to its git blob, so a changed file at an exception's path, or its
   name elsewhere, is refused.
4. *Shapes.* Every tracked file is classified: JSON, known by name in any case (compressed or not,
   `.partial` and `.part` sidecars included) or by content, is read; any other suffix must be one
   the tree holds; an unknown suffix fails. Keys are read as text: under a withheld or digested
   field a key is an example id, a pass label or an id the document lists (or, under a digested
   field, a digest), and any other key is
   text, which `withhold` refuses rather than digests; a key holding whitespace is one of the
   labels its producing script writes. A string of three words or more anywhere under an object
   carrying an example id is model text, unless it is a lexer's name, the row's own path, or the
   contamination battery's code on a host without a written grant. A guide is exempt only in a
   written guide's full shape. `.gitattributes` keeps the pinned files' bytes as committed.
5. *Ignore.* The families the generation jobs write (`scripts/*.sbatch` that run the model, read
   from their templates) are gitignored for the four hosts, sidecars included: those named for a
   host, the foreign arms (`-foreign<org>`), and `rq1.sbatch`'s two families, which always include
   Qt. Runs whose name does not carry the host (`projects-*`, `determinism-*`,
   `retrieval-foreign-<target>` and others) are refused by their content.

The plain hashes of distilled rules text on the other hosts are a follow-up (#175).

### Plain hashes of generated text keyed for publication (2026-10-19)

Three fields hash a text the study generated: `rules_files`, the distilled or written rules each
rules arm read; `fingerprint`, each row's prompt, which rules arms build from those rules; and
`base_marks`, the prompts the base arm must match. They held plain SHA-256 on every host. A plain
hash of a text one can rebuild is matched by recomputing it, the dictionary case of "Model text
withheld from published results" (item 2). The granted hosts' files already refuse them (previous
entry, item 2). This rule covers every published result, from the next one on.

1. *Producers.* The jobs keep the plain hashes: the cluster resumes a run by `fingerprint` and
   holds no key.
2. *Publication.* `withhold` (and so `scripts/withhold_text.py`) writes each as `<field>_hmac`,
   HMAC-SHA256 of the plain hash's hex under `SPHRAGIS_PREDICTION_KEY`, in the same shape. Equal
   prompts or rules show as equal under one key; testing a guessed text takes the key. A value
   that is not a plain hash is refused, not digested. `scripts/retrieval_read.py` compares a base
   arm's prompts with the rules job's `base_marks` as each job keyed them (`withheld_text.fields`):
   both keyed under one key id, or both plain, published or not; it refuses a keyed job paired
   with a plain one, as `determinism_check --compare` does. The committed rules readings, whose
   inputs are pinned, still read.
3. *Files before the rule.* 120 tracked files carry plain hashes: OpenStack's and Wikimedia's
   retrieval and rules runs under `datasets/results/` (60 each). Their hashes are in history,
   which stays (item 4 of "Model text withheld"), and keying them now would tie the new key to
   texts whose plain hashes are public, the reason the first key was burned. They are pinned by
   git blob like the 20 of the previous entry, and `withhold_text.py --in-place` leaves them as
   they are. Old entries kept in their scheme beside keyed new ones, each marked by it, is the
   migration of TYPO3 nr-vault's ADR-023 from plain SHA-256 to HMAC-SHA256.
4. *Guard.* `tests/unit/test_published_review_text.py` reads content, not field names: outside
   the pinned set, a string value that is a 64-digit hex hash, in any tracked file read as JSON
   on any host, is refused unless it is a `_hmac` digest or sits where `withhold.ALLOWED_HASHES`
   lists it, by field and parent: hashes of public or local artifacts (adapters, code files,
   manifests, raw snapshots, pipelines), each entry justified by a tracked file or by the script
   that writes it. A hash at any other place fails until listed. A pinned file whose blob
   changed is refused, and the guard and `withhold` refuse the same values.
5. *Key.* The next published result is digested under key id `299aa664286ac190`;
   `659eedab9a778439` stays burned (`BURNED_KEY_IDS`).

Sources:

- EDPB Guidelines 01/2025 on pseudonymisation (as above).
- TYPO3 nr-vault, ADR-023 "Audit hash chain HMAC consideration":
  https://docs.typo3.org/p/netresearch/nr-vault/0.15/en-us/Developer/Adr/ADR-023-AuditHashChainHmac.html

### Fuchsia's pool covers every matched draw with its first project (2026-10-20)

`# research(2026-10)`. Under fuchsia-review's grant, from the worktree pinned at #164 (4629b94), in
the steps the 2026-10-19 entries fixed. The listings, 2024-11 to 2025-10 by last update, of changes
created in Qt's training window (2024-11-01 to 2025-08-31) ran 2026-10-19 13:50 to 14:15 and hold
37,811 merged changes over 71 projects, 8,315 of them with an inline comment, none on a branch that
holds no code (`pool-order-fuchsia.json`; `fuchsia` 16,223, `sdk-samples/drivers` 3,733). The
comment-count probe does not hold: none of the 300 zero-count changes asked carries a comment, but
control 1169080 returned none (`comment-count-probe-fuchsia.json`), so the registered rule refuses
`--fewer-requests` and the build read every listed change, one request a second, 2026-10-19 14:23
to 2026-10-20 09:59, then refine and dedup to 10:02. WSL stopped at 07:56 (the user units'
journal) with 11 of the 12 months closed; the build was restarted at 09:54, skipped the closed
months by their records, and built 2025-10 (logs in `datasets/logs/fuchsia-pool-2026-10-19/`:
`status.log` with both starts, `build.log` with the skips). It gave 6,501 examples; refinement kept
6,102 (399 suggested edits removed) and deduplication as one corpus 5,890 (149 exact and 63 near
duplicates removed): 1,380 C++ and 4,510 others (`foreign-pool-coverage-fuchsia.json`).

The largest matched draw needs 1,308 C++ examples and 926 others (`foreign-need-qt.json`). By the
stop rule, cleared of copies of Qt's 9,449 unsealed examples, the whole order holds 5,886 (1,379
C++), and its shortest covering prefix is the first project alone, `fuchsia`: 5,552 examples,
1,348 C++ and 4,204 others, which covers all 80 draws and all 40 partitions (`stop_rule`, with that
prefix pool's own digest; coverage run at 21e8bf8 on the committed order, sha256 664455f1). Ranked
again at this entry's code, the order is unchanged.

So Fuchsia qualifies as H2's source. Item 1 of the H2 plan takes the first of Chromium, Fuchsia
and AOSP whose pool covers when the first H2 development contrast is read, and Chromium, ahead of
Fuchsia, is being read under its re-registration (2026-10-19), its ranking listings started at
10:02. No H2 development contrast is read until Chromium's coverage is: if its pool covers, it is
the source; if not, Fuchsia is, and the commit that says which sets `FOREIGN_SOURCE`. The C++
margin over the largest draw is 40 examples, recorded as the pool's tightest constraint.

### Checkpoint dates from the weights' upload commits, and a contamination disclosure (2026-10-20)

`# research(2026-10)`. The 2026-10-01 sweep left two items under "Pin the checkpoint revisions":
cite each checkpoint's weight upload as its date, and adopt a contamination disclosure table
(arXiv:2608.29463). The Hub's tree API, asked at each pinned revision (2026-10-20,
`/api/models/<repo>/tree/<revision>?expand=true`), names the commit that last wrote every
`.safetensors` file; one commit wrote all of each checkpoint's weights:

| Checkpoint (role) | Pinned revision | Weights written by | On |
| --- | --- | --- | --- |
| Qwen2.5-Coder-7B-Instruct (evaluated) | c03e6d3 | 6ab006b7202ec68b6df47693b5c3003998dc3124 | 2024-09-17 |
| Qwen2.5-Coder-7B (membership scores) | 0396a76 | 921a10c41e41816ad13dea9f8e7a68a2e7d59acf | 2024-09-16 |
| Qwen2.5-Coder-1.5B-Instruct (development) | 2e1fd39 | e3b23484d3a9a85090a66068cd8396cc015c3637 | 2024-09-18 |
| Qwen3.6-27B (rules distiller) | 6a9e13b | 1b559cf7215ebe67ff10758e14f6293ba883223b | 2026-04-22 |
| Qwen3-14B (label-audit rater) | 40c0698 | f8c293defed9c6a8026291e8e7d780697e88d7af | 2025-04-28 |

The tree is read at the pinned revision, so the later commits each carries (config, tokenizer,
licence and README files) left the weights as uploaded. Every corpus window opens after the three
Qwen2.5-Coder uploads (the pilot on 2024-10-01): no refinement was created before the evaluated
weights were written, a bound read from the upload rather than from a self-reported training
cutoff. It does not reach a backport or cherry-pick, whose answer can carry code merged upstream
before the upload; the lookup of each target's added lines at the upload is still open (Plan H),
and the backport share is measured on the pilot, train and dev windows only.

The disclosure is `docs/disclosure/contamination-disclosure.json`, in the authors' v1.1 format and
validated against their schema (copied unchanged, CC BY 4.0, `docs/disclosure/README.md`). Direct
and temporal contamination are marked not controlled until that lookup lands, derivative not
controlled, and distributional controlled by the contrast, on the stated assumption that exposure
adds equally to both arms, which share the checkpoint and the test items. Acquired does not
apply: the model has no tool or network interface. The label-audit rater grades labels and scores
no arm.

Two inputs to the rules-file comparator postdate the test window's opening (2025-11-01): its
distiller, and the written guides it reads (OpenStack's `HACKING.rst` at a 2026-05-08 revision,
and most of Wikimedia's pages, `datasets/rules/guide-*.json`). Neither scores anything, but an
own-half file describes the own half, so test-period exposure could reach it more than the
sibling's and would not cancel in the comparator's contrast. The comparator's test reading carries
this caveat, and a sensitivity reading with inputs that predate 2025-11-01 is added to the ROADMAP.

Sources:

- Angulo, Yeste and Espinos-Morato, arXiv:2608.29463; schema at
  https://github.com/Jangulo7/contamination-disclosure-paper (commit 3d0dee0).
- Hugging Face Hub API, model tree endpoint at each pinned revision (read 2026-10-20).

### The backport lookup registered: each target's added lines against every branch at the upload (2026-10-20)

`# research(2026-10)`. Registered before any lookup is run or read. Plan H's open item asks for
each target's added lines to be looked up in every branch as it stood at the evaluated
checkpoint's weight upload (6ab006b, 2024-09-17T16:13:45Z, entry above); the branch-name bound of
2026-10-02 cannot see a revert, a re-proposal under a new Change-Id or a hand copy. Fixed now:

1. *Lines.* A target's added lines are the stripped lines of `after` left once each stripped line
   of `before` is removed once (a multiset difference), at least `TYPED_TARGET_MIN_CHARS` (20)
   characters long, the study's floor below which a line matches by chance. An example with none
   is counted as having no eligible line, never as clean.
2. *Reference.* For the example's own project, every branch the host serves, each at its last
   commit before the upload (a branch with none is skipped), and every stripped line of every
   text file in those trees (a file whose first 8,000 bytes hold a NUL is binary and skipped).
   Branches, not tags, as the item says.
3. *Reading.* η is the share of an example's added lines found verbatim in its reference, and
   an example is clean below 0.2, suspicious from 0.2, and found before the checkpoint at 0.8
   or more: infini-gram mini's classes (arXiv:2506.12229, section 4.1, which keeps Touvron et
   al.'s cutoffs), read on lines instead of 50-character substrings, since a target is code
   and its unit is the line. Reported per organization and window: the counts per class, the
   examples with no eligible line and those with no reference.
4. *Sensitivity.* "Without targets found before the checkpoint": H1 recomputed without the
   examples at η ≥ 0.8 (`partition_pilot.py --without`), beside the branch-name sensitivity,
   registered in `docs/registered-decisions.md`. The lookup reads the pilot, train and dev
   windows now; the test window when it is read, with the same code.
5. *Sources, read once per project into a local bare clone, one clone at a time per host with
   the host's claim held (`hosts.claim_host`) and 2 seconds between clones, under `cli.USER_AGENT`:*
   OpenStack from opendev.org, whose robots.txt disallows its web pages but not git's clone paths
   (read 2026-10-20); Wikimedia from gerrit.wikimedia.org's anonymous `/r/<project>` paths,
   which its robots.txt leaves open (it disallows `/r/a/`, gitiles and `/g`; `Crawl-delay: 1`);
   Qt from its official repositories on GitHub, read under GitHub's research clause (2026-10-19
   entry), since code.qt.io disallows all paths and Qt's written grant covers its REST API. A Qt
   project resolves, in this order, to the GitHub repository at its own path, to `qtproject/`
   with its slashes as hyphens, or to `qtproject/` and its last component; one that resolves to
   none is reported as having no reference (in Qt's dev window `license-tools/license-service`
   and three `yocto` layers, 29 of 809 examples).

No line of review text is read or written by the lookup; it reads `before` and `after` and the
hosts' code, and its output holds example ids, counts and η.

### The backport lookup amended before it ran (2026-10-20)

`# research(2026-10)`. An independent review of the code, before any clone or lookup, found
places where the entry above was underspecified or its first code wrong; fixed, still before any
lookup is read:

1. *A branch at the upload* is its first-parent commit before it. A side branch merged after the
   upload carries commits dated before it that were not on the branch then (reproduced on a local
   repository). A commit dated before its parent (clock skew) is read as dated, and so is a
   change fast-forwarded onto a branch: its date is its last rebase, not its landing, which a
   second review counted for a few changes per branch within a week of the upload.
2. *Retired branches.* OpenStack deletes a branch at its end of life and keeps it as the tag
   `<series>-eol`, so the reference adds a tag ending in `-eol` when it was created after the
   upload, its branch then still standing, read the same way; an earlier one's branch was gone
   at the upload (on cinder, 18 of 23, which would have added 44% of its reference lines), and
   other tags stay out. A first run with every `-eol` tag was stopped before any lookup was read.
3. *Files.* Symlinks and submodules are not files and are not read.
4. *Lines* are held as their 64-bit hashes within one run, to bound memory on a project with
   hundreds of deployment branches; a false match needs two distinct lines to collide.
5. *Clones* run in the git route's isolated environment (`notedb._isolated_env`: no user or system
   config, no credential helper, no prompt), with redirects off, only from the three hosts named
   (`lookup.LOOKUP_PERMITTED`), keep a host's quiet deadline and hold it 15 minutes after a server
   error, and refuse a project name that does not read plainly as a path (`notedb._UNSAFE_PROJECT`).
   Two seconds separate the end of one clone from the start of the next.
6. *Windows* are read as the runner reads them (`holdout.window_split`'s deduplication, split and
   refusals); a sealed window is refused, as the runner refuses it.
7. *The sensitivity's listing* is written by `scripts/sensitivity_ids.py` from the lookup's
   artifact, in the change that adds its name to `cells.REGISTERED_SENSITIVITIES`.

### Contamination: provenance primary, membership scores descriptive (2026-10-20)

`# research(2026-10)`. Plan H's first item, decided in the 2026-10-01 sweep and changing a
registered decision before the seal. The registration made Min-K%++ on the base checkpoint the
primary contamination evidence and the time partition corroborative. Both halves of that have
moved: membership inference barely beats chance on LLMs (Duan et al., COLM 2024,
arXiv:2402.07841), a bag of words separates this battery's windows better than any membership
score (2026-10-07, after Das, Zhang and Tramèr, arXiv:2406.16201), and the time partition now
rests on a fact read from the source rather than on a published cutoff: every window opens after
the evaluated weights were written (2026-10-20, from the Hub's commit record). Registered now
(`docs/registered-decisions.md`, "Contamination: provenance primary"):

1. *Primary.* Provenance: the windows' start after the weight upload, and the backport lookup's
   sensitivity for targets whose added lines stood in their project at the upload (registered
   2026-10-20).
2. *Descriptive.* Min-K%++, Min-K% and Gap-K%, reported as before. Min-K%++ reads as exposure only
   above the blind baseline, the rule the 2026-10-07 entry set out, now in code
   (`blind.exposure_reading`, written into `contamination_blind.py`'s output). On the pilot's
   committed artifact it reads "not told from drift" under both groupings: Min-K%++ minus the bag
   of words is -0.142 [-0.183, -0.100] by change and -0.056 [-0.106, -0.011] by project.
3. *Not adopted:* scoring only the target's tokens given its context. The blind baseline was
   measured on the registered scored text (the hunk with three context lines), and the reading
   compares the two on identical examples; target-only text would also put most examples under
   the 32-token minimum, as bare hunks did. Target-only scoring would need both recomputed, and
   with membership descriptive, a GPU rerun buys no verdict. The scored text stays as registered.

The battery's window files kept locally under `datasets/results/contamination-inputs/` no longer
parse (line 1090 of the post window, four lines of the pre), so the artifact was not regenerated;
the reading is computed from it as committed. An independent review traced why: `make redact`
scans every file under `datasets/results/`, these gitignored inputs included, and redacts a
`.jsonl` file as raw text, where its address pattern can start at the letter after a JSON
backslash (`\n\n@decorator(`) and remove it. The redactor is fixed to read JSON lines as JSON,
and the files are rebuilt, before the battery's next run.

### The backport lookup read: about one dev target in twenty stood in its project at the upload (2026-10-20)

`# research(2026-10)`. The lookup registered and amended above, run at e863bcf (the tree #181
merged) from a detached worktree, 2026-10-20 18:34 to 20:01, after a first run with the
over-inclusive tag rule was stopped unread; Wikimedia's first attempt failed once on a connection
timeout to gerrit.wikimedia.org and was rerun (logs in `datasets/logs/backport-lookup-2026-10-20/`).
Every OpenStack and Wikimedia project resolved; 16 of Qt's 80 did not (the `yocto` layers,
`license-tools/license-service` and some `qt-labs` and `qtqa` projects). Counts by class
(`backport-lookup-<org>.json`):

| organization, window | examples | clean | suspicious | found (η ≥ 0.8) | no eligible line | no reference |
| --- | --- | --- | --- | --- | --- | --- |
| OpenStack, pilot | 532 | 441 | 23 | 26 | 42 | 0 |
| OpenStack, train | 4,006 | 3,365 | 105 | 184 | 352 | 0 |
| OpenStack, dev | 515 | 427 | 28 | 27 | 33 | 0 |
| Wikimedia, pilot | 582 | 482 | 21 | 38 | 41 | 0 |
| Wikimedia, train | 4,184 | 3,414 | 127 | 232 | 411 | 0 |
| Wikimedia, dev | 747 | 629 | 14 | 36 | 68 | 0 |
| Qt, pilot | 1,147 | 894 | 29 | 55 | 76 | 93 |
| Qt, train | 7,493 | 6,065 | 220 | 406 | 435 | 367 |
| Qt, dev | 809 | 666 | 15 | 33 | 66 | 29 |

On the dev windows 27 (5.2%), 36 (4.8%) and 33 (4.1%) targets are found before the checkpoint,
where the branch-name rule removed 0, 2 and 3, and none of those five is found here: the two
rules reach different examples, the lookup the code that a revert, a move or a re-proposal brings
back, the branch rule changes whose original is outside the corpus. Qt's 29 dev examples without
a reference are the number registered before the run. The sensitivity that removes the found
examples is computed once its listing is wired (`sensitivity_ids.py`,
`cells.REGISTERED_SENSITIVITIES`), the change that follows; until then the disclosure record keeps
direct and temporal contamination not controlled.

### The lookup's sensitivity wired and read on the development window (2026-10-20)

`# research(2026-10)`. "Without targets found before the checkpoint" joins the registered
sensitivities (`cells.REGISTERED_SENSITIVITIES`), so a test read is refused without it.
`sensitivity_ids.py` lists its examples from the lookup's artifact, refusing one that did not read
exactly the listing's examples; regenerated for the three development windows, every earlier list
and the example universe are unchanged. Before the new readings, the committed OpenStack and
Wikimedia sensitivity readings at the registered decoding were reproduced from their 22 runs each
(numbers identical; the reruns add only fields later code writes). Read again with all four
registered sensitivities (`partition-pilot-<org>-sensitivities-rp1.0.json`), H1 on the
development window, at 0.975:

| organization | H1 | without targets found before the checkpoint (removed of listed) |
| --- | --- | --- |
| OpenStack | +0.0020 [-0.0122, +0.0163] | +0.0040 [-0.0096, +0.0180] (23 of 27) |
| Wikimedia | +0.0058 [-0.0054, +0.0180] | +0.0056 [-0.0060, +0.0188] (33 of 36) |

No reading moves: removing the targets whose code stood in their project at the upload leaves
each cell inconclusive, its estimate within a third of the interval's half-width of where it
was. The layout-only sensitivity, registered 2026-10-18 and absent from these files until now, is
read beside them for the first time (OpenStack +0.0020, Wikimedia +0.0065). Qt has no committed
development sensitivity reading; its listing carries the new list for when one is made. The
primary estimate keeps the found targets, so the disclosure record keeps direct and temporal
contamination not controlled, now with the measured share and this sensitivity beside them.

### The blind baseline reproduced from intact inputs, with its registered reading (2026-10-20)

`# research(2026-10)`. The battery's two window files kept locally had been damaged by the
redactor (issue #183); the cluster's copies, written 2026-09-16 before that redaction, parse
whole (2,153 and 2,769 lines) and replace them. From them `contamination_blind.py` reproduces
`contamination-openstack-6mo-blind.json` exactly, every separation and interval unchanged, and
now writes the registered reading beside them: Min-K%++ cannot be told from the windows' drift,
by change and by project, as the entry "Contamination: provenance primary" read from the
committed artifact.

### The registered sensitivities read on the registered metric (2026-10-21)

`# research(2026-10)`. The development sensitivity readings committed so far, and the four read on
2026-10-20, are on exact match (`partition-pilot-<org>-sensitivities-rp1.0.json`), while H1 is
registered on the reference's mean log-probability per token (`cells.REGISTERED_METRIC`,
`partition-pilot-<org>-likelihood.json`). Read now on that metric, from the same 22 runs each,
with all four registered sensitivities (`partition-pilot-<org>-likelihood-sensitivities.json`):

| organization | H1, 0.975 / 0.95 | without targets found before the checkpoint, 0.975 / 0.95 |
| --- | --- | --- |
| OpenStack | +0.0231 [+0.0081, +0.0402] / [+0.0097, +0.0376] | +0.0243 [+0.0091, +0.0422] / [+0.0107, +0.0398] |
| Wikimedia | +0.0058 [-0.0004, +0.0125] / [+0.0003, +0.0117] | +0.0055 [-0.0010, +0.0124] / [-0.0003, +0.0115] |

OpenStack's cell stays supported at both levels under every sensitivity (without AI-assisted
targets +0.0258, without layout-only revisions +0.0230; no backport-only target listed). Wikimedia's
was inconclusive at 0.975 and supported at 0.95 only by a lower bound of +0.0003; without the 33
targets found before the checkpoint that bound is -0.0003, so its 0.95 support does not survive
this sensitivity, while its estimate moves by 0.0003. Without layout-only revisions it holds
(+0.0061 [+0.0006, +0.0120] at 0.95). These are development readings, which size and calibrate the
test read rather than decide anything; the test read carries the same four sensitivities
(`cells.require_sensitivities`), and a confirmatory cell that holds only with the found targets
is reported as such.

### Relation chains registered as H1's cluster unit, before any chain is built (2026-10-21)

`# research(2026-10)`. Plan H's item "Relation chains as a dependence unit, before Stage 1": Gerrit
relation chains put 5% to 49% of a project's changes in parent-linked sequences (Belhouchette et
al., arXiv:2607.20189: nova 31.5%, mediawiki/core 19.1%, operations/puppet 97.3%), and a chain's
changes stay in one half but are dependent beyond the change-id cluster the crossed bootstrap
resamples. The item planned to measure the chain share and register chain clustering if it moved
the interval. That is choosing the level of clustering by looking at it, which MacKinnon, Nielsen
and Webb call a form of pre-testing that can leave estimators poorly approximated by their
asymptotic distributions (arXiv:2205.03285, section on the level of clustering, after Leeb and
Pötscher 2005); their advice when independence across the finer clusters is uncertain is that it
may be safer to cluster at the coarser level. Chains strictly coarsen change-id clusters (a chain
is a union of changes). Fixed now, before any chain is built or any interval read under one:

1. *A link.* As Gerrit draws a relation chain and Belhouchette et al. reconstruct one: change A
   is linked to change B when the parent of A's last patch set is B's last patch set, both in the
   same project, and B was not yet merged when A's last patch set was uploaded. In all three
   corpora a merged change's last patch set is its merged commit (checked on 2026-10-20 samples:
   OpenStack 205 of 205, Qt 200 of 200, Wikimedia 199 of 200), so its parents are read from the
   bare clones the backport lookup holds; no host is asked.
2. *A chain* is a connected component of the links over every merged change of the organization's
   raw snapshots; a change with no link is a chain of one.
3. *The cluster unit.* The confirmatory H1 bootstrap, crossed over seeds, resamples chains instead
   of changes. Decided here, not by any reading. The development pilots are read under both units,
   and the simulations that fixed each organization's K and detectable effects are rerun with
   chains as the drawn unit before any test window is read; the K of record is the one they give.
4. *Reported* per organization and window: the share of eligible refinements in a chain of two or
   more, the chain-size distribution, and the merged changes whose last patch set the clones do
   not hold (read as chains of one, counted).

### Relation chains amended: the last authored patch set, its parents fetched (2026-10-21)

`# research(2026-10)`. Recorded before any interval is read under chains. Built as registered
above, Qt's chains hold no link among 52,868 merged changes: Qt's integration rebases a change
onto its branch before it merges, so the last patch set's parent is the branch tip, already
merged (of Qt's merged changes in 2025-05 to 2025-08, 16,841, the last patch set is a trivial
rebase or carries no code change for all but 53). OpenStack's and Wikimedia's last patch sets are
author rework four times in five (6,066 of 7,668 and 32,487 of 40,365), so their links stood, but
a fifth were rebased too. The rule read Gerrit's current panel, which a rebase empties, not the
dependence the item is about. Amended for all three organizations:

1. *A link.* Change A is linked to change B when the parent of A's last authored patch set (its
   last patch set whose kind is not a trivial rebase, a no-code change or no change; its first if
   none) is any patch set of B, in the same project, and B was not yet merged when that patch
   set of A was uploaded.
2. *Parents* are read from each host's listing with every revision's commit (`o=ALL_COMMITS`),
   replaying the queries each raw month recorded, through the same transport, grants and pacing as
   the fetch; only each patch set's SHA and its parents' SHAs are kept, never a message or a name.
   A change the replayed listing no longer returns falls back to its merged commit's parents from
   the clone, counted.
3. Items 2 to 4 above stand: chains are components joined also by a shared Change-Id, and they are
   H1's cluster unit, decided before any reading.

### Relation chains read on the development window: H1's readings hold under them (2026-10-21)

`# research(2026-10)`. As registered and amended above. Parents were fetched for every patch set
of the three organizations' raw months (2026-10-20 23:58 to 2026-10-21 04:43; OpenStack, Wikimedia
and Qt concurrently, each its own host at its own terms); every authored patch set's parents were
read but Wikimedia's 3, and 3 merged changes fell back to their clone. Chains
(`relation-chains-<org>.json`):

| organization | merged changes | links | dev examples in a relation chain (in any chain) | dev clusters, by change → by chain |
| --- | --- | --- | --- | --- |
| OpenStack | 25,191 | 3,257 | 31 of 515, 6.0% (71) | 214 → 211 |
| Wikimedia | 114,857 | 6,687 | 150 of 747, 20.1% (189) | 448 → 441 |
| Qt | 52,868 | 12,401 | 312 of 809, 38.6% (505) | 409 → 368 |

A relation chain here holds two or more distinct Change-Ids; "any chain" also counts changes that
share a Change-Id with a sibling (cherry-picks and backports), which the change unit already joins.

The registered H1 metric read on the development pilots under both units, from the same 22 runs
each (`partition-pilot-<org>-likelihood.json` by change, `-likelihood-chains.json` by chain), at
0.975:

| organization | by change | by chain |
| --- | --- | --- |
| OpenStack | +0.0231 [+0.0081, +0.0402] supported | +0.0231 [+0.0082, +0.0400] supported |
| Wikimedia | +0.0058 [-0.0004, +0.0125] inconclusive | +0.0058 [-0.0006, +0.0124] inconclusive |
| Qt | +0.0101 [+0.0032, +0.0183] supported | +0.0101 [+0.0031, +0.0181] supported |

No verdict moves at either level (Wikimedia stays supported at 0.95, [+0.0001, +0.0116] by chain).
Chains coarsen the clusters little where a window's examples rarely share a chain, and most in Qt,
where more than one in three sit in a relation chain; the intervals move in the fourth decimal. Chains are the
cluster unit of the test read as registered, whatever these readings show. What remains before it
is the simulations: each organization's K and detectable effects rerun with chains as the drawn
unit (`partition_sensitivity.py --chains`, the planned test changes taken to chains at each
training window's ratio, the window nearest the test window's size: OpenStack 0.948, Wikimedia
0.977, Qt 0.865 chains a change). A Gerrit test read is refused without `--chains`, and a K or a
bound made in the other unit is refused (`partition_pilot.py`); the GitHub replication has no
relation chains and reads by change. The OpenStack lower bound of the entry "The registered
sensitivities read on the registered metric" is +0.0081 (0.00815), not +0.0082 as first typed.

### Relation chains simulated: OpenStack's K stays 10, Wikimedia's 20, and Qt's falls to 10 (2026-10-22)

`# research(2026-10)`. `scripts/partition_sensitivity.py --metric logprob_per_token --chains`, as
the entry above set out: each organization's development pilot read under chains
(`partition-pilot-<org>-likelihood-chains.json`), chains drawn as the unit, and the planned test
changes taken to chains at each training window's ratio. TIGRIS, CPU only, every run pinned at
9da8025: the full simulations at the pilots' K = 10 (OpenStack 421165, Wikimedia 421169, Qt
421180; 1,000 trials and 4,000 null trials a point) and the coverage rule's null-only grid (4,000
null trials a K; OpenStack 421166 to 421168, Wikimedia 421172, 421174, 421178, 421179, 427481 and
427482, Qt 421182 to 421184 and 427483). The
K rule is the one fixed on 2026-10-09; chains change only the unit drawn.

**OpenStack at K = 10, by chain** (`partition-sensitivity-openstack-rp1.0-logprob_per_token-chains.json`,
1,913 planned chains, 203 calibration chains), in nats per token:

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0000 | 0.0105 to 0.0116 | 0.0097 to 0.0109 | 0.00825 | 0.0205 |
| pilot estimate | 0.0000 | 0.0105 to 0.0116 | 0.0097 to 0.0109 | 0.00825 | 0.0205 |
| sizing bound 90 | 0.0015 | 0.0104 to 0.0120 | 0.0097 to 0.0112 | 0.0075 | 0.019 |
| pilot upper 99 | 0.0050 | 0.0118 to 0.0136 | 0.0109 to 0.0127 | 0.012 | 0.0215 |

Every detectable effect is below δ (0.0161), and every simulated null reads bounded in at least
0.949 of trials, as by change. Chains widen OpenStack's detectable effects by at most 0.0007 against
its simulation by change at the same K (entries of 2026-10-09 and 2026-10-16), at the sizing bound.

**K under the coverage rule.** OpenStack (`k-coverage-openstack-likelihood-chains.json`):

| K | null false positive, 97.5% | null false positive, 95% | within nominal |
|---|---|---|---|
| 10 | 0.0075 | 0.019 | yes |
| 12 | 0.0075 | 0.01975 | yes |
| 15 | 0.0095 | 0.01925 | yes |
| 20 | 0.01025 | 0.02225 | yes |

Wikimedia (`k-coverage-wikimedia-likelihood-chains.json`):

| K | null false positive, 97.5% | null false positive, 95% | within nominal |
|---|---|---|---|
| 10 | 0.016 | 0.031 | no |
| 12 | 0.01825 | 0.03275 | no |
| 15 | 0.01675 | 0.02675 | no |
| 20 | 0.011 | 0.02475 | yes |
| 25 | 0.0105 | 0.0215 | yes |
| 30 | 0.00975 | 0.0185 | yes |
| 35 | 0.011 | 0.02025 | yes |

The reproducibility K is 10 on both, so **OpenStack's K is 10 and Wikimedia's is 20 under chains**,
the K each had by change. A K artifact now records its pilot's cluster unit, which a chain test
read checks, and the coverage rule refuses a grid simulated in another unit than its pilot
(`partitions.coverage_runs`). Wikimedia's 95% rate at
K = 20, 0.02475, sits within one Monte Carlo standard error of nominal (0.0025 at 4,000 trials);
the rule reads the rate as simulated, and every larger K on the grid holds as well. Wikimedia's
detectable effects at K = 20 under chains are simulated again (`RUNS=20`, TIGRIS 438923, pinned at
9da8025) and follow in their own entry.

**Qt at K = 10, by chain** (`partition-sensitivity-qt-rp1.0-logprob_per_token-chains.json`, 3,103
planned chains, 363 calibration chains):

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0000 | 0.0048 to 0.0055 | 0.0043 to 0.0051 | 0.005 | 0.01125 |
| pilot estimate | 0.0016 | 0.0053 to 0.0058 | 0.0049 to 0.0054 | 0.00525 | 0.012 |
| sizing bound 90 | 0.0044 | 0.0073 to 0.0083 | 0.0068 to 0.0077 | 0.01175 | 0.025 |
| pilot upper 99 | 0.0064 | 0.0093 to 0.0106 | 0.0087 to 0.0099 | 0.01875 | 0.03025 |

Every detectable effect is below δ, and the null reads bounded in at least 0.943 of trials, at the
pilot's 90% lower point.

**Qt's K** (`k-coverage-qt-likelihood-chains.json`):

| K | null false positive, 97.5% | null false positive, 95% | within nominal |
|---|---|---|---|
| 10 | 0.01175 | 0.025 | yes |
| 12 | 0.01275 | 0.02675 | no |
| 15 | 0.01125 | 0.0245 | yes |
| 20 | 0.01175 | 0.0245 | yes |
| 25 | 0.0115 | 0.024 | yes |

The reproducibility K is 10 and K = 10 holds, so **Qt's K is 10 under chains**; by change it was
15, with K = 10 above nominal at both levels (entry of 2026-10-18). The hold is at the edge: at
95% the null reads a false positive in 100 of 4,000 trials, exactly nominal, which the rule counts
as within ("no more often than nominal"). K = 12 runs above nominal at both levels and K = 15 to 25 hold, the
non-monotone grid the Monte Carlo error allows near nominal. The rule was fixed before any grid ran
and is read as fixed. Qt's simulation at K = 15 (TIGRIS 438924) was cancelled once K = 10 held.

Qt's K moves, so the paper's organization table and the deck, which read each organization's
by-change K artifact and its simulation at that K, move to the chain artifacts in one change once
Wikimedia's chain simulation at K = 20 is in.

### Access answers of 2026-10-22 and 2026-10-23: Fuchsia calls its records public, and HSRO says the study is not human-subjects research

`# research(2026-10)`. Two answers, recorded here before anything downstream cites them.

- **Fuchsia.** To the request of 2026-10-15 for its NoteDb records on fuchsia.googlesource.com,
  Adam Barth (Google, on fuchsia-discuss, 2026-10-22) replied that the information "is already
  publicly available" and asked why permission was needed. That is no objection, and no grant
  beyond Chrome Infra's answer of 2026-10-15, which Fuchsia's pool is already read under; the
  admitted set and `notedb.GIT_PERMITTED` do not change. AOSP's request of the same day has no reply.
- **RIT HSRO.** AJ met Heather Foti, HSRO's director, on 2026-10-23. She told him the study, which
  contacts no one and reads only publicly posted reviews, is not human-subjects research, the reading
  of 45 CFR 46.102(e) this log made on 2026-10-08: public reviews are not "identifiable private
  information" (RIT HSRO, [Do I need review?](https://www.rit.edu/hsro/do-i-need-review)). The answer
  was given in person, so it is not yet citable: a written determination was requested the same day,
  together with what becomes of protocol IRB0000393, which is still routing for the faculty
  advisor's attestation. The ethics section cites the determination once it is in writing.

### Wikimedia at K = 20 by chain: detectable effects below δ, the null within nominal at the sizing bound (2026-10-25)

`# research(2026-10)`. The simulation the entry "Relation chains simulated" queued:
`scripts/partition_sensitivity.py --metric logprob_per_token --chains` at `RUNS=20`
(`partition-sensitivity-wikimedia-rp1.0-logprob_per_token-chains-k20.json`, TIGRIS 438923, CPU
only, pinned at 9da8025, completed 2026-10-22 after 18:39:53, exit 0; log
`datasets/logs/sphragis-partition-sensitivity-438923.log`). Wikimedia's development pilot read
under chains, 2,782 planned chains, 422 calibration chains; 1,000 trials and 4,000 null trials a
point. Detectable effect at one to three cells, in nats per token:

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0007 | 0.0038 to 0.0042 | 0.0035 to 0.0039 | 0.0025 | 0.009 |
| pilot estimate | 0.0035 | 0.0049 to 0.0055 | 0.0045 to 0.0051 | 0.0085 | 0.01625 |
| sizing bound 90 | 0.0061 | 0.0065 to 0.0074 | 0.0060 to 0.0069 | 0.011 | 0.02475 |
| pilot upper 99 | 0.0083 | 0.0083 to 0.0095 | 0.0076 to 0.0087 | 0.014 | 0.027 |

Every detectable effect is below δ (0.0161), and every simulated null reads bounded in at least
0.951 of trials (one cell, 95%, sizing bound), 0.9705 at the registered two cells. At the 90%
sizing bound the null's false positives are within nominal at both levels (0.011 and 0.02475), as
the coverage rule read them from the null-only grid. At the pilot's 99% upper spread both rates
exceed nominal, 0.014 by 0.0015 and 0.027 by 0.002, each inside one Monte Carlo standard error at
4,000 trials (0.0018 and 0.0025); by change at the same K only the 97.5% rate did. Reproducibility
failure is 0 at every point. Chains widen Wikimedia's detectable effects by at most 0.0004 against
its simulation by change at K = 20 (entries of 2026-10-10 and 2026-10-16), at the 99% upper
spread, and narrow none by more than 0.0002.

Every organization's K and detectable effects under chains are now read: OpenStack K = 10,
Wikimedia K = 20 and Qt K = 10, each with its full simulation at that K. The paper's organization
table and the deck move to these chain artifacts in one change.

### Chromium's pool covers every matched draw with its first project; Chromium is H2's foreign source (2026-10-27)

`# research(2026-10)`. Under Chrome Infra's rate answer, in the steps the entry "Chromium re-read as
a rate grant" (2026-10-19) fixed. The ranking listings, 2024-11 to 2025-10 by last update, of
changes created in Qt's training window (2024-11-01 to 2025-08-31), in two-day ranges over every
code project the host shows, ran 2026-10-20 10:02 to 15:46 at 25174e8 and hold 401,584 merged
changes over 219 projects, none listed twice (`pool-order-chromium.json`, sha256 f5caf51e;
`chromium/src` first, 169,778 merged and 69,397 with an inline comment). The pool lists that first project by name over the same ranges. The comment-count probe on the pool's root holds: none of
the 300 zero-count changes asked carries a comment, no control came back empty, and the upper 95%
bound on the share with comments is 0.0099 (`comment-count-probe-chromium-pool.json`), so the
registered rule admits `--fewer-requests`. The build ran at 25174e8. It was repinned to 42c2f95 when
2025-02 closed; #192 adds only the per-change checkpoint to the build path. It was restarted
after each stop, last on 2026-10-26 at 19:21, and skipped the closed months by their records
(logs in `datasets/logs/chromium-pool-2026-10-20/`: `status.log` with every start and the repin,
`build.log` with the skips). It gave 51,109 examples. Refinement kept 47,258; 3,840 of those it
removed carried a suggested edit (`refine.log`). Refinement ended on 2026-10-26 at 21:53 and
dedup on 2026-10-27 at 00:17.
Deduplicated as one corpus, the pool holds 45,670 examples, 30,076 of them C++, after 1,060 exact
and 528 near duplicates were removed (`foreign-pool-coverage-chromium.json`).

The largest matched draw needs 1,308 C++ examples (seed 58, qt-b) and 926 others (seed 71, qt-a)
(`foreign-need-qt.json`). By the stop rule, cleared of copies of Qt's 9,449 unsealed examples, the
first project, `chromium/src`, holds 45,656 examples, 30,067 C++ and 15,589 others, which covers
all 80 draws and all 40 partitions (`stop_rule`, with that prefix pool's own digest; coverage run
at bc7ab74 on the order above, 2026-10-27 00:18 to 10:37). Between bc7ab74 and the build's 42c2f95, the only change in
`foreign_pool_coverage.py` and the modules it imports is `cells.REGISTERED_SENSITIVITIES` gaining
`found_before_checkpoint` (#185), which only test reads check (`git diff`). The shortest covering prefix is one project, so no other project is listed
or built.

So Chromium is H2's foreign source. Item 1 of the H2 plan takes the first of Chromium, Fuchsia and
AOSP, in that order, whose host is admitted for this use and whose pool covers every matched draw.
Chromium's host is admitted under the rate answer (`REST_PERMITTED`) and its pool covers, so
Fuchsia's covering pool (2026-10-20) is not used. No H2 development contrast has been read. This
commit sets `decomposition.FOREIGN_SOURCE = "chromium"`. The gates read it through
`registered_design`. `partition_pilot.py`, `partition_sensitivity.py` and `rq1_pilot.py` refuse an
H2 step against any other source, or while none is registered (`require_registered_source`). The
foreign arms train on the pool the stop rule covered, cleared of Qt's copies: `rq1_pilot.py`
refuses to draw them from a pool with another digest, and `partition_pilot.py` refuses an H2 read
of arms recorded against one (`FOREIGN_POOL_SHA256`, 75d9f7f3). The pool as built holds
14 examples more, so the clearing comes first (IMPL).

### Chromium's pool cleared of Qt's copies as the stop rule read it; the arms read that file (2026-10-27)

`# research(2026-10)`. The step the entry "Chromium's pool covers every matched draw with its first
project" (2026-10-27) left before the foreign arms train. `scripts/clear_foreign_pool.py` runs the
coverage's own `prefix_pool` and `unsealed` on the inputs `foreign-pool-coverage-chromium.json`
names: Chromium's refined examples inside its span, the stop rule's prefix of the order, and Qt's
unsealed examples. It writes that pool once as a derived corpus file recording both sources, and
writes nothing unless the pool's digest is the stop rule's and `FOREIGN_POOL_SHA256`. A test runs
the coverage and the clearing on one fixture and requires the same digest.

It ran on 2026-10-27 from 16:30 to 19:17 at 469c01e (tag `prov/chromium-cleared-pool`), on the
machine holding both sources, as the coverage did. The pool is the stop rule's one project,
`chromium/src`, cleared against Qt's 9,449 unsealed examples, and holds 45,656 examples, 30,067
of them C++ and 15,589 others, at the registered digest 75d9f7f3
(`foreign-pool-cleared-chromium.json`). The file stays out of the repository, in
`sphragis-data-local/chromium-pool/cleared/`, beside its record.

`rq1_pilot.py --foreign-pool` now takes that file (`holdout.cleared_pool`), not a corpus root, so
no arm job deduplicates the pool again. On a machine without the sources, the file is checked
against its own record and the arms' digest refusal. The foreign arms train on TIGRIS once the
file and its record are copied to sphragis-data there.

### H2's development pilot is inconclusive, and no K in the registered grid holds its null at nominal (2026-10-29)

`# research(2026-10)`. H2's cell, Qt's C++ examples against Chromium's foreign adapter, read on
Qt's 22 development runs with their matched foreign arms (submitted from 9716914 as TIGRIS 613360
to 613405, all completed 2026-10-29; a job runs the cluster checkout's commit when it starts). The
22 likelihood rescorings ran at 27ca745 (#226), five as first submitted (613361 to 613377) and 17
resubmitted (626564, 626780, and 627121 to 627149). The pilot, by chain (the registered Gerrit
unit) and by change beside it (`partition-pilot-qt-foreignchromium-likelihood[-chains].json`,
generated at 27ca745 and committed at 525d1af), estimates +0.0107 nats per token on the pooled
estimand, read on the registered crossed interval, over 425 cell examples:

| unit | clusters | 97.5% interval | 95% interval | verdict |
|---|---|---|---|---|
| chain | 223 | -0.0041 to +0.0248 | -0.0023 to +0.0229 | inconclusive |
| change | 250 | -0.0030 to +0.0243 | -0.0013 to +0.0227 | inconclusive |

The per-run standard deviation is 0.0104, 0.0131 at its 90% upper bound, so the reproducibility K
is below the floor (10).

The simulation, `partition_sensitivity.sbatch` with `FOREIGN_SOURCE=chromium CHAINS=1`, ran at
525d1af: smoke 635096, full at K = 10 635097, and null-only at the grid's other K, 635098 to
635101 (12 to 25) and 654028 to 654030 (30 to 40, submitted when none through 25 held); logs
`datasets/logs/sphragis-partition-sensitivity-<job>.log`. 1,925 planned changes, 223 calibration
chains, 1,000 trials and 4,000 null trials a point, one cell at power 0.95 (`by_cells` 1). At
K = 10, in nats per token:

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0056 | 0.0112 | 0.0104 | 0.011 | 0.0245 |
| pilot estimate | 0.0080 | 0.0137 | 0.0126 | 0.01725 | 0.0295 |
| sizing bound 90 | 0.0113 | 0.0174 | 0.0160 | 0.02025 | 0.035 |
| pilot upper 99 | 0.0147 | 0.0210 | 0.0194 | 0.0235 | 0.04025 |

The null's false-positive rate at the sizing bound, the rate the coverage rule reads, against
nominal 0.0125 and 0.025:

| K | 10 | 12 | 15 | 20 | 25 | 30 | 35 | 40 |
|---|---|---|---|---|---|---|---|---|
| 97.5% | 0.02025 | 0.02075 | 0.01675 | 0.01475 | 0.0135 | 0.0135 | 0.016 | 0.01325 |
| 95% | 0.035 | 0.0335 | 0.03075 | 0.027 | 0.02925 | 0.02875 | 0.029 | 0.0245 |

No K holds at both levels, so `k_coverage.py` writes no artifact ("not sized"), as
`partitions.coverage_runs` refuses a grid in which no K holds. K = 40 misses by 0.00075 at the
stricter level and holds at 95%. At the nominal rate, one K's rate over 4,000 null studies has a
Monte Carlo standard error of 0.0018 at 97.5% and 0.0025 at 95%, so K = 40's miss is under half of
one. The grid points share one seed (43): their change sets, partition order and run streams are
the same, and only sigma_run is calibrated per K, so their rates are not independent and are not
pooled. The registered rule keeps K within 10 to 40 and states no case in which no grid K holds;
"kept within 10 to 40" can be read as a clamp at 40, as the reproducibility K is clamped at 10, or
not. What H2's cell takes is a decision for the registration, not made here. At K = 10 the
detectable effect at the sizing bound, +0.0174 at 97.5%, is above δ (0.0161), where "Stated power"
records each H1 cell's below it. A full simulation at K = 40 is running (TIGRIS 670758, from
525d1af); its detectable effect is one input to that decision.

### H2 at K = 40 by chain: every detectable effect below δ, the null as the null-only run read it (2026-10-30)

`# research(2026-10)`. The full simulation at K = 40 that the 2026-10-29 entry left running,
`partition_sensitivity.sbatch` with `FOREIGN_SOURCE=chromium CHAINS=1` at 525d1af (TIGRIS 670758,
completed 2026-10-30; log `datasets/logs/sphragis-partition-sensitivity-670758.log`), writes
`partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-chains-k40.json`. It keeps the
K = 10 run's design: 1,925 planned changes, 223 calibration chains, 1,000 trials and 4,000 null
trials a point, seed 43, one cell at power 0.95. In nats per token:

| spread point | sigma_run | detectable, 97.5% | detectable, 95% | null false positive, 97.5% | null false positive, 95% |
|---|---|---|---|---|---|
| pilot lower 90 | 0.0055 | 0.0087 | 0.0081 | 0.012 | 0.0235 |
| pilot estimate | 0.0079 | 0.0095 | 0.0088 | 0.01225 | 0.024 |
| sizing bound 90 | 0.0113 | 0.0109 | 0.0103 | 0.01325 | 0.0245 |
| pilot upper 99 | 0.0146 | 0.0124 | 0.0115 | 0.0125 | 0.026 |

Every detectable effect is below δ (0.0161); at the sizing bound, +0.0109 at 97.5% against K = 10's
+0.0174. Where the null runs above nominal, as at the sizing bound at 97.5% (0.01325 against
0.0125), the effect beside it is read as slightly liberal. Each point's sigma_run and null
false-positive rates equal the null-only run at K = 40 (654030) to the last digit, as the shared
seed makes them, so the coverage reading of 2026-10-29 stands: K = 40 misses nominal at 97.5% by
0.00075 and holds at 95%. Which K H2's cell takes, or whether H2 is read as exploratory, remains a
decision for the registration, not made here.

### Five design decisions before the seal: H2 at K = 40 calibrated, a non-identifier co-primary, four outcomes per cell, mixed cells read, Fuchsia beside Chromium (2026-10-30)

`# research(2026-10)`. A review of the Stage 1 design (2026-10-30; two independent reviewers, read
against the MSR 2026 and 2027 Registered Reports calls) named four objections a panel would press,
and H2's K was open (entry above). AJ decided all five on 2026-10-30; each is now in
`registered-decisions.md` and the code. Sources were checked against the publisher or a full-text
copy except where stated.

1. **H2's K is 40, its critical value calibrated** (`decomposition.H2_RUNS`,
   `partition_sensitivity.py --calibrate`). "Kept within 10 to 40" is read as a clamp, chosen after
   the grid was read and declared as a deviation. K = 40's excess, 0.01325 against 0.0125, is under
   half a Monte Carlo SE (Morris, White and Crowther, *Statistics in Medicine* 2019, Table 6:
   sqrt(p(1 - p) / n_sim), read in the arXiv version), and every K from 15 is inside Bradley's liberal
   band, 0.5α to 1.5α (Bradley, *BJMSP* 1978; the criterion as cited by secondary sources, the paper
   itself not read). The excess is calibrated away: H2 reads supported below its simulated null's
   α-quantile of one-sided p-values, and only where its interval does too (Loh, *JASA* 1987,
   "Calibrating confidence coefficients": a nominal level altered by its estimated coverage,
   abstract read). The critical p is set on 4,000 null studies and its rate measured on 4,000
   more, since on its own studies it reads at most α by construction; `k_coverage.py
   --registered-runs 40` reads that simulation into H2's K source. The calibrated simulation is to
   run when TIGRIS's nodes return (drained 2026-10-30 for a patch).
2. **H1 has a co-primary score**, `logprob_per_token:other`, the reference's non-identifier tokens in
   the whole score's units (`tokens`, 2026-10-15), and passes only when every cell on both scores
   does. An intersection-union test needs no adjustment (Berger, *Technometrics* 1982, abstract and a
   secondary statement of the theorem); requiring every endpoint costs power ("co-primary endpoint
   testing increases the Type II error rate", FDA, *Multiple Endpoints in Clinical Trials*, 2022,
   §III.C.1, read in full). δ carries over unchanged: the planted quote-style convention δ was carried
   at sits in string delimiters, which the lexer classes as other. Each H1 cell is now sized at
   2k cells. The co-primary is the cell scored again: it is read at the cell's K and after the
   cell's check 5; its K source reads its own pilot's null at that K, and its critical value is
   calibrated as H2's should that null miss nominal (a rule the implementation needed, registered
   with the decision). Its development readings below were made on 2026-10-15, before it was a
   co-primary, and are the readings the decision was taken beside; by change, before any K or
   bound on this score exists, read against δ as if a bound were registered:

| organization | estimate | 97.5% interval | four outcomes at 97.5%, against δ |
|---|---|---|---|
| OpenStack | +0.0100 | +0.0003 to +0.0218 | supported |
| Wikimedia | +0.0045 | -0.0008 to +0.0104 | bounded |
| Qt | +0.0056 | +0.0014 to +0.0100 | supported, below SESOI |

   (`partition-pilot-<org>-likelihood-split-other.json`.) Read under the co-primary rule, the
   development pattern would not pass H1, as on the whole score it would not.
3. **Four outcomes per cell**, beside the unchanged verdict (`decomposition.four_way`): the
   combinations of a test against zero and an equivalence test against δ. The source for the four
   is Lakens, *SPPS* 2017, "four possible outcomes", read in full; Lakens, Scheel and Isager 2018,
   the tutorial first named for it, describes three of them and not as a set.
4. **Mixed cells** are read cell by cell with the partial conjunction "at least r of k" beside them,
   on each score (Benjamini and Heller, *Biometrics* 2008, abstract). The form computed
   (`across.partial_conjunction`) makes its adjusted p-values non-decreasing in r, so at r = k it
   is stricter than the conjunction, whose plain Bonferroni form reduces to the largest p-value
   there (Wang and Owen, arXiv:1508.00934): it can report fewer than k when every cell passes.
   A cell with a calibrated critical p enters with its p scaled by α over that critical p (capped
   at α), so at the r = k step, which reads α, it counts exactly where its own reading does; each
   r < k reads α / (k - r + 1), where it is an approximation, since the critical p was set at α
   alone.
5. **Fuchsia trains an exploratory second foreign arm** for H2 on the same runs
   (`decomposition.EXPLORATORY_FOREIGN_SOURCE`), read beside Chromium's and binding no verdict, so
   the organization is not read against one domain alone. Its pool is cleared by the same stop rule
   and its digest fixed before the test window is fetched; the scripts that clear, train and read
   it accept the exploratory source then (only the guard exists now).

Not done yet, each before the seal: the non-identifier score's by-chain pilots and its K source at
each cell's K; the simulations at six H1 cells on both scores; H2's calibrated simulation at K = 40
and its K source; Fuchsia's cleared pool, digest and arms. H2's test read over partitions, which
will apply its critical p, is not built.

The calibration's checks, beside the critical p: the K source records the rate the calibrated
test reads on the second null half and refuses a simulation above Bradley's liberal bound, 1.5α,
at either level (Bradley 1978); the H1 gate refuses bounds powered at another critical p than
its K's; power at a realised test size reads the cell with its K's critical p, as the read does
at any size; and a GitHub replication member, never calibrated, is simulated at one cell by
default and reported with the four outcomes.

### The non-identifier score's development pilots by chain (2026-10-30)

`# research(2026-10)`. The co-primary score (`logprob_per_token:other`, entry above) read over each
organization's 22 development partition runs with relation chains as the drawn unit, the Gerrit
test read's (`partition_pilot.py --metric logprob_per_token:other --chains`, two Holm levels,
bootstrap seed 7; `partition-pilot-<org>-likelihood-split-other-chains.json`). Development
readings only, binding nothing:

| organization | estimate | 97.5% interval | 95% interval | reading |
|---|---|---|---|---|
| OpenStack | +0.0100 | [+0.0002, +0.0222] | [+0.0012, +0.0203] | supported at both |
| Wikimedia | +0.0045 | [-0.0006, +0.0103] | [-0.0000, +0.0094] | inconclusive at both |
| Qt | +0.0056 | [+0.0013, +0.0099] | [+0.0018, +0.0094] | supported at both |

Each pilot's own sizing gives K = 10. These pilots are the inputs the co-primary simulations at
each cell's K (OpenStack 10, Wikimedia 20, Qt 10) calibrate on; their K sources follow from those
simulations (`k_coverage.py --registered-runs`). Submitted the same day on TIGRIS, pinned at
f33389c: H2's calibrated simulation at K = 40 (job 691131, after smoke 691129) and the whole
score at six H1 cells per organization (`RUN_TAG=rp1.0-cells6`, jobs 691135 to 691137, after
smoke 691130); then, pinned at 7a6e262 (tag `cluster-pin-7a6e262`), which commits these pilots,
the non-identifier score at each cell's K (jobs 691146 to 691148, after smoke 691145). Qt's pilot
was written again afterwards with its 22 generation runs beside it, so its outcome-neutral record
reads them (22 of 22 recorded and holding; the first copy had found none); every other field,
the estimate and spread the simulation reads included, is unchanged, beside the `exploratory`
field (false) the reader now writes.

### Fuchsia's exploratory arm wired (2026-10-30)

`# research(2026-10)`. Decision 5 above, past its guard: Fuchsia's cleared pool digest is fixed
in code as the stop rule recorded it (`decomposition.EXPLORATORY_POOL_SHA256`, read from
`foreign-pool-coverage-fuchsia.json`, which a test asserts), and `decomposition.registered_pool`
gives each source the one pool its arms may train on. `clear_foreign_pool.py`, `rq1_pilot.py`
(through `foreign_arms.sbatch EXPLORATORY=1`) and `partition_pilot.py` take `--exploratory`, refuse
any other source or pool, and record the flag; the read takes no `--sizing` or `--sensitivity`,
and every confirmatory step still refuses Fuchsia: the simulation by `require_registered_source`,
the K source and the gates by cell, since no simulation of Fuchsia's cell can be made. The same day the
pool was cleared at that digest (`clear_foreign_pool.py --exploratory`;
`foreign-pool-cleared-fuchsia.json`), copied to TIGRIS with its sha256 equal at both ends, and
the arms and their scoring submitted on Qt's 22 development runs (TIGRIS jobs 691192 to 691235,
pinned at 7e106f1). Next: read sibling minus Fuchsia beside sibling minus Chromium.

### HSRO's determination in writing: not human-subjects research, protocol IRB0000393 (2026-10-28)

`# research(2026-10)`. The written form of the 2026-10-23 answer, requested that day, arrived on
2026-10-28 as Novelution's "IRB Determination Notice for IRB0000393" from Heather Foti, HSRO's
director. Its words: HSRO "determined it does not fall under the federal definition of research with
human subjects as defined at 45CFR46.102. Your project does not fall under the oversight of the
HSRO." Protocol title: "Learning organizations' unwritten code review conventions from public code
review data"; PI AJ Barea; determination date 10/28/2026. The signed letter (Form C) is attached to
that email in AJ's RIT mailbox and is not copied into this public repository.

This closes the determination the 2026-10-08 entry called due. No amendment for a new source is
needed, since the study sits outside HSRO's oversight. The Stage 1 report does not mention it (AJ,
2026-10-31: no lines on what the study does not need); a venue form that asks gets this answer.

**Amendment (2026-11-05).** The Stage 1 report now names this determination in its Ethics
paragraph (papers#133: "RIT's Human Subjects Research Office determined it is not human-subjects
research (IRB0000393)"), so the line above no longer holds.

### Fuchsia's exploratory arm read beside Chromium's (2026-11-01)

`# research(2026-11)`. Decision 5's second foreign arm (entry 2026-10-30, "Fuchsia's exploratory
arm wired"), read on Qt's 22 development partition runs: sibling minus Fuchsia on the likelihood
score, by relation chain (the Gerrit test read's unit) and by change, two Holm levels, bootstrap
seed 7 (`partition_pilot.py --hypothesis H2 --foreign-source fuchsia --exploratory`;
`partition-pilot-qt-foreignfuchsia-likelihood[-chains].json`, read with its 22 generation runs
beside it, so all 22 outcome-neutral batteries are recorded and hold). Chromium's development
pilot (2026-10-29) is set beside it. Development readings, exploratory, binding nothing:

| foreign arm | unit | estimate | 97.5% interval | 95% interval | reading |
|---|---|---|---|---|---|
| Fuchsia | chain | +0.0202 | [+0.0038, +0.0361] | [+0.0060, +0.0340] | supported at both |
| Fuchsia | change | +0.0202 | [+0.0044, +0.0357] | [+0.0066, +0.0335] | supported at both |
| Chromium | chain | +0.0107 | [-0.0041, +0.0248] | [-0.0023, +0.0229] | inconclusive at both |
| Chromium | change | +0.0107 | [-0.0030, +0.0243] | [-0.0013, +0.0227] | inconclusive at both |

Against Fuchsia, Qt's sibling adapter leads by about twice what it leads by against Chromium, and
the spread over runs is smaller (run SD 0.0083 against 0.0104). Neither upper bound is below δ
(0.0161), and a cell is read bounded only once its simulation is registered, which neither arm's
development read has. The registered contrast stays sibling minus Chromium; this reading moves no
registered decision. The second arm was registered so that a contrast holding against both a
browser and an operating system rests less on one domain (registered decisions, "A second foreign
organization for H2"). No artifact contrasts the two foreign arms with each other, so these reads
say nothing on whether the gap depends on the foreign organization. The pilot prints a sizing
(K = 10) because the reader always computes one; Fuchsia's read takes no K and no simulation, so
it is not used. The 22 generation runs stay on the cluster (Qt's generation text is not
published); the 22 likelihood rescorings are committed.

### Six-cell, s′ and calibrated H2 simulations: every detectable effect below δ, Wikimedia's s′ calibrated (2026-11-02)

`# research(2026-11)`. The simulations the 2026-10-30 decisions called for, each at its cell's
registered K (`partition_sensitivity.sbatch`, `CHAINS=1`, 1,000 trials and 4,000 null trials a
spread point, seed 43; a calibrated run draws 4,000 more null trials, one set fixing the critical p
and the other measuring the calibrated rate; logs in `datasets/logs/`, with the smoke runs' and
the 44 Fuchsia arm and scoring jobs' logs of 2026-11-01):

- H1 on the whole score at six cells (`RUN_TAG=rp1.0-cells6`, f33389c): OpenStack K = 10 (TIGRIS
  691135), Wikimedia K = 20 (691136), Qt K = 10 (691137). Each cell is sized at power
  0.95^(1/6) = 0.9915, so that all six pass together at 0.95 or more.
- H1 on the non-identifier score s′ at its s cell's K, pinned at 7a6e262 (tag `cluster-pin-7a6e262`):
  OpenStack (691146), Wikimedia (691147), Qt (691148). Wikimedia's null missed nominal (below), so,
  as registered, it was rerun calibrated (smoke 727472, full run 727473).
- H2, Qt against Chromium, at K = 40 calibrated (691131, f33389c), one cell at power 0.95.

At the 90% sizing bound, in nats per token (`scripts/log_tables.py sizing` prints this table;
`sensitivity` gives every spread point; the H1 figures are the six-cell column, and a calibrated
run's detectable effects are at its calibrated critical p):

| cell | K | detectable, 97.5% | detectable, 95% | null, 97.5% | null, 95% | critical p, 97.5% / 95% | calibrated null, 97.5% / 95% |
|---|---|---|---|---|---|---|---|
| H1 OpenStack, s | 10 | 0.0124 | 0.0115 | 0.0075 | 0.019 |  |  |
| H1 Wikimedia, s | 20 | 0.0080 | 0.0074 | 0.011 | 0.02475 |  |  |
| H1 Qt, s | 10 | 0.0085 | 0.0079 | 0.01175 | 0.025 |  |  |
| H1 OpenStack, s′ | 10 | 0.0096 | 0.0090 | 0.00875 | 0.01925 |  |  |
| H1 Wikimedia, s′ | 20 | 0.0077 | 0.0071 | 0.0155 | 0.02875 |  |  |
| H1 Wikimedia, s′, calibrated | 20 | 0.0078 | 0.0073 | 0.0155 | 0.02875 | 0.0105 / 0.0208 | 0.009 / 0.01825 |
| H1 Qt, s′ | 10 | 0.0054 | 0.0050 | 0.0115 | 0.02025 |  |  |
| H2 Qt vs Chromium, s, calibrated | 40 | 0.0109 | 0.0103 | 0.01325 | 0.0245 | 0.0121 / 0.0255 | 0.01125 / 0.02275 |

Every detectable effect is below δ (0.0161). `k_coverage.py --registered-runs` reads each s′ cell
and H2 at its registered K (`k-coverage-<org>-likelihood-split-other-chains.json`,
`k-coverage-qt-foreignchromium-likelihood-chains.json`). OpenStack's and Qt's s′ nulls hold nominal
at both levels, so neither is calibrated. Wikimedia's s′ null misses at both (0.0155 against
0.0125, 0.02875 against 0.025); its calibrated run puts the critical one-sided p at 0.0105 and
0.0208, and the calibrated rate on fresh null studies is 0.009 and 0.01825, inside 1.5α. H2's
critical p is 0.0121 and 0.0255, its calibrated rate 0.01125 and 0.02275. A critical p above α
does not loosen the test: the gate applies the smaller of α and the critical p
(`decomposition._critical_at`), so H2 at 95% reads at 0.025. Qt's whole-score null at
95% equals nominal (0.025), which the coverage rule's "no more often than nominal" admits; its K
stays the one fixed on 2026-10-22. Wikimedia's uncalibrated s′ run is committed beside the
calibrated one as the record of the miss; the cell reads the calibrated one. These sizings move no registered decision: each K and
calibration is the one the 2026-10-30 rules fix, and every cell can detect less than δ.

### Second raters for the label audit: a page that reveals nothing, and the read-back (2026-11-10)

The Stage 1 report reads one human against the model raters on OpenStack's 77 checked items
(2026-10-15). If lab members agree to label the same items, the audit also gets a human-to-human
figure. `label_audit_page.py --second-rater` builds their page from the agreement report: the
items the human checked from one organization (`label_audit_agreement.checked_items`, item-003
to item-153), in the same order and blinding. The builder reads no rater's labels, so the page
cannot show one; its practice item is the rubric's invented worked example. A rater may change
an answer until locking it; a locked answer is final, and a mis-click is marked as a slip beside
it, as in the human check. Each viewer's answers are stored under their own id
(`answers/<viewer id>/items/<item>`). The store's rules let only the artifact's owner read
`answers`, and each viewer read only their own and, when shared at Contributor or above, write
it.

The blinded batches were no longer on disk. They were rebuilt from the September check page's
embedded items, with the rater fields dropped. Rendering the check page again from the rebuilt
batches reproduces that page's items exactly, and its rater A labels match `label-audit-v2.json`
on all 383 scored items.

`label_audit_agreement.py --second-raters` reads the store's export beside the committed report.
Second raters are named L1, L2, ... in the order they first appear in an export, by first lock
within one, and keep their names in later exports; viewer ids are not
written. Every pair of readers is read on the items both answered: the five labels, valid
against the rest, and outside names. Each reading gives raw agreement with a Wilson interval,
and kappa and AC1 with bootstrap intervals. Each is read again without the items a slip
touches. No second rater saw a label, so no pair of theirs is read by halves. The human and the
model raters answered all 77 items, so their pairs are read on all of them and the model raters'
pairs are named "on checked items", as in
`label-audit-v2-openstack.json`, whose plain model pairs are on all 191. The read-back refuses
to write unless every human pair in that file but the halves of the check, and the model
raters' label pair, reproduce it. Where a statistic is undefined, as with one label throughout
a short prefix, the reading writes null for it and for any interval undefined on every resample.
A kappa or AC1 interval whose resamples all give one value (one or two shared items, or full
agreement) states no uncertainty and is also written null; the Wilson interval on raw agreement
is the reading there.

### The development pilots re-read with their registered sensitivities (2026-11-11)

`# research(2026-11)`. The four development pilots by relation chain
(`partition-pilot-{openstack,wikimedia,qt,qt-foreignchromium}-likelihood-chains.json`) were read
before their cells' simulations were registered, so they carried no bound and the reader, which
reads no cell bounded without one, gave Wikimedia's 97.5% cell "inconclusive" where the Stage 1
report applies its registered rule and reads it bounded (sphragis#253, 11-05 comment). Each is
read again on the same 22 runs, chains, levels, resamples and seed, with its cell's registered
simulation as `--sensitivity` at the registered spread target (H1 at six cells:
`partition-sensitivity-<org>-rp1.0-cells6-logprob_per_token-chains-k<K>.json`; H2 at one cell, its
K = 40 calibrated simulation). Qt's generation runs stay off the repository; they were linked
from the private data folder (`sphragis-data-local/full-text/qt-generation-runs/`) beside its
rescorings for the read, as for the first one, so its 22 batteries are read, and removed after.
Every estimate, interval and battery is unchanged; the reads now carry their
bounds, the bounded-test p (the share of draws at or above δ) and the four outcomes. Development
readings, binding nothing:

| cell | estimate | 97.5% interval, verdict, bound | 95% interval, verdict, bound | bounded-test p |
|---|---|---|---|---|
| OpenStack, H1 on s | +0.0231 | [+0.0082, +0.0400] supported, bound +0.0124 | [+0.0097, +0.0380] supported, bound +0.0115 | 0.8266 |
| Wikimedia, H1 on s | +0.0058 | [-0.0006, +0.0124] bounded, bound +0.0080 | [+0.0001, +0.0116] supported, bound +0.0074 | 0.0002 |
| Qt, H1 on s | +0.0101 | [+0.0031, +0.0181] supported, bound +0.0085 | [+0.0041, +0.0169] supported, bound +0.0079 | 0.0395 |
| Qt, H2 against Chromium | +0.0107 | [-0.0041, +0.0248] inconclusive, bound +0.0109 | [-0.0023, +0.0229] inconclusive, bound +0.0103 | 0.1957 |

Wikimedia's 97.5% cell now reads bounded, as the Stage 1 report reads it: its upper bound lies
below δ (0.0161) and its bounded-test p below 0.0125. No other verdict moves. The H2 cell is
calibrated only on a test read, whose K source carries its critical p; this read takes its bounds
alone. The reads were made with the code of sphragis#261 and #262 (`p_bounded`, H2's bounds
through `sensitivity_bounds(cell=)`).


### The development pilots carry the readings registered beside the cells (2026-11-11)

`# research(2026-11)`. The Stage 1 report registers four readings beside the verdicts that the
code did not yet compute (sphragis#253): check 2 on the crossed 95% interval (Outcome-Neutral
Tests), the change-averaged estimate (Estimand), H1 and H2 summed on the same resamples over H2's
K runs on C++, and H2 on s′ at its s level (Verdicts and Readings; Analysis). The four
development pilots by chain were read again with that code on the same 22 runs, chains, levels,
resamples and seed, Qt's generation runs linked from the private data folder for its batteries
and removed after, as on the same day's earlier re-read. Every field the pilots carried is
unchanged, the pooled draws bit for bit; the readings, development only and binding nothing:

| cell | pooled | change-averaged, 95% interval | check 2: own against base, 95% interval |
|---|---|---|---|
| OpenStack, H1 on s | +0.0231 | +0.0144 [+0.0041, +0.0257] | +0.4080 [+0.3619, +0.4537] passes |
| Wikimedia, H1 on s | +0.0058 | +0.0042 [-0.0012, +0.0098] | +0.4688 [+0.4315, +0.5087] passes |
| Qt, H1 on s | +0.0101 | +0.0097 [+0.0035, +0.0159] | +0.3904 [+0.3574, +0.4246] passes |
| Qt, H2 against Chromium | +0.0107 | +0.0084 [-0.0069, +0.0230] | +0.3904 [+0.3574, +0.4246] passes |

Qt's joint reading over H2's 22 development runs on its C++ examples: H1 on C++ +0.0087 [-0.0006,
+0.0212]; sum +0.0193 [+0.0072, +0.0322]; above zero H1 0.9642, H2 0.9471; runs 22, examples 425. H2
on s′ at its s levels: +0.0058; 0.975: [-0.0045, +0.0147] inconclusive; 0.95: [-0.0031, +0.0136]
inconclusive. Check 2 passes in every read, H2's included (its first 22 runs are Qt's H1 runs, so
the two read the same contrast); on the test window a failure would withdraw the organization. The
change-averaged estimate lies below the pooled one in every cell: changes with more examples carry
more of the pooled gain.

### H2 on s′ at K = 40 calibrated: below δ, so s′ binds H2 too (2026-11-13)

`# research(2026-11)`. AJ's B1 decision (2026-11-13, after an Opus and Fable 5.2 debate): register s′ as
H2's co-primary, each cell at power 0.95^(1/2), if H2's s′ cell simulated at K = 40 detects below δ and
its null holds or calibrates; otherwise s alone binds, with the simulated number as the reason.

H2's development pilot on s′ (`partition-pilot-qt-foreignchromium-likelihood-split-other-chains.json`,
the same 22 Chromium runs, chains and bootstrap seed 7 as the s pilot) reads +0.0058, inconclusive at
both levels, as the s pilot's `on_s_prime` reading of 2026-11-11 records; per-run sd 0.0060, 0.0076 at
its 90% upper bound. `partition_sensitivity.sbatch` with `FOREIGN_SOURCE=chromium CHAINS=1 RUNS=40
CALIBRATE=1 CELLS=1:2 SPREAD_TARGET=sizing_bound_90 CPU_ONLY=1`, pinned at 9749611, simulated the
registered spread point for s′ (TIGRIS 1002822) and s (1002823), 1,000 trials and 4,000 + 4,000 null
trials, seed 43. Seeds depend on the trial index only, so a point simulated alone reads as it does
beside the others: s at one cell reproduces +0.0109, the committed four-point run's figure. At the
sizing bound, 97.5%, in nats per token:

| cell | sigma_run | detects, 1 cell | detects, 2 cells | null FP | critical p | calibrated FP |
|---|---|---|---|---|---|---|
| H2 s | 0.0113 | 0.0109 | 0.0118 | 0.01325 | 0.0121 | 0.01125 |
| H2 s′ | 0.0057 | 0.0065 | 0.0070 | 0.011 | 0.0148 | 0.0095 |

Both two-cell detects are below δ (0.0161) and s′'s null holds nominal at 97.5% (at 95% it reads
0.027, calibrated 0.01875), so option 1 applies: s′ binds H2 beside s (papers B1 PR). The gate code
still reads H2 on s alone; it must bind s′ for H2 before the seal (follow-up issue). The four-point s′
run (1002824) is a record and changes nothing here.

### The gate binds H2 on s and s′; H2's s′ K source at K = 40 (2026-11-14)

`# research(2026-11)`. Issue #274, after the Stage 1 report's B1 change (papers 2f77b02: "each on s
and on s′"; H2's two cells at 0.95^(1/2)). `confirmatory_gate` now reads H2's s′ cell beside its s
cell, from its own test read (`partition_pilot.py --hypothesis H2 --metric logprob_per_token:other`,
registered by `coprimary_read(registered_read("qt", hypothesis="H2"))`, two cells per pair direction:
two against Chromium's pool, four were Qt and Chromium both admitted), and H2 passes only when every
cell passes at its Holm level. An s cell supported where its s′ cell is not reads as names for H2 as
for H1 (`h2_names`). The report no longer registers "H2 on s′ at its s level", so H2's s read no
longer computes that uncalibrated reading (`on_s_prime`) and the gate carries none; the development
pilots read before keep it as a record. `partition_sensitivity.py` reads H2's bounds at 1, 2 and 4
cells.

H2's s′ K source is the 2026-11-13 s′ simulation at the sizing bound read at K = 40
(`k_coverage.py --registered-runs 40` on `partition-pilot-qt-foreignchromium-likelihood-split-other-chains.json`
and `partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-other-chains-k40-calibrated-sizing_bound_90.json`;
no new simulation): `k-coverage-qt-foreignchromium-likelihood-split-other-chains.json`. Its null holds
at 97.5% and misses at 95%, so its critical p is calibrated, 0.0148 and 0.0241 at the two levels
(the 97.5% one above α, so the interval decides there), with calibrated rates 0.0095 and 0.01875 on
the second null half. H2's s K source keeps 0.0121 and 0.0255. The s′ cell reads its own; a test read
of s′ refuses a K source made on s.

On the 95% interval the same two-cell simulations detect +0.0110 (s) and +0.0065 (s′), both below
δ, beside the 97.5% figures of 2026-11-13 (`by_level` 0.95 of the two `-sizing_bound_90`
artifacts; PR #276 review, 2026-11-16).

The gate now holds H2 to its registered K (PR #276 review, 2026-11-16): `registered_read(org,
hypothesis="H2")` registers K = 40, and a test read of H2 on either score, or of any co-primary
score, is refused unless its K source records the coverage rule read at the read's own K
(`registered_runs`, which `partition_pilot.py` now copies into `k_from`). Before, an uncalibrated
H2 read at another K, with a K source and a simulation at that K, passed the gate. The committed K
sources all record it: H2's two at 40, and each H1 co-primary at its s cell's K.

### Planned before any run: check 5 on δ's plant, in each organization's languages (2026-11-16)

`# research(2026-11)`. Issue #277, after the Stage 1 review's S1 (2026-11-12): check 5 planted a
comment marker and δ's rate was read on a quote-style plant, so the instrument that showed
detection was not the one that set δ. AJ's decision (2026-11-14): register the code-level plant as
check 5 at a stated dose. Fixed here, before any run:

1. The plant (`placebo_corpus.py --plant-convention code`, tagged `-plantcode<f>`): each half its
   own quote style, half a single and half b double, on Python rows exactly as δ's plant
   (`planted.to_single`, `to_double`), and on PHP and JavaScript rows through pygments' lexers, on
   plain literals only (no quote, backslash or newline inside, and in PHP no `$`, which a
   double-quoted string interpolates). C++ has one string quote, so on C++ rows half a puts a space
   between a control keyword (`if`, `for`, `while`, `switch`) and its parenthesis and half b puts
   none (clang-format's `SpaceBeforeParens`, `ControlStatements` against `Never`). Every other file
   is left alone, and no literal or keyword pygments places inside a comment, another string, a
   template literal (outside an interpolation's code, `${}` in JavaScript and `{$}` in PHP) or a
   preprocessor line is rewritten. Both are house rules organizations hold: MediaWiki's PHP and
   JavaScript conventions prefer single quotes, and Qt's coding style requires the space.
2. The dose: f = 1.0, every refinement the plant can change, the dose δ's rate was read at
   (2026-10-16). Each half's realised share is read from its corpus manifest and reported.
3. The runs: each admitted organization's first ten admissible partitions at N = 1,850, training
   seeds 1 to 10, corpus v3, each chained `partition_run` -> `decoder_check` -> `likelihood_score`
   as the marker check's were. OpenStack's ten are the partitions and seeds of δ's ten quote runs,
   and at f = 1.0 the plant changes their Python rows exactly as δ's did
   (`test_the_code_plant_is_the_quote_plant_on_python_rows`).
4. The rule, the marker check's (2026-10-01): the plant is registered as an organization's check 5
   if all ten of its runs pass on s on both halves and every run's projected pass probability is at
   least 0.95. Otherwise nothing is registered for that organization until a decision is recorded
   here.

**Amended before any run was read (same day).** Two submissions were cancelled before any run had
written a result, and their partial corpora removed: at 4ed1226 (TIGRIS 1024798 to 1025134) and at
f7d81cf (1027588 to 1027677), each after an independent Opus review round found rows the plant
misread. A hunk opening inside a doc comment that holds an apostrophe made pygments pair the
comment's quote with the code's, so a rewrite changed a call's arguments (`foo('a', b, 'c')` became
`foo('a", b, "c')`); then a PHP 7.3 heredoc closer (`JSON,`) that pygments reads as code, and
contexts cut inside an unstarred comment or a template literal, still let a few rows through. The
plant now reads each hunk with the code before it (`context_before`) and leaves a hunk whole where
pygments may be misreading it: an error token anywhere in what it reads, a string across a line, a
quote after a letter or underscore, a block comment's `*` or `*/` outside a comment token, or what
pygments does not read (`<<<` in PHP, a C++ raw string). Over the local refinements of all three
organizations no changed row reads differently with its context and without it (the context only
adds refusals), and no comment-led line is changed. The share the plant can change moves little:
Wikimedia's PHP rows 1,244 to 1,203 and JavaScript rows 353 to 316, Qt's C++ rows 968 to 955. The
same commits read Java and C# rows with the C-family spacing, for the GitHub family's members (Qt's
50 Java and 6 C# rows and one of Wikimedia's take it too), and each half's manifest records the rows
that carry its convention beside those it changed, since a half whose convention is the
organization's own (Qt writes `if (`) changes few rows that all carry it. The 30 chains are
resubmitted at the fixed commit. The code registers the plant as check 5 with this entry; should the
rule in item 4 fail for an organization, that registration is withdrawn before the change is merged.

A third independent Opus round read every changed row outside Python (2,551 row-halves over the
three organizations' local refinements) with tree-sitter's grammars for C++, JavaScript, PHP, Java
and C#, the context and hunk parsed before and after the rewrite: each quote edit lies on a string
delimiter and each spacing edit between a control keyword and its parenthesis, and in 2,550 the
token sequences are the same but for the quotes or the whitespace edited (the one other is
tree-sitter misreading a URL as a comment after an error); the review's scripts are not committed,
so this reading is a review's, not an artifact. The limit it found stays: a hunk lying wholly inside
a comment or string that opens above its context and closes below it may show pygments nothing to
refuse, and no local row is one. On OpenStack the plant is δ's on every Python row and changes five
others (four JavaScript, one C++).

### Check 5 on δ's plant: registered on OpenStack and Wikimedia, not on Qt (2026-11-17)

`# research(2026-11)`. The 30 chains the entry above fixes ran at 32c14c5 (TIGRIS 1027701 to
1027791, each organization's ten `partition_run`, `decoder_check` and `likelihood_score` jobs
chained on `afterok`; `likelihood-partition-*-plantcode1.0-rp1.0.json`). `scripts/planted_check.py`
reads each organization's ten under item 4 (`planted-check-{openstack,wikimedia,qt}-code1.0.json`),
and `scripts/reading.py` prints them:

- OpenStack: 10 of 10 pass on s, projected pass min 0.9928 (floor 0.95). Registered.
- Wikimedia: 10 of 10 pass on s, projected pass min 0.9998. Registered.
- Qt: 9 of 10 pass on s, projected pass min 0.3535. **Not registered.** Partition 13 reads mixed:
  half b passes, and half a's estimate is −0.0043 [−0.0270, +0.0177].

Qt's table, from `reading.py --markdown` ("changed" is the share of the half's training examples
the plant rewrote, from its corpus manifest):

| partition | verdict | projected pass | half | estimate | interval | changed |
|---|---|---|---|---|---|---|
| p4 | pass | 0.9888 | qt-a | +0.0203 | [+0.0041, +0.0389] | 0.0017 |
| p4 | pass | 0.9888 | qt-b | +0.0784 | [+0.0463, +0.1159] | 0.0944 |
| p7 | pass | 0.9923 | qt-a | +0.0241 | [+0.0052, +0.0442] | 0.0039 |
| p7 | pass | 0.9923 | qt-b | +0.0481 | [+0.0291, +0.0694] | 0.1146 |
| p11 | pass | 0.9998 | qt-a | +0.0553 | [+0.0355, +0.0803] | 0.0053 |
| p11 | pass | 0.9998 | qt-b | +0.0513 | [+0.0237, +0.0814] | 0.1158 |
| p12 | pass | 0.9999 | qt-a | +0.0341 | [+0.0168, +0.0520] | 0.0013 |
| p12 | pass | 0.9999 | qt-b | +0.0727 | [+0.0494, +0.0993] | 0.1005 |
| p13 | mixed | 0.3535 | qt-a | -0.0043 | [-0.0270, +0.0177] | 0.0007 |
| p13 | mixed | 0.3535 | qt-b | +0.0449 | [+0.0259, +0.0640] | 0.0909 |
| p16 | pass | 0.9999 | qt-a | +0.0344 | [+0.0164, +0.0529] | 0.0022 |
| p16 | pass | 0.9999 | qt-b | +0.0582 | [+0.0360, +0.0840] | 0.1055 |
| p18 | pass | 0.9989 | qt-a | +0.0307 | [+0.0113, +0.0505] | 0.0032 |
| p18 | pass | 0.9989 | qt-b | +0.0735 | [+0.0504, +0.0986] | 0.1000 |
| p19 | pass | 0.9845 | qt-a | +0.0222 | [+0.0020, +0.0423] | 0.0019 |
| p19 | pass | 0.9845 | qt-b | +0.0584 | [+0.0379, +0.0824] | 0.0902 |
| p20 | pass | 0.9994 | qt-a | +0.0581 | [+0.0426, +0.0747] | 0.0035 |
| p20 | pass | 0.9994 | qt-b | +0.0528 | [+0.0232, +0.0872] | 0.1043 |
| p21 | pass | 0.9999 | qt-a | +0.0440 | [+0.0284, +0.0628] | 0.0015 |
| p21 | pass | 0.9999 | qt-b | +0.0684 | [+0.0352, +0.1076] | 0.0844 |

Half a's convention, `if (`, is the one Qt's coding style requires, so the plant rewrites between
0.0007 and 0.0053 of half a's examples, where it rewrites between 0.0844 and 0.1158 of half b's;
partition 13's half a has the fewest rewritten (3 of 4,492). Half a's estimate is not ordered by
that share across the ten (partition 12 rewrites 0.0013 and reads +0.0341), so the share alone
does not say why partition 13 fails, and no reading here is taken to say it. Under item 4 nothing
is registered as Qt's check 5 until a decision is recorded here, and the code's registration of
the plant for Qt is withdrawn before the change is merged.

### Decided: Qt's check 5 keeps the end-of-line marker; δ's plant is check 5 on OpenStack and Wikimedia (2026-11-17)

`# research(2026-11)`. AJ's decision on the entry above (2026-11-17, his words: "1, go with your
web researched recommendations for Qt"). This is a disclosed deviation from the 2026-11-16 plan,
which meant one plant for every organization's check 5. No pass rule changes: item 4's rule stands,
and each organization's check 5 is a plant that passed it.

- OpenStack and Wikimedia: check 5 is δ's plant, the code-level plant at f = 1.0, registered by
  item 4 on the runs above.
- Qt: check 5 is each half's own end-of-line marker (`# reviewed` or `# approved`, a comment in
  Python and a bare token in C++) in half its refinements, the deliberately artificial ceiling
  case (`planted.append_marker`), the plant Qt's check 5 was read on before (2026-10-18; TIGRIS 299002 to 299031). Those ten runs, read now by
  `planted_check.py` under the same rule, give `planted-check-qt-marker0.5.json`: 10 of 10 pass on
  s, projected pass min 1.0000. The code plant's reading on Qt (`planted-check-qt-code1.0.json`, 9
  of 10) is kept as the record of why.

Why Qt and not the rule: half a's C++ convention, `if (`, is the one Qt's coding style requires, so
the code plant rewrites between 0.0007 and 0.0053 of half a's examples. That is a difference of
degree: Wikimedia's half a, the quote style MediaWiki prefers, was rewritten in 0.0161 to 0.0320 of
its examples and passed. The share does not say why partition 13 failed (the entry above); it is
why no second code plant was tried on Qt. Qt's choice was made after δ's plant was read there, and
the marker's 10 of 10 on Qt was already known. Reading 9 of 10 as a pass would change the rule after
its result, the move a registration exists to prevent. A deviation stays legitimate when it is
disclosed and keeps the test's validity (Lakens, "When and how to deviate from a preregistration",
Collabra: Psychology 10(1), 2024; Willroth and Atherton, "Best laid plans: a guide to reporting
preregistration deviations", AMPPS 7(1), 2024). Stage 2 reviewers check that the outcome-neutral
conditions held and that deviations are reported (TU Delft Registered Reports guidelines; PCI RR
policies, rr.peercommunityin.org/about/full_policies). A new C++ plant in which neither half is
Qt's own was weighed and set aside: it would still not be δ's convention on C++, and no pair of
conventions Qt writes in neither form was found.

So on Qt the instrument that shows detection is not the one that sets δ, only that s sees an easy
artificial convention, and δ is carried furthest there (OpenStack's Python to Qt's C++); the Stage 1 report says so. The code registers
the plant per organization (`cells.registered_plant`: `PLANT_BY_ORG` holds Qt's marker at 0.5),
and `require_test_read` and `neutral.planted_convention` read each organization's own. Item 4
registers a plant only on an organization's own ten runs, so one never read under it (a GitHub
member; Chromium is a pool, never split) has none: `registered_plant` refuses it, and its test read with it, until its runs
are read and the decision recorded here (review round 2). So that decision leaves nothing open,
the order is fixed now, before any member's runs are read (review round 3): a GitHub replication
member, mostly Java or C#, where keyword spacing stands in for δ's quote style, takes δ's plant if
its ten runs meet item 4's rule; otherwise each half's end-of-line marker at 0.5 if its ten runs
meet the same rule; otherwise it is withdrawn as an apparatus failure, as a failed check 5
withdraws any organization; it applies to any organization not yet read. Qt's decision took this
order, though on Qt it was made after both plants had been read.

### SEELE panel on the MSR v4 hypotheses and abstract (2026-11-18)

A blind model panel read the v4 H1/H2 wording and the abstract; this is its record, moved from the
private fleet briefing. 3 seats voted, from 2 model families (anthropic, google). SOUND ONLY: the seat answered. NO SIGNAL: it did not, and the table says why. No seat saw another seat's answer or knew who wrote a candidate, and neither did the chair.

| Seat | Model | Round 1 | Round 2 |
|---|---|---|---|
| SEELE 01 | fable (chair: no seat, no vote) | - | ruled |
| SEELE 02 | Claude opus | SOUND ONLY | SOUND ONLY |
| SEELE 03 | Claude sonnet | SOUND ONLY | SOUND ONLY |
| SEELE 04 | agy (fleet delegate), gemini-3.8-flash-high | SOUND ONLY | SOUND ONLY |
| SEELE 05 | copilot (fleet delegate) | NO SIGNAL (exit 1: Copilot `status=limit` after 9 s) | - |

#### The chair's ruling

**Recommendation: make the listed changes, 3 of 3.** The chair: make the listed changes.

**G. In the Section III hypothesis block, replace "H2 (organization beyond its projects): dorg (O) > 0" with "H2 (Qt beyond its projects, against Chromium): dorg (Qt) > 0". The "(Qt carries style beyond its projects)" in the abstract and the RQ1 wording stay as they are. The words added to the display line are offset by dropping "organization" and "O", so the net length is about the same. If a line runs over, cut "each on s and on s′" to "on s and s′".**

Amended by the chair (the seats did not vote on this wording): **In the Section III hypothesis block, replace "H2 (organization beyond its projects): dorg (O) > 0" with "H2 (Qt beyond its projects): dorg (Qt) > 0". Nothing else in the block, the abstract or RQ1 changes; ", against Chromium" is left out because RQ1 two lines above ("Qt, against Chromium") and the paragraph after the block ("P is Chromium") already name the foreign pool, and the shorter label makes the line shorter than the current one, so no cut elsewhere is needed.**

The chair's pick is also the vote's winner.

Why: The brief itself checks lead 2 and finds it partly real: the RQ, abstract, following paragraph, Table II and the external-validity threat all scope H2 to Qt against Chromium, while the one display line a PC member scores under "clearly stated hypotheses" and "tests that can test the stated hypotheses" reads a generic O. G is the only candidate that fixes a visible inconsistency rather than polishing an already-conventional text, and all three ballots placed it first. The candidate's own length fallback does not work (shortening the separate "each on s and on s′" line frees no space if the H2 line itself wraps), and SEELE 02 and SEELE 03 both named the wrap as their objection, so the amendment drops ", against Chromium" to make the fix length-negative while matching the abstract's existing label "Qt carries style beyond its projects".

#### The vote

| | Candidate | Points | First choice | Rejected by | Average from other seats | Proposed by |
|---|---|---|---|---|---|---|
| G | In the Section III hypothesis block, replace "H2 (organization beyond its projects): dorg (O) > 0" with "H2 (Qt beyond its projects, against Chromium): dorg (Qt) > 0". The "(Qt carries style beyond its projects)" in the abstract and the RQ1 wording stay as they are. The words added to the display line are offset by dropping "organization" and "O", so the net length is about the same. If a line runs over, cut "each on s and on s′" to "on s and s′". | 18 | 3 | 0 | - | SEELE 03, SEELE 04, SEELE 02 |
| F | In the abstract's Objective, replace "splitting each organization's projects in half many times" with "splitting each organization's projects in half 10 to 40 times" (same length). | 11 | 0 | 0 | 4 | SEELE 02 |
| I | In Section III, replace "Rationale for H1 : Conventions are kept by the people who work on the same code, so style should stay with the code it was learned on." with "Rationale for H1 : Conventions are local to a codebase [1], so style should stay with the code it was learned on." (shorter, so it frees space; [1] is already cited). | 11 | 0 | 0 | 3 | SEELE 02 |
| A | In Section IV-B (Sample size), replace "for 95% jointly" with "for at least 95% jointly". | 7 | 0 | 1 | 2 | SEELE 03 |
| C | In Section III, replace "H1 (half-split): dproj (O) > 0" with "H1 (half-split, each admitted O): dproj (O) > 0". | 7 | 0 | 0 | 3 | SEELE 04 |
| D | In the abstract, replace "Whether an organization, a set of repositories under one review culture, carries learnable conventions beyond its projects is untested." with "Whether learned conventions attach to a project group, extend across an organization, or transfer at all is untested.". | 7 | 0 | 2 | 1 | SEELE 04 |
| H | In Section III, replace "Rationale for H1 : Conventions are kept by the people who work on the same code, so style should stay with the code it was learned on." with "Rationale for H1 : Developers on the same code share review conventions [1], [5], so style stays with the code it was learned on.". | 2 | 0 | 2 | 0 | SEELE 04 |

Points are Borda points (a first place among k candidates is worth k-1, a last place 0). "Average from other seats" leaves out the ballot of each candidate's own author.

- Agreement among the seats (Kendall's W, 0 to 1): 0.60 (partial agreement).
- The clerk merged B into G before the vote: In Section III, replace "H2 (organization beyond its projects): dorg (O) > 0" with "H2 (organization beyond its projects, Qt): dorg (Qt) > 0".
- The clerk merged E into G before the vote: In the displayed hypothesis block (Section III), replace "H2 (organization beyond its projects): dorg (O) > 0" with "H2 (Qt beyond its projects): dorg (Qt) > 0, P = Chromium" (keep the subscript as typeset; the line stays no longer, so no page cost).

#### Proposed changes (no seat rejected these)

| | Change | Raised by | Points | Why it helps |
|---|---|---|---|---|
| G | In the Section III hypothesis block, replace "H2 (organization beyond its projects): dorg (O) > 0" with "H2 (Qt beyond its projects, against Chromium): dorg (Qt) > 0". The "(Qt carries style beyond its projects)" in the abstract and the RQ1 wording stay as they are. The words added to the display line are offset by dropping "organization" and "O", so the net length is about the same. If a line runs over, cut "each on s and on s′" to "on s and s′". | 3 of 4 | 18 | This serves the call's criterion that hypotheses be clearly stated and logically matched to the test. The displayed H2 is generic, but the study tests it only on Qt's C++ against Chromium, and every other organization's dorg is exploratory. A PC member checking the statement against the design would otherwise see a mismatch. The change makes the statement agree with the text that follows it and alters nothing that is tested. |
| F | In the abstract's Objective, replace "splitting each organization's projects in half many times" with "splitting each organization's projects in half 10 to 40 times" (same length). | SEELE 02 | 11 | "Many times" is the only vague quantity in a confirmatory abstract, while K is fixed in advance at 10 to 40 runs per cell (Table II, Section V-A); the concrete range tells a PC member at once that run-to-run variation is planned and bounded, which supports the soundness and replicability criteria and states no result or pass rule. |
| I | In Section III, replace "Rationale for H1 : Conventions are kept by the people who work on the same code, so style should stay with the code it was learned on." with "Rationale for H1 : Conventions are local to a codebase [1], so style should stay with the code it was learned on." (shorter, so it frees space; [1] is already cited). | SEELE 02 | 11 | The current people-based rationale clashes with Section VII's report that 97% of OpenStack's and 93% of Wikimedia's development examples share a reviewer with the sibling half, and it is the only rationale with no evidence behind it; a code-based, cited rationale fits that overlap and the H2 rationale (shared reviewers and tooling), which serves "the logic, rationale, and plausibility of the proposed hypotheses". |
| C | In Section III, replace "H1 (half-split): dproj (O) > 0" with "H1 (half-split, each admitted O): dproj (O) > 0". | SEELE 04 | 7 | This serves the methodological clarity and replication criteria by explicitly identifying H1 as an intersection-union test across all admitted organizations rather than an aggregate pooled contrast, aligning the hypothesis with the pre-specified family-wise pass rule. |

#### Your call (the seats split)

- **A.** In Section IV-B (Sample size), replace "for 95% jointly" with "for at least 95% jointly". Raised by SEELE 03; rejected by 1 of 3. SEELE 04: Provides a technically precise power lower bound under positive correlation, but falls outside the brief's scope of Section III and the abstract while consuming space for an inconsequential nuance.

#### Declined (a majority rejected these)

- **D.** In the abstract, replace "Whether an organization, a set of repositories under one review culture, carries learnable conventions beyond its projects is untested." with "Whether learned conventions attach to a project group, extend across an organization, or transfer at all is untested.". Raised by SEELE 04; rejected by 2 of 3. SEELE 02: Strength: it mirrors the title's three-way question and is shorter. Weakness: it drops the abstract's only definition of "organization", which the gap statement needs, and "transfer at all" blurs the construct. It reads as different, not better. SEELE 03: Shorter and echoes the RQ's three-way framing; it drops the in-line definition of "organization", so the abstract stops being self-contained, and "transfer at all" adds a vague claim.
- **H.** In Section III, replace "Rationale for H1 : Conventions are kept by the people who work on the same code, so style should stay with the code it was learned on." with "Rationale for H1 : Developers on the same code share review conventions [1], [5], so style stays with the code it was learned on.". Raised by SEELE 04; rejected by 2 of 3. SEELE 02: Strength: it tries to ground H1's rationale in citations. Weakness: citing [5] contradicts Section II, which says [5] shows conventions "by example, not measurement". "stays" also states the expected finding as fact, and the change lengthens a full page. SEELE 03: Adds a citation to the rationale line; the added [5] (Code2LoRA) does not plainly support "developers share review conventions", so it risks a miscitation flag, and it is longer.

#### The strongest objection to the pick

- The chair: Writing Qt into the formal display puts in the headline that the organizational hypothesis rests on one organization pair, which may lead a reviewer to question H2's importance or generality more than the generic O did (SEELE 04, SEELE 02); and SEELE 03 notes dorg(Qt) departs from the general-O notation used for the contrasts and Table III, so a reader could take it as dropping the exploratory organizations, though the preceding paragraph keeps dorg(O) defined for them.
- SEELE 02, which ranked it first: Naming Qt and Chromium in the H2 display makes it plain that the organizational hypothesis rests on one organization pair, which may invite a reviewer to question its importance or generality more than the generic O did. Also, if the display line wraps, the cut to "on s and s′" must hold, or the change costs space the page does not have.
- SEELE 03, which ranked it first: [G] makes the H2 display line differ from the general-O notation used in Table III and the contrasts, and a reviewer could read dorg(Qt) as dropping the exploratory organizations. The added words may also overflow a line in a layout with no slack.
- SEELE 04, which ranked it first: Scoping H2 explicitly to Qt and Chromium in the formal hypothesis display makes the narrow single-organization confirmatory scope immediately obvious, potentially prompting reviewers to question the study's external validity. It also creates an asymmetry with H1, which remains stated over general admitted organizations.

### The study runs under its OSF registration; the seal opens at the fetch horizon (2026-12-08)

This entry records a change of route and what it costs, so the paper can report it as the first
deviation from the registered plan. The Stage 1 report was registered unchanged on OSF on
2026-12-03 (https://osf.io/jhnva, embargoed to 2030-12-02), pinned to this repository at
f0a17f0. On 2026-12-08 AJ chose to run the study now under that registration and report it in a
regular research track rather than through a registered-report track. The venue, dates and
fallback are in the ROADMAP.

**What the registered plan said opens the seal, and what replaces it.** The plan says the test
window "will be fetched only after in-principle acceptance, as its fetch timestamps will show",
and, separately, that it "will be fetched at least three months after it ends". A regular track
gives no in-principle acceptance, so the first trigger can never fire. The replacement keeps the
second: the seal opens at the registered fetch horizon, once a dated OSF update recording the
change and its reason is filed on the registration before any fetch. AJ files that update.
Reported as Willroth and Atherton's template asks (AMPPS, 2024,
doi:10.1177/25152459231213802), it is a change of procedure, made before the test window was
fetched or read.

**The horizon is 2027-02-01, not 2027-01-01.** The code's earlier comment put the horizon at
"2026-10 plus three months", 2027-01, and the projection that sized every cell counts the
changes updated through 2027-01: its `fetch` field names the last month collected. A month is
whole only once it has ended, and the plan's words, three months after the window ends on
2026-11-01, give the same date. So `fetch` now refuses every test-window month before
2027-02-01 in UTC, the zone of Gerrit's timestamps. Before this change the horizon was a
constant no code read, and the seal opened on any truthy `accepted_at`.

**What the code does now** (issue #299). `windows.fetch_horizon()` derives the date from the
window's end and `FETCH_HORIZON_MONTHS`, which `project_windows.py` now imports instead of
repeating. `split.seal_refusal` opens the seal only when an opener holds a real `YYYY-MM-DD`
date between the earliest day it could have happened and today (`accepted_at` from the Stage 1
submission, 2026-11-20; `osf_update_at` from the registration, 2026-12-03), and today has
reached the horizon. A future date, a slipped year, a timestamp or a non-date opens nothing.
Every mutant of those conditions fails a test but one: `fullmatch` weakened to `match`, which
is equivalent, since `date.fromisoformat` refuses any suffix.

**What the route gives up.** Three things, stated here so the paper states them too. First, the
null-result guarantee: in-principle acceptance would have committed the journal to publish a
null finding if the protocol was followed, and a regular track judges the results, so a clean
null now has to win review on its own. Second, the registered-report route for this study, for
good: every such track requires Stage 1 before data collection, and the fetch ends that. Third,
easy anonymity: the target review is double-anonymous, so the paper links an anonymous export of
this repository and withholds the named registration until after review. What the registration
still gives is a dated plan whose hypotheses, pass rule and analysis code were fixed before the
test window was fetched, with that window defined by its query bounds and filters.

### The seals record the filed OSF update; Apache's test window is projected, .NET's refused (2026-12-22)

**The seals.** The OSF update that moves the test window's trigger from in-principle acceptance to
the registered fetch horizon was filed and approved on OSF on 2026-12-19 (https://osf.io/jhnva;
entry of 2026-12-08). `seal.json` now stands beside the corpus of each organization the study reads,
OpenStack, Wikimedia, Qt (its granted corpus), Apache and .NET, with `osf_update_at` 2026-12-19 and
the window's definition: changes merged, created from 2025-11-01 and before 2026-11-01. Nothing
opens before 2027-02-01: `split.seal_refusal` still answers with the horizon, and a test holds the
seal of every admitted organization and member to it. The registration's own seal hash is the hash of a test split with nothing in
it, as each frozen manifest records; the hash in `seal.json` is the definition's. Chromium,
LLVM, Grafana and Qt's corpus from before its grant have no seal, so theirs stays locked. No
test-window data has been requested or read.

**Near-duplicate removal compares only the pairs that can match.** `dedup` compared every example
with every one kept. On Apache's thirteen months, the largest corpus here, that took about 100
minutes on the collecting machine, and every partition run repeats it on its GPU node, with twelve
more months to come from the test window. `dedup.first_of_near_duplicates` now compares two
examples only when they share one of their rarest shingles, which any pair at the registered
Jaccard 0.8 must (prefix filtering: Chaudhuri, Ganti and Kaushik, ICDE 2006; Bayardo, Ma and
Srikant, WWW 2007). The rule and the threshold are unchanged, and so is every decision: run over the refined
examples of all five corpora the study reads (Apache, .NET, OpenStack, Wikimedia, Qt), it gives the
example hash and count of every window in each frozen manifest (Wikimedia's is held locally), and the same removals by stage. A
test holds it to comparing every pair on generated examples. Apache's dedup now takes about 37
seconds on the same machine.

**The test-size projection reads GitHub's rows.** A simulation takes its cell's projected test size
from `project_windows.py`, whose capture model reads each change's last update, the date a Gerrit
month is listed by. A GitHub month lists the pull requests merged in it, and its rows carry no
update date, so the model now takes the merge month from the snapshot that lists it: the same
quantity, what the collection boundary selects on.

**The same for the leakage reading.** `neutral.closest_training_match`, which outcome-neutral check
4 and `window_report.py` read, compared every held-out example with every training one. It now
compares it only with those sharing a shingle, which alone can be similar at all. A test holds it
to every pair, and .NET's window report is the same read either way.

**Apache's test window is projected; .NET's is refused.** `project-windows-{apache,dotnet}-v3.json`,
from `window-report-{apache,dotnet}-v3.json` on the frozen corpora:

| | train changes | a month, uncensored | dev predicted | dev actual | miss | test window |
|---|---|---|---|---|---|---|
| Apache | 11,414 | 1,158.7 | 1,803 | 1,779 | +1.3% | 13,795 changes projected |
| .NET | 2,847 | 290.5 | 453 | 385 | **+17.8%** | none: past the 15% tolerance |

.NET's miss is its own, not the reading's: the same code misses Apache by 1.3%, and .NET's monthly
changes run lower over the last collected months, so its training rate could overstate the sealed
window, which is what the tolerance refuses (entry of 2026-10-01). **Consequence:** .NET has no
planned test size, `partition_sensitivity.py` refuses to simulate it, and its K under the coverage
rule and its registered bound cannot be fixed until the size has a rule. No rule was added here and the
tolerance was not moved. A rule is proposed, not in force, in
`docs/superpowers/specs/2026-12-22-dotnet-test-size-proposal.md`. Its pilot runs and check 5 do not
need the size.

**Apache costs far more to read than any Gerrit organization.** A decoding pass scores the base
model and two adapters on both halves' windows. Qt's twenty planted runs put a generation at 1.2 to
2.1 seconds, from the gap between a partition result and its rescoring, queue wait included; its
pilot runs' gaps are longer, 3.3 seconds or more, and cannot be told from waiting. At the planted
runs' rate Apache's development window (3,699 examples) takes roughly four to seven hours
a pass, past `decoder_check.sbatch`'s three-hour limit, so its pilot is submitted with longer
limits. Its projected test window, at the development window's examples a change, is about 29,000
examples: roughly 29 to 51 hours a pass, two passes a run, for each of its K runs. That is an
estimate, to be replaced by the pilot's own accounting before the test runs are planned.

**Corrected in the dataset page.** It said every host was read at the pace its robots.txt or terms
set. OpenStack's corpus was not: its thirteen months were collected on 2026-09-15, faster than that
host's crawl delay (entry of 2026-09-23, "A rebased test reached chromium-review"), before the code
enforced one, and every later version of the corpus was cut from those snapshots offline. It has not been
collected again. The registered report's ethics paragraph and registered-decisions already said so.

### The loader asks the seal, and the fetch ends where the window does (2026-12-22)

Issue #314. The review of #302 ran a Gerrit organization's test read end to end on made-up data and
found where it would stop or go wrong. This closes the parts the registered design already settles;
no sealed data was read and no rule was added.

- **The seal is asked where examples are loaded.** `corpus/load.py` refuses a corpus, or a file cut
  from one, that holds a change created from 2025-11-01 while the seal of the corpus it was fetched
  into is closed. Until now the analyses that load every row did not ask (`data_audit.py`,
  `training_size.py`, `admissible_partitions.py`, `split_criteria.py`, `partition_sensitivity.py`
  and `foreign_pool_coverage.py` among them). A file that names no source and holds such a row is
  always refused.
- **The fetch has an upper creation bound.** The window is registered as changes created from
  2025-11-01 and before 2026-11-01. Its stragglers come from the months after it, which list later
  changes too, and the corpus would refuse to load with one of those in it. Every route now drops
  them and records how many (`created_after_windows`).
- **A corpus file with a test-window example is never trained on, the seal open or not.**
  `project_corpora.py` and `calibration.py` leave the window out of the corpora they cut, and every
  script that trains on a corpus file, or checks one before training, reads it through one function
  that refuses such an example (`load.training_file_rows`; the foreign pool through
  `holdout.cleared_pool`, which refuses the same). The registered runs read their windows another
  way, and the third open item below is about them.
- **The label audit and the dataset funnel read the window once its seal opens.** Both refused it
  for good.
- **A run tag may not have `test` as one of its parts** (`test`, `v3-test`): `-test` marks a read of
  the test window.

**Open, and not decided here.** Each is to be fixed, dated and recorded before the fetch.

1. A fetch can change the earlier windows: it also returns late changes to them, and deduplication
   runs over the whole corpus, so test changes alone can move which earlier examples it keeps.
2. Test changes have no relation chain in the committed files, whose digest K and the bounds record.
3. A Change-Id can return. A change goes whole to the window of its earliest example, so a
   test-window cherry-pick that reuses an earlier change's Change-Id would join that change's
   window. If that is training, with the seal open a registered run could train on it. Until the
   seal opens the loader refuses the corpus, so this cannot happen now.

### The GitHub members' AI trailer: whose message counts, fixed before any member result (2026-12-22)

Issue #313. **Clarification, dated before any member's result was read.** The registered sensitivity
drops examples "whose change's merged commit message carries an AI trailer naming a tool"
(registered decisions). A Gerrit change lands as one commit, so the words have one meaning there. A
pull request can land three ways, and GitHub's `merge_commit_sha` names a different commit in each:
the merge commit, the squashed commit, or, after a rebase, "the commit that the base branch was
updated to" (docs.github.com, REST pulls, read 2026-12-22).

**One definition for all three:** a pull request is flagged when any commit that carried its change
onto the base branch has a trailer naming a tool. That is the one commit of a squash, and the pull
request's own commits when a merge commit or a rebase put them there. The merge commit's own message
("Merge pull request #1 from ...") carries no commit's trailers. A replayed commit keeps its
author date and a squash is authored when it is merged, which is how the script tells the two apart.
GitHub does not document that, so it was checked against the base branch's history: on 204 pull
requests of 2 to 30 commits (84 rebases, every one .NET has of that size among them, and 120
squashes) and on the 7 others of several commits where comparing messages gives another answer. On 210
the history agreed with the author date: all of a rebase's own commits stand in it, merges of the base
branch aside, and none of a squash's. On the last, `apache/nuttx#16838`, one of its two commits does,
so it is read as a rebase but not confirmed; it names no AI tool either way. The message was wrong on
the other 6.

Two other counts are reported beside it: the literal reading, the message of the commit
`merge_commit_sha` names, and the widest, any commit of the pull request, landed or squashed away.

| Examples flagged | held | **registered reading** | the merged commit alone | any commit |
|---|---|---|---|---|
| Apache, development | 3,699 | **76** (2.1%) | 73 | 97 |
| Apache, training | 28,988 | 106 (0.4%) | 104 | 164 |
| Apache, pilot | 3,017 | 1 | 1 | 1 |
| .NET, development | 752 | **37** (4.9%) | 30 | 77 |
| .NET, training | 6,266 | 111 (1.8%) | 98 | 172 |
| .NET, pilot | 734 | 0 | 0 | 0 |

`ai-trailers-{apache,dotnet}.json`, made by `scripts/github_merges.py`. It asks GitHub for the pull
requests the frozen windows hold, by number and under the seal, and keeps the kind of each trailer
and the tool it names, never a message. A pull request that could not be read is counted as unread,
never as naming nothing: eight of Apache's that GitHub no longer serves, one whose merged commit it no
longer names, and the longest ones, since GitHub lists at most 250 of a pull request's commits
(docs.github.com, REST pulls). That leaves unread 2 of Apache's pilot examples, 136 of its training
examples (21 changes) and none of its development, and of .NET's 1 training example and 7 development
ones (one change). A pull request read in part is still flagged when what was read names a tool.
Trailers are voluntary, so none of these bounds the use of AI tools.

**The backport sensitivity does not carry over as registered.** Its rule calls a change a backport when
every copy of its Change-Id sits on a branch named as the Gerrit hosts name theirs. A GitHub
cherry-pick is a new pull request that shares no id with its original, so the rule could only read the
branch name, and the names differ. Its pattern matches none of the 7,752 .NET examples held, though some
sit on release branches (`release/9.0`), and 239 of Apache's 35,704 (34 pilot, 183 training, 22
development), on branches such as `2.1` and `4.20`. A GitHub listing is therefore refused by
`backports.branches_by_change` and left out of a member's listing by `sensitivity_ids.py`, so a test
read without a rule stops instead of removing nothing and saying so.

### Four steps the registered plan does not settle, decided before any test data is requested (2026-12-22)

`# research(2026-12)`. The study was registered on 2026-12-03 (https://osf.io/jhnva). Running its
pipeline on development data showed four steps its text leaves open. The author decided all four on
2026-12-22. They are in the registered decisions under "Added after registration", with their weak
points, and go into one OSF update before the test window is fetched. No test data has been requested
or read, and nothing yet relies on them: no simulation of .NET has run, `sensitivity_ids.py` still
refuses a GitHub backport listing, and the two rules on test examples are not in the code on `main`.

**1. .NET's planned test size: 2,925 changes.** From `project-windows-dotnet-v3.json` and the same
capture model:

| rate from | changes | captured | months | a month | twelve test months, 98.8% captured, rounded down |
|---|---|---|---|---|---|
| training (refused: 17.8% over development) | 2,847 | 98.0% | 10 | 290.5 | 3,445 |
| development (adopted) | 385 | 78.1% | 2 | 246.6 | **2,925** |

The bound is simulated at 2,925. K is the larger of the coverage rule's at 2,925 and at 3,445, because
a smaller window is the cautious choice for the bound and the lenient one for K. The reasons, the
limits and what happens if arrivals move are in
`docs/superpowers/specs/2026-12-22-dotnet-test-size-proposal.md`.

**2. Backports on GitHub.** A branch is named for a release when it matches the registered Gerrit
pattern (`backports.BACKPORT`, case kept, printed here as it stood on 2026-12-22):

```text
^(?:stable(?:/|-|$)|unmaintained/|bugfix/|release_[\d.]+$|r/stx|(?:fundraising/)?REL\d|(?:deploy/)?wmf/|wmf_deploy$|deployment$|\d+(?:\.\d+)+$|lts-\d|qds[/-]\d|(?:dunfell|gatesgarth|hardknott|honister|kirkstone|langdale|mickledore|nanbield|scarthgap|styhead|walnascar|whinlatter|wrynose|blacksail|garburn)$)
```

or, ignoring case, one of these:

```text
^(?:release|branch|stable|support|maintenance|servicing|rel)[-_/](?:[a-z]+-?)?v?\d
^\d+(?:[._]\d+)*[._]x$
^[a-z][\w./-]*-\d+(?:\.\d+)*\.x$
^(?:[\w-]+/)?v\d+-\d+(?:-(?:stable|test))?$
^vs\d+\.\d+$
^dev/\d+\.\d+$
^\d+\.\d+-dev$
^ozone-\d
```

A commit title says a branch was merged back when one of these, ignoring case, finds a release-named
branch other than the default:

```text
Merge (?:remote-tracking )?(?:branch(?:es)? )?'(?:origin/|upstream/|apache/)?([\w./-]+)'
from [\w-]+/merge/([\w./-]+?)-to-
^Merge (?!pull request)(?:origin/|upstream/|apache/)?([\w./-]+)(?: |$)
```

The rule leaves out, on the frozen windows:

| | examples read | match the Gerrit pattern | on a release branch, off the main line | kept: merged back | left out |
|---|---|---|---|---|---|
| Apache, pilot | 3,016 | 34 | 50 | 38 | 12 (10 changes) |
| Apache, training | 28,967 | 183 | 338 | 192 | 146 (90 changes) |
| Apache, development | 3,699 | 22 | 38 | 15 | 23 (12 changes) |
| .NET, pilot | 734 | 0 | 19 | 16 | 3 (3 changes) |
| .NET, training | 6,266 | 0 | 175 | 109 | 66 (26 changes) |
| .NET, development | 752 | 0 | 42 | 33 | 9 (7 changes) |

The main line is the default branch or the one most of the frozen examples were merged into. The
second, which is none on a tie, keeps 75 examples that have no other reason to be kept. 40 are on
cassandra-java-driver's `4.x`, a development line. 16 are on syncope's `3_0_X`, beside a newer
`4_0_X`, and may be backports. Six are .NET's, all in development: `windowsdesktop`
holds 10 examples, 6 of them on `release/10.0`, from two pull requests.

22 Apache examples, none in development, are not read here: GitHub no longer returns their pull
requests. The commit titles of 2024-10-01 to 2025-10-31 on each repository's default branch, as it
stood on 2026-12-22, were read for every repository the frozen windows hold, 551 of Apache's and 108
of .NET's, each to its first page with a merge back or to the end. These merge a release branch back:

- .NET, 11: aspnetcore, command-line-api, dotnet-docker, efcore, extensions, fsharp, maui, msbuild,
  roslyn, sdk, workload-versions.
- Apache, 28: accumulo, accumulo-testing, answer, brpc, cloudstack, cloudstack-documentation,
  felix-dev, fesod, fineract, grails-core, grails-data-mapping, grails-doc, grails-forge, grails-geb,
  grails-gradle-plugin, grails-gradle-publish, grails-profiles, grails-spring-security, grails-views,
  guacamole-client, guacamole-manual, guacamole-server, logging-log4j-transform, logging-log4j2,
  shardingsphere, struts, thrift, tinkerpop.

The author decided on counts made from a shorter list, 8 of 17 .NET and 11 of 52 Apache
repositories, those with an example on a release-named branch off the main line. The full list changes
none of the counts.

One title is enough, and for 22 of the 39 repositories the page that stopped the read held one or
two. Those titles were read by eye. Two name branches that do not look like release lines: felix-dev's
`maintenance/FELIX-6774-IT-demonstrating-the-issue` and fesod's `feature-1.x`. Neither repository
holds a frozen example on a release branch, so no count depends on them, and the pattern was not
changed. The list goes into an artifact with the code that applies the rule.

Chakroborti et al. 2022 (arXiv 2204.03764) describe tools that take a pull request from one branch to
another as a backport, and call them logic-based; their own dataset matched the word "backport".
.NET's library servicing guide names its servicing branches `release/X.0`. No source was found for
the merge-back condition, which is the registered rule for Qt.

**3. Deduplicating test examples.** They are judged against the frozen windows and earlier test
examples, and no frozen example moves. The registered text says deduplication "keeps the earliest
copy", which is the frozen one. Allamanis 2019 (arXiv 1812.06469) asks that training and test be
disjoint, which this keeps. Lee et al. 2022 (arXiv 2107.06499) kept the test copy instead, which a
frozen training window rules out. With development standing in for test the rule leaves out 49 of
OpenStack's 564 examples, 21 of Wikimedia's 768, 55 of Qt's 865, 117 of Apache's 3,816 and 37 of
.NET's 789.

**4. A reused Change-Id.** The test-window copy joins neither window and is counted; the frozen change
is unchanged. The registered text says no Change-Id straddles a boundary. No source was found on
reused Change-Ids. Across the training and development boundary the rule leaves out one of Qt's 865
examples and none of the other organizations'.

**How they are reported.** Willroth and Atherton 2024 (doi:10.1177/25152459231213802) give unregistered
steps their own place beside deviations, and ask for the reason and the timing of each. OSF's help
page says changes to a registration "should be implemented only to reflect events outside your
control or include unexpected anomalies", and asks for a written justification. The update therefore
describes these as gaps found while testing the pipeline, and states all four in its text, since no
file can be added during an update.

### .NET's planned test size, from the committed rule (2026-12-22)

Issue #312, step 1 of the entry above. `project_windows.py` now sizes a replication member whose
training rate is refused from its development window's own rate, and keeps the refused rate's size
beside it. Run on .NET's frozen corpus (`project-windows-dotnet-v3.json`):

| rate | changes a month, uncensored | planned test changes |
|---|---|---|
| development, 385 changes over 2 months | 246.6 | 2,925 |
| training, refused at +17.8% on development | 290.5 | 3,445 |

Such a member's K is accepted only from null simulations at both sizes, the larger K taken, and the
test read and the replication gate refuse a K or a bound that does not say which sizes it was
simulated for (`k_coverage.py --refused-grid`, `cells.require_both_sizes`). The bound is simulated at 2,925. The Gerrit
organizations' K artifacts and gates read as before. No K or bound for .NET exists yet: its pilot
runs are queued.

### The test fetch joins the frozen windows without moving them (2026-12-22)

Issue #314, the open items of "The loader asks the seal" (2026-12-22). The code still rebuilt the
earlier windows from every month held, so a later fetch could have changed them.

- **Late changes join no window: a clarification, dated before any test data was read.** It reads two
  registered sentences: "A change open at collection is missing", and "Freeze by digest every pre-test
  window, admissible split and foreign pool". The test fetch also returns changes created before
  2025-11-01 that settled after collection. They stay missing from the earlier windows, which stay the
  frozen files that K, the bounds and the splits rest on. This closes the late-change half of that
  entry's first open item; the deduplication rule below closes the other.
  Once a corpus holds a month of that fetch, its pilot, training and
  development windows are read from the frozen split files (`corpus/frozen.py`), checked against the
  manifest and, row by row, against the refined text. The late changes stay in the raw snapshots and
  are counted in the fetch record (`created_before_test_window`). The scripts that report on the
  earlier windows read only the months from before that fetch, their raw changes included.
- **A half cut after the fetch is not deduplicated again.** It holds what the organization's
  deduplication kept. Judged again beside test examples, its share of boilerplate moved: with the
  boundary at 2025-04-01, an Apache half lost one frozen example on 2 of 3 partition seeds tried. A
  planted half is cut from the months before the fetch alone, since no planted run reads the test
  window.
- **Test changes get a chain file of their own.** This changes a registered step and is no
  clarification: the next entry records it. `relation_chains.py --test-window` builds their
  chains by the registered rule, over every merged change then held. A test read takes both files:
  the frozen one must match what K and the bound were drawn from, the new one is what it resamples,
  and the report records both digests.

**Still open:** `freeze` writes the windows before the test window only, so the test window has no
digest of its own yet and no row in the dataset funnel, which reads the manifest.

**The two rules on test examples.** Both were decided on 2026-12-22 (registered decisions, "Added
after registration"). Each is one function.

1. *Deduplication* (`dedup_against_frozen`): a test example that copies a frozen one, or an earlier
   test one, is left out, and so is one the registered boilerplate rule removes when judged beside
   the frozen ones. No frozen example is ever removed.
2. *A reused Change-Id* (`leave_out_reused_change_ids`): when a test-window change reuses a
   Change-Id already in a frozen window, the test-window copy joins neither window and is counted.
   The frozen change is unchanged.

**What they do on the frozen windows, development standing in for test.**

| | later examples | left out by deduplication | left out by Change-Id | frozen examples moved |
|---|---|---|---|---|
| OpenStack | 564 | 49 | 0 | 0 |
| Wikimedia | 768 | 21 | 0 | 0 |
| Qt | 865 | 55 | 1 | 0 |
| Apache | 3,816 | 117 | 0 | 0 |
| .NET | 789 | 37 | 0 | 0 |

In all five the join returns exactly the development split that was frozen. The other choice for the
first rule, one more pass over everything, leaves out the same examples; with the boundary moved to
2025-04-01, which about doubles the corpus as the test window will, it moves one example of Apache's
17,694 and none elsewhere. No sealed data was read.

### Relation chains for test changes: a second chain file, a fifth step for the OSF update (2026-12-22)

`# research(2026-12)`. Issue #314, the second open item of "The loader asks the seal". It was first
taken for a clarification. Read against the registered text it is not one. The registered decisions,
at the commit the registration pins (f0a17f0), say that the read, its K and its bounds "all three
draw the same chains, which each records by a digest". The code there refuses a test read whose chain
file differs from the one K and the bounds were made from. That file covers the pilot, training and
development windows, so no Gerrit test read could run as written.

**Who decides, and when.** The change was proposed on 2026-12-22, after the author had decided the
four steps of "Four steps the registered plan does not settle". The author has not decided it. It is
the fifth item of the same OSF update, and the author decides it by filing that update. No test data
is fetched before the update is filed, so nothing is read under this step before then.

**The step.** Test changes get a second chain file, built by the registered definition (2026-10-21)
over every merged change held after the fetch. The first file is unchanged and must still match K
and the bounds. The read resamples the second file, and its report records both digests. The second
file is built once and committed before any test result is read, and every test read of that
organization, on either hypothesis and either score, uses it. The registered paragraph promises that
nothing a reading depends on can be "redrawn, after its result is seen", and one digest fixed before
the fetch no longer gives that for the chains the read draws. `partition_pilot.py` refuses a second
file that is not committed as it stands, and the gate, which reads one adapter rank at a time,
refuses an organization whose reads at that rank, on either score or hypothesis, used different
ones. A chain file is refused when a month held has no parents file, since that month's changes
would link to nothing, and the read records how many patch sets had no known parents.

**What was set aside.** One file rebuilt with the test changes in it would change its digest, so K and
the bounds would be made again after the fetch. Rebuilding it without the digest check would remove a
registered guard. A second file that joined test changes only to each other would change the
registered definition of a chain.

**What to expect, with the development window standing in for test** (`relation-chains-<org>.json`
and the frozen splits):

| | changes | chains | chains that also reach an earlier example's change | changes per chain, development | changes per chain, training |
|---|---|---|---|---|---|
| OpenStack | 214 | 211 | 2 | 1.014 | 1.054 |
| Wikimedia | 448 | 441 | 1 | 1.016 | 1.024 |
| Qt | 409 | 368 | 9 | 1.111 | 1.156 |

**Weak points.** The simulations take the number of chains from the training window's ratio, and the
chains themselves from the development window. Development's chains are shorter on average than
training's in all three organizations, so a twelve-month window may look more like training, and the
simulations may understate how long and uneven the test chains are. Power falls as cluster sizes
vary more (Lauer, Kleinman and Reich 2015, doi:10.1371/journal.pone.0119074, on cluster-randomized
trials), so the smallest detectable effect may be larger than stated. K comes from the coverage
rule, so it may also be too small to hold false positives at the nominal rate; the spread rule
reacts to run-to-run spread and does not cover this. The third column counts chains that also reach
a change with an example in an earlier window. All of them reach one in the training window, so
those test changes are not fully independent of the data the models were trained on. No published
source was found for a study that fixes its number of runs on one set of chains and reads another.

### The seal waits for the second OSF update (2026-12-22)

The five steps added after registration go into a second OSF update, not yet filed, and no test data
is to be fetched before it is. Until today only the text said so. The seal opened on any `osf_update_at` from
the registration on, 2026-12-03, and the five committed seals hold the first update's date,
2026-12-19. So the fetch would have opened on 2027-02-01 whether or not the second update was filed.

`split.SEAL_OPENERS` now takes an `osf_update_at` from 2026-12-22 on, the first day the second update
could exist. The first update's date opens nothing, on any day. Once the second is filed, its date
goes into the five seals and becomes the earliest one taken. The route through in-principle
acceptance, the fetch horizon and the refusal itself are unchanged, so the seal can only be
stricter than it was.

The seal is asked by the fetch, for a month from 2025-11 on, by the readers of examples, for the
test window or a corpus holding its examples, and by the trailer search and `host_scoping.py` before
they reach into the test window. The pilot, training and development windows are
fetched and read as before, and the pilots queued on TIGRIS read only those. A checkout from before
this change keeps the old floor, so the test fetch and its reads run from a commit that has this one.
No test data has been requested or read.

### The checkpoint lookup read for Apache and .NET's development windows (2026-12-22)

Issue #313. The registered lookup asks how much of each target's added code already stood in its
project when the evaluated checkpoint was uploaded (2024-09-17). It ran on the two replication
members' development windows, from clones of their GitHub repositories, 48 for .NET and 238 for
Apache (`backport-lookup-{dotnet,apache}.json`). Every repository could be cloned. The three Gerrit
organizations' rows are those of 2026-10-20:

| organization, dev window | examples | clean | suspicious | found (η ≥ 0.8) | no eligible line | no reference |
| --- | --- | --- | --- | --- | --- | --- |
| Apache | 3,699 | 3,056 | 165 | 216 (5.8%) | 262 | 0 |
| .NET | 752 | 642 | 22 | 42 (5.6%) | 46 | 0 |
| OpenStack | 515 | 427 | 28 | 27 (5.2%) | 33 | 0 |
| Wikimedia | 747 | 629 | 14 | 36 (4.8%) | 68 | 0 |
| Qt | 809 | 666 | 15 | 33 (4.1%) | 66 | 29 |

16 of Apache's repositories and 1 of .NET's had no commit before the upload, so none of their 304 and
2 examples could be found: 289 and 1 count as clean, and the rest have no eligible line. Over the
other examples Apache's share is 6.4% and .NET's stays 5.6%. Code such a repository took over from
another one is not seen. The members' shares are slightly above the Gerrit organizations'. .NET's 42 come from 38 changes, 23
of the 42 in `dotnet/runtime` and `dotnet/roslyn`; Apache's 216 come from 177 changes, at most 20 in
one repository. As registered, these examples stay in the primary estimate, and H1 is read again
without them. The run's commit, 5108130, was squashed into PR #318; the lookup's code there differs
from the merged code by one import line. Only the development windows were read.

### The GitHub backport rule in the code, and the members' development listings (2026-12-22)

Issue #313, the second step of "Four steps the registered plan does not settle". The rule is
`backports.github_backport`. Its fixed list was read again in full from the committed code
(`github-release-lines-{apache,dotnet}.json`, 551 and 108 repositories): it names the same 28 Apache
and 11 .NET repositories as the first read, with every default branch unchanged. Each file records the
date range and the name patterns it was read under, and one read under others is refused.

Examples the rule leaves out of the reading without backports:

| | pilot | training | development |
|---|---|---|---|
| Apache | 12 of 3,017 | 146 of 28,988 | 23 of 3,699 |
| .NET | 3 of 734 | 66 of 6,266 | 9 of 752 |

GitHub no longer returns the pull request of 1 Apache pilot and 21 Apache training examples; they
stay in and are counted. Every frozen example's repository is on the list.

All four registered sensitivities can now be listed for both members on development
(`sensitivity-ids-{apache,dotnet}-dev.json`):

| examples listed | AI trailer | backport | layout only | found before the checkpoint |
|---|---|---|---|---|
| Apache, of 3,699 | 76 | 23 | 56 | 216 |
| .NET, of 752 | 37 | 9 | 0 | 42 |

.NET's 0 under layout only is not a finding (next entry). Seven .NET examples, all from
`dotnet/roslyn#80568`, count as not searched for an AI trailer: GitHub returns 250 of that pull
request's 337 commits. They stay in. The readings without the listed examples wait for the
development pilots.

### .NET's reading without layout-only revisions says nothing about C# (2026-12-22)

The registered reading without layout-only revisions leaves out the edits a formatter would make. Its
rule reads a fixed list of languages, and every file outside the list "never is" layout-only
(registered decisions, "Without layout-only revisions", registered 2026-10-18). C# is outside it.

On .NET's development window that leaves the reading almost nothing to work on:

| .NET development examples | count |
|---|---|
| all | 752 |
| in a language the rule reads | 74 |
| C# | 483 |
| C# revisions that change whitespace alone, from 9 changes | 14 |
| listed as layout-only | 0 |

The 14 stay in, and whether a formatter would have made them is not known. The rule stays as
registered. This is a limit of it, not a deviation from the plan, and it was found before any test
data were requested.

In the paper and its tables, .NET's reading without layout-only revisions is marked as not
informative for C#. It is never shown as a check that .NET passed. Lakens (2024, Collabra:
Psychology 10(1), doi:10.1525/collabra.117094) asks authors to give the reason for each deviation,
and to judge what it does to the severity of the test and, where relevant, the validity of the
inference. The same is done here for a limit. The limit takes nothing from .NET's main reading,
which does not use the rule. It means that for .NET the study cannot say how much of the contrast
rests on what a formatter would enforce.

### Power at a small test window's size now draws relation chains (2026-12-22)

A test window below its projected size is read with its power, and the smallest effect it detects, at
the size it came in at (registered decisions, "Fetch horizon"). `power_at_size.py` reruns the
simulation for that. For OpenStack, Wikimedia and Qt the simulation drew relation chains, but the
script rebuilt its pool by change. It found another count than the simulation's and stopped, so no
wrong number was ever given (issue #321).

It now takes the frozen chain file, and refuses it unless its digest is the one the simulation drew.
The pilot must have resampled by the same chains. The test report resamples the test window's own
chains, from the second file, and must name the simulation's file as the one its K and bounds were
drawn from. The projected and the realised size already count chains, in the simulation and in the
report, so neither is converted.

Rebuilt from the frozen development runs, against the clusters each registered simulation recorded:

| | rebuilt by change | rebuilt by chain | the simulation's |
|---|---|---|---|
| OpenStack, s and s′ | 206 | 203 | 203 |
| Wikimedia, s and s′ | 429 | 422 | 422 |
| Qt, s and s′ | 403 | 363 | 363 |
| Qt against Chromium (H2), s | 250 | 223 | 223 |

The script then ran end to end on six development reads made to look like small test windows, each
organization on s and on s′, at 20 trials a lift and 3 bisection steps. That shows it runs; its
numbers there are no result.

By chain, the partitions, the change-by-run noise and the shrinkage are the simulation's too. The
Apache and .NET simulations will draw changes, and their pools are rebuilt as before.

### The second OSF update is filed, and the seal waits only for 2027-02-01 (2026-12-24)

The second update of the registration (https://osf.io/jhnva) was filed and accepted on 2026-12-24.
It holds the five steps added after registration (registered decisions, "Added after registration").
The study's author decided four of them on 2026-12-22, and the fifth, relation chains for test
changes, with this filing.

**What opens now.** The five committed seals record 2026-12-24 as `osf_update_at`, and that day is
the earliest date `split.SEAL_OPENERS` takes for it. It was 2026-12-22, the first day the update
could have existed. The seals stay shut through 2027-01-31 and open on 2027-02-01, the registered
fetch horizon. The first update's date, 2026-12-19, still opens nothing, and neither do 2026-12-22
and 2026-12-23. The route through in-principle acceptance and the horizon are unchanged.

The refusal now tells two cases apart. A date recorded before the earliest one taken is named beside
that earliest date. With nothing usable recorded, it says so as before.

The copies of the Apache and .NET seals kept beside their corpora are not part of this change. They
hold the first update's date, so they refuse a test read until they are copied again. A checkout from
before this change takes an earlier update date, so the test fetch and its reads run from a commit
that has this one. No test data has been requested or read.

### .NET fails check 5 on δ's plant, and its development pilot is inconclusive (2026-12-25)

Issue #312. .NET's 22 pilot runs and ten check 5 runs ran at cace12e (TIGRIS 1468451 to 1468521
and 1468589 to 1468618, none failed). Development data only.

**Check 5, δ's plant: 6 of 10 pass, so the rule is not met** (`planted-check-dotnet-code1.0.json`).
All ten must pass on s on both halves, each projected at 0.95 or above; the lowest projection is
0.7686. Partitions 2, 3, 8 and 11 read mixed: half b passes, and half a's interval includes zero.
"Changed" is the share of the half's examples the plant rewrote, over all its windows:

| partition | verdict | projected pass | half | estimate | interval | changed |
|---|---|---|---|---|---|---|
| p1 | pass | 0.9999 | dotnet-a | +0.0323 | [+0.0162, +0.0495] | 0.0023 |
| p1 | pass | 0.9999 | dotnet-b | +0.0489 | [+0.0271, +0.0721] | 0.1055 |
| p2 | mixed | 0.9630 | dotnet-a | +0.0147 | [-0.0011, +0.0312] | 0.0006 |
| p2 | mixed | 0.9630 | dotnet-b | +0.0584 | [+0.0398, +0.0788] | 0.1130 |
| p3 | mixed | 0.8736 | dotnet-a | +0.0104 | [-0.0066, +0.0292] | 0.0027 |
| p3 | mixed | 0.8736 | dotnet-b | +0.0526 | [+0.0339, +0.0732] | 0.1114 |
| p4 | pass | 0.9903 | dotnet-a | +0.0439 | [+0.0245, +0.0653] | 0.0005 |
| p4 | pass | 0.9903 | dotnet-b | +0.0198 | [+0.0038, +0.0370] | 0.1047 |
| p6 | pass | 0.9990 | dotnet-a | +0.0438 | [+0.0260, +0.0626] | 0.0025 |
| p6 | pass | 0.9990 | dotnet-b | +0.0363 | [+0.0139, +0.0598] | 0.0999 |
| p7 | pass | 0.9988 | dotnet-a | +0.0322 | [+0.0155, +0.0490] | 0.0010 |
| p7 | pass | 0.9988 | dotnet-b | +0.0324 | [+0.0120, +0.0535] | 0.0918 |
| p8 | mixed | 0.8385 | dotnet-a | +0.0080 | [-0.0081, +0.0234] | 0.0020 |
| p8 | mixed | 0.8385 | dotnet-b | +0.0503 | [+0.0253, +0.0782] | 0.1004 |
| p9 | pass | 0.9708 | dotnet-a | +0.0212 | [+0.0061, +0.0361] | 0.0018 |
| p9 | pass | 0.9708 | dotnet-b | +0.0250 | [+0.0005, +0.0512] | 0.1061 |
| p10 | pass | 0.9977 | dotnet-a | +0.0547 | [+0.0369, +0.0736] | 0.0026 |
| p10 | pass | 0.9977 | dotnet-b | +0.0273 | [+0.0094, +0.0472] | 0.0949 |
| p11 | mixed | 0.7686 | dotnet-a | +0.0073 | [-0.0119, +0.0269] | 0.0000 |
| p11 | mixed | 0.7686 | dotnet-b | +0.0408 | [+0.0218, +0.0608] | 0.1222 |

Half a's convention is a space between a control keyword and its parenthesis, which .NET's code
mostly writes already. The plant rewrote 0 to 11 of half a's examples in every run, passing or
failing, and 339 to 558 of half b's. The share does not say why four runs failed: partitions 4 and 7
passed with 2 and 4 examples rewritten in half a, and partition 3 failed with 8.

**What follows was fixed on 2026-11-17, before any member's run was read.** The second plant is each
half's end-of-line marker in half its refinements, on the same ten partitions, under the same rule.
Those runs were submitted on 2026-12-25, pinned at dc490a7 (TIGRIS 1474813 to 1474842). If they do
not meet the rule either, .NET is withdrawn as an apparatus failure. Until they are read, .NET has
no registered plant and nothing is submitted for its K. If they do meet it, check 5 shows on .NET, as
on Qt, only that s sees an easy, artificial convention, not one like δ's.

**The pilot: inconclusive** (`partition-pilot-dotnet-likelihood.json`). Over 22 partitions, 750
examples and 383 changes, H1's contrast on s is +0.0066, 97.5% interval [-0.0001, +0.0138]. The
interval includes zero, and its upper end is below δ on s, 0.0161. It does not read bounded: that
needs the cell's own simulation, which does not exist yet. The change-averaged estimate is
+0.0051 [-0.0031, +0.0135]. The per-run spread is 0.0056, its 90% upper bound 0.0070. The K the
spread formula gives is its floor, 10; the K .NET would use comes from the coverage rule, not run yet.

The registered sensitivities, beside it and binding no verdict
(`partition-pilot-dotnet-likelihood-sensitivities.json`):

| without | examples removed | estimate | 97.5% interval |
|---|---|---|---|
| AI-assisted examples | 37 | +0.0082 | [+0.0015, +0.0155] |
| backports | 9 | +0.0064 | [-0.0005, +0.0135] |
| layout-only revisions | 0 | +0.0066 | [-0.0001, +0.0138] |
| examples found before the checkpoint | 42 | +0.0065 | [-0.0006, +0.0137] |

Seven examples could not be searched for an AI trailer and stay in. Without AI-assisted examples the
interval excludes zero, still wholly below δ. That is one of four
readings beside an inconclusive one, on development data, and is not taken as support. The layout
row removes nothing because its rule does not read C# (entry of 2026-12-22), so it is not a check
.NET passed.

**Apache's test read, re-estimated from its own jobs.** Apache's pilot is still running. Its first 13
rescorings (`sacct`) took 3.9 to 4.4 seconds an example, 4.1 on average: three generations, one
each from the base model and the two adapters, over 3,557 examples of 1,710 changes. At 13,795
projected changes, about 28,700 examples, one decoding pass takes about 33 hours (31 to 35). A run
takes two passes and about 40 minutes of training and set-up, so about 66 GPU-hours, or 660 at K = 10,
the smallest K the design allows. The likelihood scoring is not in this; no Apache job of it has
finished. This replaces the 29 to 51 hours a pass of 2026-12-22.

The second pass need not cost anything. It rescores at a repetition penalty of 1.0, which the first
pass has also used since plain greedy decoding became the default, and it repeats it exactly: 72,000 of
72,000 predictions over .NET's 32 pairs of runs, and 138,723 of 138,723 over Apache's 13. So about half
of that cost repeats a result already stored. The scoring step reads the second pass's file, so
dropping it takes a code change (issue #332).

**Corrected.** The entry "Check 5 on δ's plant" (2026-11-17) calls its "changed" column a share of
the half's training examples. It is a share of all the half's examples, every window included (Qt's
partition 13, half a: 4,492 examples, 3,628 of them training). No reading rests on the word.

### A held-out example the model cannot read whole (2026-12-25)

Issue #337. Apache's scoring step stopped in every run on one development example. The step reads
prompt and target in one pass, the model as configured reads 32,768 tokens, and the example holds
35,362: 17,710 of prompt and 17,652 of target. It is an SVG drawing, `flow.svg` in
`apache/ignite-3#6538`. The step refuses an example that does not fit rather than cut it, so a run
that holds one has no score at all. The comment beside the limit said no held-out example was
refused for length. That was never checked on Apache, and it is corrected. The registered plan's
text states no such limit: the lengths it gives are the 2,048-token training context and the 256
new tokens of decoding.

**How many there are** (`long-examples-<org>-dev.json`, counted by the scoring step's own function on
the pinned tokenizer):

| development window | held-out examples | too long | longest that fits, tokens |
|---|---|---|---|
| Apache | 3,699 | 1 | 3,290 |
| OpenStack | 515 | 0 | 1,071 |
| Wikimedia | 747 | 0 | 2,222 |
| Qt | 809 | 0 | 783 |
| .NET | 752 | 0 | 4,610 |

These are the windows' own counts. The runs score fewer, because the plan excludes projects without
training-window examples: for Apache 142 of the 3,699 are excluded, so a run scores 3,557, and the
long example is one of them.

No other development example comes near the limit. Over Apache's pilot, training and development
windows 6 of 35,704 examples are too long (`by_window` in its file: 0 of 3,017, 5 of 28,988 and 1 of
3,699). Training already skips the five in its window, whose budget is shorter. At that rate the test
window, about 28,700 examples at the projected size (entry above), would hold about five. That is an
inference, not a count. Other test windows may lose some too: Wikimedia's training window holds 2 too
long of 4,184, Qt's 1 of 7,493 and .NET's 1 of 6,266. OpenStack's three windows hold none.

**The rule, proposed today.** A held-out example that does not fit is left out of every measure, in
every arm, of every organization and in both windows, and the number left out is reported
(registered decisions, "Added after registration"). The study's author has not decided it: he does by
filing the third update of the registration, which holds this step alone. No hypothesis, metric,
interval, pass rule or δ changes.

**What was looked at.** The example, its two lengths and the counts above. No likelihood, leakage or
exact-match value of Apache was looked at for this choice. It was known that all 32 runs had passed
their leakage check, since a run that fails it halts before it trains.

**What was left aside.**

- *Leaving it out of the likelihood alone.* The likelihood and exact match would then describe
  different examples.
- *Leaving it out for Apache alone.* The rule would name an organization, and another one's sealed
  read could stop the same way.
- *A longer context.* The model's card describes one (YaRN). It is another model setup, and every
  organization would have to be scored again under it.
- *Cutting the text.* A cut target is another task than the one the plan registers.

**Weak points.** The rule was written after a failed job, not after a result. The measures now describe the
examples that fit the model. Apache's 22 pilot and ten check 5 runs were decoded before the rule, and
the leakage and non-degeneracy checks stored with them still count the example. No official guidance
was found on an exclusion met in a pilot. The general advice is to update the registration or to be
open about the change ([Center for Open Science,
2017](https://www.cos.io/blog/preregistration-plan-not-prison); [OSF,
preregistration](https://help.osf.io/article/145-preregistration)). The limit is in the [model's
card](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct).

**What the code does.** One function counts an example and decides whether it fits
(`experiment.length`). The scoring step and a new decoding run leave the example out and record its
id and two lengths. Apache's stored runs are not decoded again: a reader takes the listing above
from beside them and leaves the example out of their exact match too. A run with neither a record
nor a listing reads as unknown and is reported as unknown, and a test read refuses it, for its own
runs and for its check 5 run. Every reader of a report takes the count through `length.count`,
which returns a number or refuses. A development pilot with an unknown count sizes no K, and a
plant whose runs' count is unknown withdraws no organization. A report from before the rule states
no count and stays valid there. A record that misses a listed example the run still scores is
refused. Runs of one cell that leave out different examples are refused by name, so the count of
examples missing from some run cannot hide it. The 77 published readings of OpenStack, Wikimedia,
Qt and .NET were made again, with the code before this change and after it: 76 come out the same,
and one cannot be made with either, since its runs are not in the repository. No published file
changes.

**What follows.** Only the last step, scoring, runs again for Apache's 32 runs, from a commit that
holds this (the commands are in `IMPL.md`). No test data has been requested or read.

### Run 1 of .NET and of Apache scores the same from its first decode as from its second (2026-12-26)

Issue #332. Each run of Apache and .NET was decoded twice at repetition penalty 1.0, and the scoring
step read the second decode. With the change it reads the first, where the run records that penalty
and its adapters' digests. Before the change merges, run 1 of each organization was scored both ways.
Development data only, and the comparison printed no score.

| organization | scored from | TIGRIS job | commit | examples | rows | equal rows |
|---|---|---|---|---|---|---|
| .NET | first decode | 1474883 | b13949b | 750 | 2,250 | 2,250 |
| .NET | second decode | 1468453 | cace12e | 750 | 2,250 | 2,250 |
| Apache | first decode | 1475770 | 7e4b116 | 3,556 | 10,668 | 10,668 |
| Apache | second decode | 1475733 | 0224bfe | 3,556 | 10,668 | 10,668 |

A row is one example under one arm: the base model or either half's adapter. Every field of every row
is equal, and so is the verdict. The two files of an organization differ only in provenance, in the
name of the decode they were scored from, and in the second's note that it reused the first's
adapters.

Both Apache files leave out the same example, the one too long for the model (entry of 2026-12-25),
with the same two lengths. Both .NET files are from before that rule and record no count; .NET's
development window has no example that is too long.

**What this covers.** One run of each organization was scored both ways; no other run was. .NET's
first-decode job ran an earlier version of the change, from before it asked for the adapters' digests
and before the length rule. Apache's ran the reviewed code. What supports the other runs is that the
two decodes hold the same predictions: the 46 pairs finished when the change was written, 32 of .NET
and 14 of Apache, were compared field by field, and they differ only in provenance and in what the
second records about the adapters it reused.

**Apache's test read costs half as much.** At about 33 hours a decoding pass (entry of 2026-12-25) and
one pass a run, it is about 330 GPU-hours at K = 10, training and set-up included, where two passes
made 660. The likelihood scoring is in neither figure. No test data has been requested or read.


### .NET passes check 5 on its second plant; Apache passes on δ's, and its pilot effect is small (2026-12-26)

Issue #312. The last development runs of the two replication members are done: .NET's ten marker runs
(TIGRIS 1474813 to 1474842, pinned at dc490a7), and Apache's 22 pilot runs (1468522 to 1468588) and
ten check 5 runs (1468619 to 1468648), trained and decoded at cace12e. Apache's 32 scoring jobs in
those ranges all stopped on the one example too long for the model (issue #337, entry of 2026-12-25),
so its runs had no score until 0224bfe scored them (1475733 to 1475764). No other job of these runs
failed. Development data only.

**.NET, the marker: 10 of 10 pass, so the rule is met** (`planted-check-dotnet-marker0.5.json`). This is
the second and last plant of the order fixed on 2026-11-17, read after δ's plant had failed on the same
ten partitions (6 of 10, entry of 2026-12-25). The lowest projection is 1.0000, against a floor of
0.95. "Changed" is the share of the half's examples the plant rewrote, over all its windows:

| partition | verdict | projected pass | half | estimate | interval | changed |
|---|---|---|---|---|---|---|
| p1 | pass | 1.0000 | dotnet-a | +0.4959 | [+0.4214, +0.5773] | 0.5080 |
| p1 | pass | 1.0000 | dotnet-b | +0.4032 | [+0.3456, +0.4643] | 0.4958 |
| p2 | pass | 1.0000 | dotnet-a | +0.3887 | [+0.3377, +0.4411] | 0.5064 |
| p2 | pass | 1.0000 | dotnet-b | +0.4743 | [+0.4076, +0.5458] | 0.4986 |
| p3 | pass | 1.0000 | dotnet-a | +0.4640 | [+0.3694, +0.5686] | 0.5002 |
| p3 | pass | 1.0000 | dotnet-b | +0.4472 | [+0.3928, +0.5043] | 0.4972 |
| p4 | pass | 1.0000 | dotnet-a | +0.5277 | [+0.4544, +0.6054] | 0.5062 |
| p4 | pass | 1.0000 | dotnet-b | +0.4021 | [+0.3465, +0.4611] | 0.4983 |
| p6 | pass | 1.0000 | dotnet-a | +0.3867 | [+0.3383, +0.4383] | 0.5059 |
| p6 | pass | 1.0000 | dotnet-b | +0.4388 | [+0.3805, +0.4970] | 0.4966 |
| p7 | pass | 1.0000 | dotnet-a | +0.4069 | [+0.3568, +0.4582] | 0.5063 |
| p7 | pass | 1.0000 | dotnet-b | +0.5314 | [+0.4518, +0.6161] | 0.4985 |
| p8 | pass | 1.0000 | dotnet-a | +0.3892 | [+0.3394, +0.4430] | 0.5071 |
| p8 | pass | 1.0000 | dotnet-b | +0.4334 | [+0.3601, +0.5095] | 0.4959 |
| p9 | pass | 1.0000 | dotnet-a | +0.4183 | [+0.3671, +0.4703] | 0.5069 |
| p9 | pass | 1.0000 | dotnet-b | +0.4615 | [+0.3936, +0.5336] | 0.4968 |
| p10 | pass | 1.0000 | dotnet-a | +0.4642 | [+0.4067, +0.5216] | 0.5060 |
| p10 | pass | 1.0000 | dotnet-b | +0.4731 | [+0.4001, +0.5500] | 0.4980 |
| p11 | pass | 1.0000 | dotnet-a | +0.3110 | [+0.2626, +0.3624] | 0.5008 |
| p11 | pass | 1.0000 | dotnet-b | +0.5010 | [+0.4387, +0.5655] | 0.4968 |

So .NET stays in the study, and its registered check 5 is the marker at 0.5 (`cells.PLANT_BY_ORG`).

*What this shows, and what it does not.* Each half's plant is a fixed tag (`# reviewed` or `# approved`) at the
end of half of its refinements: a large, easy, artificial habit. The smallest of the 20 estimates, +0.3110, is about
19 times δ, and no half's estimate on these partitions exceeds +0.0245 without a plant
(`planted-paired-dotnet-code1.0.json`). That size, not the pass, shows that s detects the habit in .NET. It does not
show that s would detect a subtle, real one. δ's plant is the nearer test of that, and there .NET passed 6 runs of 10
("What a pass on δ's plant means", below).

**Apache, δ's plant: 10 of 10 pass, so the rule is met** (`planted-check-apache-code1.0.json`), at the
first plant of the order. The lowest projection is 0.9968. Its registered check 5 is δ's plant, as on
OpenStack and Wikimedia, and the marker is not run there:

| partition | verdict | projected pass | half | estimate | interval | changed |
|---|---|---|---|---|---|---|
| p1 | pass | 1.0000 | apache-a | +0.0127 | [+0.0066, +0.0189] | 0.0057 |
| p1 | pass | 1.0000 | apache-b | +0.0305 | [+0.0219, +0.0392] | 0.0896 |
| p2 | pass | 1.0000 | apache-a | +0.0181 | [+0.0114, +0.0246] | 0.0086 |
| p2 | pass | 1.0000 | apache-b | +0.0268 | [+0.0193, +0.0345] | 0.0780 |
| p3 | pass | 1.0000 | apache-a | +0.0213 | [+0.0147, +0.0279] | 0.0062 |
| p3 | pass | 1.0000 | apache-b | +0.0232 | [+0.0148, +0.0319] | 0.0793 |
| p4 | pass | 0.9986 | apache-a | +0.0125 | [+0.0038, +0.0203] | 0.0272 |
| p4 | pass | 0.9986 | apache-b | +0.0437 | [+0.0352, +0.0527] | 0.1036 |
| p5 | pass | 0.9987 | apache-a | +0.0082 | [+0.0029, +0.0137] | 0.0219 |
| p5 | pass | 0.9987 | apache-b | +0.0327 | [+0.0229, +0.0432] | 0.0778 |
| p6 | pass | 1.0000 | apache-a | +0.0247 | [+0.0170, +0.0325] | 0.0274 |
| p6 | pass | 1.0000 | apache-b | +0.0330 | [+0.0231, +0.0438] | 0.1015 |
| p7 | pass | 1.0000 | apache-a | +0.0152 | [+0.0088, +0.0219] | 0.0057 |
| p7 | pass | 1.0000 | apache-b | +0.0291 | [+0.0201, +0.0385] | 0.0807 |
| p8 | pass | 1.0000 | apache-a | +0.0200 | [+0.0130, +0.0272] | 0.0052 |
| p8 | pass | 1.0000 | apache-b | +0.0333 | [+0.0253, +0.0412] | 0.0763 |
| p9 | pass | 1.0000 | apache-a | +0.0146 | [+0.0083, +0.0211] | 0.0069 |
| p9 | pass | 1.0000 | apache-b | +0.0295 | [+0.0210, +0.0386] | 0.0914 |
| p10 | pass | 0.9968 | apache-a | +0.0109 | [+0.0028, +0.0184] | 0.0079 |
| p10 | pass | 0.9968 | apache-b | +0.0390 | [+0.0291, +0.0493] | 0.0895 |

**What a pass on δ's plant means.**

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

Runs of ten whose 95% interval lies above zero:

| organization | half | planted | unplanted | planted minus unplanted |
|---|---|---|---|---|
| Apache | a | 10 | 6 | 6 |
| Apache | b | 10 | 2 | 10 |
| .NET | a | 6 | 3 | 10 |
| .NET | b | 10 | 2 | 10 |

The four half-runs the plant did not raise are Apache's half a on partitions 1, 4, 7 and 10 (on 4 and 7 only
just, a lower end of -0.0001). .NET's partition 7 half a is raised only just, a lower end of +0.0004. .NET's four
failures are half a of partitions 2, 3, 8 and 11. They are the four runs whose half a estimate is below zero
without the plant (-0.0039, -0.0099, -0.0054 and -0.0072), though each of those intervals includes zero. This
pattern was seen after the fact, in ten runs, and is not a tested cause.

*Which adapter moves.* The plant rewrites held-out text as well, which lowers the base model's score on it, so each
adapter's change from the unplanted run is read less the base model's. Half a's or b's difference is its own
adapter's change less the other half's. Runs of ten with an interval above or below zero, and the mean change:

| organization | half | examples rewritten, all windows | of them held out and scored | own adapter against base | other half's adapter against base |
|---|---|---|---|---|---|
| Apache | a | 90 to 491 | 5 to 53 | 2 up, 3 down, -0.0007 | 0 up, 8 down, -0.0105 |
| Apache | b | 1,382 to 1,867 | 138 to 192 | 10 up, 0 down, +0.0260 | 0 up, 3 down, -0.0037 |
| .NET | a | 0 to 11 | 0 to 3 | 0 up, 1 down, -0.0002 | 0 up, 10 down, -0.0210 |
| .NET | b | 339 to 558 | 30 to 68 | 10 up, 0 down, +0.0358 | 2 up, 0 down, +0.0023 |

On half b the other half's adapter reads the same rewritten text and stays close to the base model, so the own
adapter's gain is not what any trained adapter would show there. On half a the rise comes from half b's adapter.
.NET's partition 11 is the clearest case: the plant rewrote none of half a, every base-model score there is
unchanged, and the difference still reads +0.0144 [+0.0065, +0.0233].
On Apache's half a the own adapter gains where the plant rewrote the text, and its mean change over the whole half
is near zero. Two lower ends are close to zero: -0.00002 on partition 5, whose sign changes with the
bootstrap draw, and -0.00006 on partition 7, which stays below zero in nearly every draw. Partitions 7 and 8 hold
fewer than ten changes with rewritten text there, too few for an interval.

The intervals resample changes only, so they do not say what training again would give. The verdicts and the
registered plants stand: the rule reads only the planted run, because the unplanted runs are H1's own data.

**Corrected.** The registered plan (check 5: "so on OpenStack, mostly Python, s must detect δ's convention") and
the entries of 2026-11-16 and 2026-11-17 describe a pass as detection. The rule the plan states, and the code
applies, is that the planted run passes on s on both halves, which alone does not show that the plant caused it.
The plan's text stays as registered. No rule, reading or decision changes with the wording.
The same holds for the marker. The entry of 2026-10-18 on Qt's planted check 5 reads detection from passes, on Qt,
OpenStack and Wikimedia, and the entry of 2026-12-25 says a pass would show, "on .NET, as on Qt", that s sees an
easy convention. On .NET the ground is the size, not the pass: at least
+0.3110 with the marker (`planted-check-dotnet-marker0.5.json`) against at most +0.0245 without a plant on the same
ten partitions (`planted-paired-dotnet-code1.0.json`). On Qt, OpenStack and Wikimedia no result file makes that
comparison.

**Apache's pilot: supported, by an effect far below δ** (`partition-pilot-apache-likelihood.json`). Over
22 partitions, 3,556 examples and 1,710 changes, H1's contrast on s is +0.0039, 97.5% interval
[+0.0021, +0.0057]. The lower end is above zero, which is the pass rule. The whole interval is below δ on
s, 0.0161, and the estimate is about 24% of it: it does not reach the size the plan calls the smallest that
matters. The cell cannot formally read "supported, below SESOI" yet, since any reading against δ needs its own
simulation, which does not exist. All 22 runs are positive, +0.0013 to +0.0067. The change-averaged estimate is
+0.0039 [+0.0018, +0.0060]. The per-run spread is 0.0014, its 90% upper bound 0.0018, so the spread
formula gives its floor, 10; the K Apache would use comes from the coverage rule, not run yet. Each
adapter beats the base model on its own half (check 2, +0.4272, 95% interval [+0.4105, +0.4441]).

This is a development pilot. It sizes the test read and is not evidence for H1. .NET's estimate is larger,
+0.0066, and inconclusive over 383 changes; the two intervals overlap, so no difference between the
members is read from them.

The registered sensitivities, beside it and binding no verdict
(`partition-pilot-apache-likelihood-sensitivities.json`). "Listed" counts the whole development window,
"removed" the examples a run scores:

| without | listed | removed | estimate | 97.5% interval |
|---|---|---|---|---|
| AI-assisted examples | 76 | 73 | +0.0039 | [+0.0021, +0.0057] |
| backports | 23 | 23 | +0.0040 | [+0.0022, +0.0057] |
| layout-only revisions | 56 | 55 | +0.0038 | [+0.0020, +0.0057] |
| examples found before the checkpoint | 216 | 212 | +0.0037 | [+0.0019, +0.0055] |

All four stay above zero and below δ. The estimate falls most without the examples found before the
checkpoint, from +0.0039 to +0.0037.

**Left out for length: 1 example**, the one of 2026-12-25 (`apache/ignite-3#6538`, `flow.svg`), the same one in all 32
runs, by each run's own record. .NET's runs leave out none. The rule that leaves it out is still a proposal
until the third update of the registration is filed. If it is not taken, Apache's figures here and its K
would have to be made again under the rule that replaces it.

**Time.** Apache's scoring step took 15 to 17 minutes a run over these 3,556 examples. At about 28,700
examples, the projected test size, that is about 2 GPU-hours a run, beside the 33 of a decoding pass
(entry of 2026-12-25).

**What follows.** The entry of 2026-12-25 held .NET's K back until its marker runs were read. They are, so
the null can now be simulated at each K of the grid, for .NET at both planned sizes (registered decisions, ".NET's planned
test size"). No test data has been requested or read.

### .NET's K under the coverage rule: 20, at both of its planned sizes (2026-12-27)

`# research(2026-12)`. .NET's null was simulated at each K of the grid, at 2,925 test changes and at 3,445, the size
its refused training rate gives (`partition-sensitivity-dotnet-rp1.0-logprob_per_token-k<K>-null.json` and
`-null-refused-rate.json`, TIGRIS 1478292 to 1478307, pinned at 8dd9b6f). Each of the 16 has 4,000 null
studies, 10,000 bootstrap draws, seed 43 and the same 400 admissible partitions, and all share .NET's pilot, 22 runs over
383 changes. A replication member is read at 97.5% alone, so the rule asks for one rate: at most 0.0125 at the 90%
sizing bound. `k-coverage-dotnet-likelihood.json`:

| test changes | K | null false positive, 97.5% | within nominal |
|---|---|---|---|
| 2925 | 10 | 0.01525 | no |
| 2925 | 12 | 0.0135 | no |
| 2925 | 15 | 0.01275 | no |
| 2925 | 20 | 0.0115 | yes |
| 2925 | 25 | 0.01075 | yes |
| 2925 | 30 | 0.00875 | yes |
| 2925 | 35 | 0.00925 | yes |
| 2925 | 40 | 0.008 | yes |
| 3445 | 10 | 0.01475 | no |
| 3445 | 12 | 0.0175 | no |
| 3445 | 15 | 0.0135 | no |
| 3445 | 20 | 0.011 | yes |
| 3445 | 25 | 0.01025 | yes |
| 3445 | 30 | 0.01025 | yes |
| 3445 | 35 | 0.01025 | yes |
| 3445 | 40 | 0.0085 | yes |

The smallest K within nominal is 20 at each size, and the reproducibility K is 10, so **.NET's K is 20**.

**How sure this is.** The rule's answer is clear, and the simulation behind it is not sharp. At 4,000 studies the
Monte Carlo standard error near nominal is 0.0018.

- At 2,925 changes K = 15 fails by one study: 51 false positives, where 50 are allowed. K = 20 passes with 46, 0.0010
  below nominal. At 3,445, K = 15 has 54 and K = 20 has 44.
- All four counts lie within one standard error of nominal. The exact 95% interval on K = 20's rate is 0.0084 to 0.0153
  at 2,925 and 0.0080 to 0.0147 at 3,445. So the simulation does not show that K = 20 is within nominal, or that
  K = 15 is not.
- The rates do not fall steadily. At 3,445 K = 12 is worse than K = 10, 0.0175 against 0.01475, and at 2,925 K = 35 is
  slightly worse than K = 30. No K above 20 fails at either size, unlike Wikimedia's K = 35 by change (2026-10-09).
- The rule reads the 90% upper bound of the pilot's per-run spread, 0.0070. At the 99% bound, 0.0085, K = 20 exceeds
  nominal at both sizes, 0.014 and 0.01425. If the test runs spread more than the 90% bound, the registered spread
  rule applies.

The larger size is not the stricter one at every K: it has the lower rate at K = 10, 20 and 25. K is read at both
sizes as decided on 2026-12-22, and here both give the same answer. No K, seed or threshold was changed after the
grid was read, and no grid point was simulated again.

**What follows.** .NET's bound, the full simulation at K = 20 and 2,925 changes, is not submitted. Apache's
grid is still running. No test data has been requested or read.

### Apache's K is 10 under the coverage rule, and .NET at K = 20 detects effects below δ (2026-12-28)

`# research(2026-12)`. Issue #312, development data only: Apache's K, then .NET's bound, the one-cell simulation at its
K that the registration asks for before the test window is fetched.

**Apache's K.** Its null was simulated at each K of the grid, at 13,794 test changes: its projection of 13,795 (entry
of 2026-12-22) is 13,794.9, and a simulation takes whole changes, rounded down
(`partition-sensitivity-apache-rp1.0-logprob_per_token-k<K>-null.json`, TIGRIS 1479062 to 1479069, pinned at
64e94f5). Each of the 8 has 4,000 null studies, 10,000 bootstrap draws, seed 43 and the same 400 admissible
partitions, and all share Apache's pilot, 22 runs over 1,710 changes. Its projection was not refused, so K is read at one
size. The rule is the one .NET's K was read by (entry of 2026-12-27): at most 0.0125 at 97.5%, at the 90%
sizing bound. `k-coverage-apache-likelihood.json`:

| K | null false positive, 97.5% | within nominal |
|---|---|---|
| 10 | 0.0 | yes |
| 12 | 0.0 | yes |
| 15 | 0.00025 | yes |
| 20 | 0.00025 | yes |
| 25 | 0.00025 | yes |
| 30 | 0.0005 | yes |
| 35 | 0.001 | yes |
| 40 | 0.0015 | yes |

The smallest K within nominal is 10, the grid's first, and the reproducibility K is 10, so **Apache's K is 10**, provided
the rule for over-long examples is filed (last point below).

- **The margin is wide, unlike .NET's.** At K = 10 none of the 4,000 null studies reads above zero. The exact 95%
  interval on that rate ends at 0.0009, against 0.0125 allowed. No K of the grid fails: the highest rate is 0.0015, at
  K = 40.
- **The null was read slightly above the spread the rule names.** Apache's pilot runs agree closely: the 90% bound of
  their spread is 0.0018. The simulated runs spread by 0.0020 at K = 10 with no run shift added, from partitions and change
  noise alone, so the simulation cannot go as low as the bound. OpenStack's two lowest points sat at such a floor
  (2026-10-09), and .NET's lowest does (0.0051 against 0.0047), but neither one's sizing bound. Apache's lowest three points are therefore one simulation, not three.
  `partition_sensitivity.py` records this as `floor` and reads the point there, as it did for OpenStack. The
  registered text does not name the case at the sizing bound: it is left open for the third OSF update (registered
  decisions, ".NET's planned test size", "Weak points"). K = 10 also holds at the 99% bound, 0.0022, which the
  simulation does reach (0.00025). Nothing below the floor could be simulated, so how the null behaves there is untested.
- **At the spreads simulated, the test is cautious, not free.** Under a true null the interval reads above
  zero much less often than it is allowed to, which can cost power. The rates rise with K, from 0 to
  0.0015. The reason was not tested. What it costs is what Apache's bound will show.
- **It rests on a rule not yet filed.** Apache's pilot leaves out one example too long for the model, under the
  proposal of 2026-12-25. If the third update of the registration does not take that rule, this K has to be made
  again, as the entry of 2026-12-26 says.

**.NET's bound.** The full simulation at K = 20 and 2,925 changes
(`partition-sensitivity-dotnet-rp1.0-logprob_per_token-k20.json`, TIGRIS 1479864, pinned at 84e9f6b, 13:30:49):
1,000 trials a step and 4,000 null trials a point, one cell at power 0.95, δ = 0.0161. Detectable effect in nats per
token:

| spread point | sigma_run | detectable, 97.5% | null false positive, 97.5% |
|---|---|---|---|
| pilot lower 90 | 0.0000 | 0.0039 | 0.005 |
| pilot estimate | 0.0024 | 0.0046 | 0.007 |
| sizing bound 90 | 0.0050 | 0.0061 | 0.0115 |
| pilot upper 99 | 0.0071 | 0.0075 | 0.014 |

At the 90% sizing bound, the registered point, **.NET detects +0.0061, below δ**. So if the real difference on
.NET's test window is 0.0061 nats per token or more, and the runs spread no more than that bound, the registered test
finds it in at least 95% of simulated studies. That is a little over a third of δ, the smallest effect the plan calls
worth having. It is below δ at every spread point, 0.0075 at the 99% bound. Every simulated null
interval lies inside ±δ, at least 0.948 of the null studies read below the detectable effect, and two sets of partitions
never disagree by more than δ.

- The null rates are those of the null-only run at K = 20, from the same draws. They are not a second check. At
  the 99% bound the rate is above nominal, 0.014, as the entry of 2026-12-27 says.
- The bound holds at 2,925 changes. The size comes from two months of arrivals ("Four steps the registered plan does not
  settle", 2026-12-22). A smaller window can show only a larger effect, and the registered small-window
  rule then reads the effect it can detect at its real size.
- The bound says what the test can see. It does not say that .NET has a house style, or that it has none.

**What the bound changes in .NET's pilot.** The entry of 2026-12-25 read the pilot as inconclusive, +0.0066, 97.5%
interval [-0.0001, +0.0138], because a cell is read bounded only once its simulation exists. It exists now, and the
interval's upper end is below δ, so the same pilot read with it (`partition_pilot.py --replication --sensitivity
... --spread-target sizing_bound_90`) is **bounded**: no effect was shown, and one as large as δ is
excluded. `partition-pilot-dotnet-likelihood.json` was written again with it, as Wikimedia's was on 2026-11-11 (PR
#263). Only the bound, the verdict fields, the simulation's record and the provenance changed: the estimate, the
interval and every run are as they were. .NET's K and bound name the pilot by its path and their own commits, 3cacf80 and
84e9f6b, which hold the earlier file. K made again from the new file differs in its provenance alone. The
sensitivities' file beside it was not written again and still says inconclusive. It is a development reading over
383 changes and binds no verdict.

No K, seed or threshold was changed after either simulation was read, and nothing was simulated again.

**What follows.** Apache's bound, the full simulation at K = 10 and 13,794 changes, is submitted: TIGRIS 1485534,
2026-12-28 12:34, pinned at 84e9f6b. Its limit is 96 hours, not .NET's 36. .NET's full run took 5.9 times its null-only run at the same K, and
Apache's null at K = 10 took 8:00:32, so about 47 hours. Nodes differ too: Apache's K = 15 ran longer than its K = 20,
18:58:28 against 11:42:13. No test data has been requested or read.

### Apache at K = 10 detects effects far below δ, and its pilot reads supported, below SESOI (2026-12-30)

`# research(2026-12)`. Issue #312, development data only: Apache's bound, the last of the members' simulations. Everything
here about Apache's K and bound holds **only if the rule for held-out examples too long for the model (#337, not filed)
is taken as proposed**. Its pilot leaves out one example under that rule, and without it all three are made again.

**Apache's bound.** The full simulation at K = 10 and 13,794 changes
(`partition-sensitivity-apache-rp1.0-logprob_per_token-k10.json`, TIGRIS 1485534, pinned at 84e9f6b, 32:01:05):
1,000 trials a step and 4,000 null trials a point, one cell at power 0.95, δ = 0.0161. Detectable effect in nats per
token:

| spread point | sigma_run | detectable, 97.5% | null false positive, 97.5% |
|---|---|---|---|
| pilot lower 90 | 0.0000 | 0.0015 | 0.0 |
| pilot estimate | 0.0000 | 0.0015 | 0.0 |
| sizing bound 90 | 0.0000 | 0.0015 | 0.0 |
| pilot upper 99 | 0.0005 | 0.0016 | 0.00025 |

At the 90% sizing bound, the registered point, **Apache detects +0.0015, below δ**, about a tenth of it. So if the real
difference on Apache's test window is that large or larger, and the runs vary as simulated, the registered test finds it
in at least 95% of simulated studies. At the 99% bound it is 0.0016. Every simulated null interval lies inside ±δ, at
least 0.9705 of the null studies read below the detectable effect, and two sets of partitions never disagree by more than δ.

- The first three rows are one simulation, not three: all sit at the simulation's lowest spread (next paragraph).
- The null rates are those of the null-only run at K = 10, from the same draws. They are not a second check.
- The entry of 2026-12-28 asked what so cautious a test costs in power. Against δ, nothing that matters at this size.
  How much less a less cautious test could detect was not simulated.
- The bound says what the test can see. It does not say that Apache has a house style. A test this sensitive can also
  find an effect too small to matter, which is why a cell is read against δ as well as against zero.

**The weak point: the registered spread was not simulated.** The registered point is the 90% bound of the pilot's
run-to-run spread, 0.0018. The simulated runs already spread by 0.0020 on the pilot's 1,710 changes with no run shift added
(the job's log: "realised 0.0020"), so the point was read there, at a shift of zero. How the null behaves at 0.0018, or at
the pilot's own estimate, 0.0014, is untested. For the false positives no direction is claimed. For the detectable effect the
larger spread should be the harder case: it rose at every point on .NET, and here by one step of the search, from the
simulation's lowest spread to the 99% bound.

*At the test size the simulated runs agree more closely still.* 0.0020 is their spread at 1,710 changes. The null and the
bound are simulated at 13,794. With no run shift all of the spread is noise that shrinks with the number of changes, there to about
a third (the square root of 1,710 / 13,794 is 0.35). So Apache's K and bound assume that its real runs come closer together
in the same way. If they do not, a test read can spread more than was simulated at its size and still stay
within 0.0018, where the registered spread rule asks for nothing. The detectable effect would then be larger than
0.0015, and false positives, on which K rests, could be more frequent than the 0.0 simulated. Neither was simulated.

*Why the simulation spreads more than the pilot is not known.* `run_shift.py`, written to check the noise model on
OpenStack (2026-10-09), was run on Apache's pilot (`run-shift-apache-likelihood.json`). The variance of the runs' means is
2.3e-06, and the change noise the simulation draws implies 4.6e-06, about twice that. What is left for a shift shared by a
whole run is negative, -2.3e-06, and so is its 90% upper bound, -9.0e-07. So the pilot shows no sign of a run shift, and
zero is the nearest value the simulation can take. Chance is one possible reason: if the noise model is right, 22 runs
come out this close about 3% of the time (a chi-squared on 21 degrees of freedom). A gain of one half's adapter over the
other's cancels in a run's mean, but it could account for little: all the noise it could be counted in is 3.2e-07 of the 4.6e-06.

**How to read such a pilot: an option for the combined OSF update of mid-January (issue #340).** The registered text does
not name the case. This is a proposal, not a rule: nothing registered changes here and nothing is filed. It was
written with Apache's result known, and the update has to say so.

> The case is read K by K. At a K of the grid where the simulated runs with no run shift, on the pilot's own number of
> changes, already spread more than the pilot's sizing bound, the run shift is set to zero and the point is read there. That K
> then holds only if its null holds at that point and at the pilot's 99% bound. If its simulated spread is above the 99%
> bound too, it does not hold. The coverage K is the smallest K that holds, and the rest of the registered rule for K is
> unchanged. The detectable effect is read at the K taken, at that point. The report gives both spreads, and states that the
> null is untested below the simulated one. If no K of the grid holds, the case is decided and reported on its own.

- *What it changes.* Nothing for Apache: K stays 10 and the bound +0.0015, since at K = 10 the simulation reaches the 99% bound,
  0.0022, and the null holds there (0.00025). No other simulation on this score has its sizing bound at the floor, so no
  other published K is touched. .NET's K = 20 does not hold at its own 99% bound, but .NET is not such a case. In the code,
  `partition_sensitivity.py` already reads the point so; the second condition would have to be added to the coverage rule.
- *What it leaves open.* It does not test the assumption above, that Apache's real spread shrinks with the window.
- *What backs it.* A negative estimate of a variance component is commonly treated as zero, provided the model is judged
  right for the data. Among the causes the same page gives are chance, a wrong model and negatively correlated
  observations ([SAS/STAT, "Negative Variance Component
  Estimates"](https://support.sas.com/documentation/cdl/en/statug/63962/HTML/default/statug_varcomp_sect012.htm)). Sizing on an
  upper confidence limit of a pilot's standard deviation, not on its estimate, is [Browne
  (1995)](https://doi.org/10.1002/sim.4780141709): it errs towards the larger spread, and so does this. No source was found
  for this exact case, a simulation that cannot go as low as the pilot.
- *What speaks against it.* The FDA's guidance on simulated designs argues from "a grid of plausible values" that covers
  the plausible range ([FDA 2019, section
  VI.A](https://www.fda.gov/media/78495/download)). Apache's grid covers only the top of it, from 0.0020 to 0.0022.
- *The stronger alternative.* Scale the change noise down until the simulated runs spread by the sizing bound, simulate the
  null there too, and take the larger K. That tests the gap itself. It needs new code and a new
  simulation, and the noise would then be chosen, not measured.
- *Doing without a rule.* Report the case as a limitation, as this entry does.

**What the bound changes in Apache's pilot.** The entry of 2026-12-26 read the pilot as supported and said it could not
formally read "supported, below SESOI" before its simulation existed. It exists now, and the interval, [+0.0021,
+0.0057], ends below δ, so the same pilot read with it (`partition_pilot.py --replication --sensitivity ...
--spread-target sizing_bound_90`) is **supported, below SESOI**: an effect above zero, and one as large as δ is excluded.
`partition-pilot-apache-likelihood.json` was written again with it, as .NET's was on 2026-12-28. Only the bound, the
verdict fields (`four_way` and `below`), the simulation's record and the provenance changed. The same reading without the
simulation, made first, equals the committed file but for its provenance. K made again from the new file is 10 and
differs in its provenance alone; the committed one keeps its earlier commit. The sensitivities' file beside it was not
written again and still says supported. It is a development reading and is not evidence for H1.

**What Apache's test read costs, from its finished jobs.** From the accounting of the members' 250 finished jobs (`sacct`,
saved 2026-12-29). Apache's 32 runs each took a training job that also decodes, and a job that decodes again alone; the
difference is training and set-up. A decoding pass took 3.99 hours on average over 3,557 examples, 4.03 seconds an example,
training and set-up 0.59 hours, and a scoring job 0.26 hours. At 13,795 changes, about 28,700 examples:

| per run at the test size | GPU-hours, mean | from the fastest to the slowest |
|---|---|---|
| decoding, one pass | 32.2 | 29.5 to 35.4 |
| likelihood scoring | 2.1 | 2.0 to 2.3 |
| training and set-up | 0.6 | 0.1 to 1.0 |
| one run, scoring at its mean | 34.9 | 32.4 to 38.1 |

That is about 350 GPU-hours at K = 10, scoring included, and confirms the estimates of 2026-12-25 and 2026-12-26
(330 without the scoring, 2 more a run with it). It assumes test examples as long as the development window's, and
does not count the rank-256 rerun. In all, the members' 223 finished GPU jobs used 381 GPU-hours, 283 of them in Apache's 97
jobs; jobs that failed are not in that file.

No K, seed or threshold was changed after the simulation was read, and nothing was simulated again.

**What follows.** The members' pilots, K, bounds and check 5 are all read. Apache's K and bound wait on the length rule, and
the case above on the same filing. No test data has been requested or read.
