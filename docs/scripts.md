---
title: Scripts
description: What the jobs and main tools under scripts/ do, and the order the registered H1 reading runs in.
---

# Scripts

Every committed measurement and the script that wrote it is in the [artifact index](artifacts.md).
This page says how the scripts fit together. `.sbatch` files are Slurm jobs, submitted with
`make submit JOB=<name>` (the `.sbatch` suffix is left off); a job script and the Python file of
the same name are one tool.

## Reading H1

The registered H1 reading runs in six steps, per organization.

| step | script | what it does |
|---|---|---|
| 1 | `admissible_partitions.py` | Writes the ordered list of admissible partitions the runs are drawn from, fixed before any run. Run k uses the k-th entry. |
| 2 | `partition_run.sbatch` | One run of H1: the organization deduplicated once, its projects assigned in the partition seed's order, both halves trained at the fixed size and each scored on both halves. Takes `ORG`, `PARTITION_SEED`, `TRAIN_SIZE` and `SEEDS` from the admissible list. |
| 3 | `likelihood_score.sbatch` | Scores a stored run on the registered metric, the log-probability of each held-out reference, reusing its adapters and examples (`likelihood_score.py`, no training). Chain it `afterok` on the partition run, whose own decode it reads. A run stored before 2026-10-08 decoded at the checkpoint's repetition penalty, 1.1, and one stored before 2026-10-19 may not record its adapters' digests; both are read through `decoder_check.sbatch`'s output instead (`stored_decode.py` picks the file). |
| 4 | `partition_pilot.py` | Reads H1 over the first K runs at the registered Holm levels, on the registered metric (`--metric logprob_per_token`). On the development window it is the pilot, and its per-run spread gives the reproducibility K. `--lexer-sure` reads a development cell again without every example a lexer may have misread, the check on a token-class reading (`--metric logprob_per_token:<part>`). |
| 5 | `partition_sensitivity.sbatch` | Simulates a cell at a given K on the registered metric (`METRIC=logprob_per_token`, `partition_sensitivity.py`, CPU only): coverage, detectable effect and reproducibility. The grid's K = 10 point is this full simulation; every other K on the grid runs with `RUNS=<K> NULL_ONLY=1`, the null alone. With `TEST_READ=<a test read>` it is the spread rule's run: the cell's null at that read's per-run spread, K and realised size, calibrated on a miss (`partitions.spread_reading` reads it). A replication member whose training rate `project_windows.py` refused also runs K's grid at the size that rate gives (`PLANNED_FROM=refused RUNS=<K> NULL_ONLY=1`). |
| 6 | `k_coverage.py` | Applies the K coverage rule to the pilot and the grid's null simulations and writes the K source a test read takes (`partition_pilot.py --sizing`): `k-coverage-<org>-likelihood-chains.json` from a pilot read under chains, the one a Gerrit test read takes, and `k-coverage-<org>-likelihood.json` from a pilot read by change. It refuses an `--out` whose name does not say the pilot's unit. For a member with a refused training rate `--refused-grid` reads the second grid, and K is the larger of the two. The full simulation is then run at that K, and its bounds feed `partition_pilot.py --sensitivity`. |

A held-out example too long for the model is left out by `partition_run.sbatch`'s decoding and by
the scoring step, and each records its id and lengths (`sphragis/experiment/length.py`). A run
decoded before that rule holds no record, so `long_examples.py --root <corpus> --org <org> --out
datasets/results/long-examples-<org>-dev.json` lists the organization's window once, and
`partition_pilot.py` and `planted_check.py` read the listing from beside the runs. It needs the
model's tokenizer (`uv sync --extra experiment`) and no GPU. `partition_pilot.py` prints how many were
left out before it reads a score, and refuses runs that left out different ones.

H2's cell on Qt adds one job between steps 2 and 3, and its own step 4: `foreign_arms.sbatch` reuses
a partition run's halves, trains each evaluated half's matched foreign arm on the
source's pool (`FOREIGN_SOURCE`, `FOREIGN_POOL`), and generates every arm again;
`likelihood_score.sbatch` with `FOREIGN_SOURCE` scores it; and `partition_pilot.py --hypothesis H2
--foreign-source <source>` reads the development cell (sibling against matched foreign, on C++
examples). Steps 5 and 6 then run on that pilot: `partition_sensitivity.sbatch` with
`FOREIGN_SOURCE=<source> METRIC=logprob_per_token` simulates the cell at one, two and four cells (H2
is read on s and s′, two cells per pair direction), on its C++ examples and the projected changes in
their share, and `k_coverage.py` on the H2 pilot writes a K coverage artifact that names the cell,
so it sizes H2's K alone. No grid K held H2's null (research log, 2026-10-29), so H2's K is
registered at 40: `partition_sensitivity.sbatch` with `RUNS=40 CALIBRATE=1` simulates it with a
critical p calibrated from its null, and `k_coverage.py --registered-runs 40` reads that one
simulation into the K source. The co-primary score (`METRIC=logprob_per_token:other`) is read the
same way at its cell's K, H1's and H2's, calibrated only should its null miss there (research log,
2026-10-30, 2026-11-13); H2's s′ pilot is `partition_pilot.py --hypothesis H2 --metric
logprob_per_token:other`.

Check 5's planted run is `partition_run.sbatch` with `PLANT` and `PLANT_CONVENTION` at the
organization's registered plant (`cells.registered_plant`: `PLANT=1.0 PLANT_CONVENTION=code` on
OpenStack, Wikimedia and Apache, `PLANT=0.5` with the end-of-line marker on Qt and .NET), chained to
`likelihood_score.sbatch`; `partition_pilot.py --planted` reads it.
`planted_check.py` reads an organization's ten such runs under the rule that registers a plant
(research log, 2026-11-16, item 4) and writes `planted-check-<org>-<plant>.json`; `--convention`
and `--fraction` read a candidate plant. When every plant of `cells.PLANT_ORDER` fails on an
organization, `planted_withdrawal.py` turns those artifacts into the record that withdraws it,
`planted-withdrawal-<org>.json`. `planted_paired.py` sets each planted run beside the unplanted run
of the same partition, and each adapter's change beside the base model's, a post hoc reading no
rule uses (`planted-paired-<org>-<plant>.json`).

A test-window run is the same chain with `EVAL_WINDOW=test` on each job, its results and corpus tagged
`-test`; `rq1_pilot.py` refuses it until the organization's seal opens. A test-window read takes its K, bounds and planted run from these artifacts, as
[Registered decisions](registered-decisions.md) describes. `reading.py` prints a result's
readings with their labels (and a check 5 artifact by partition and half), `log_tables.py` prints the research log's simulation, K coverage and
token-class tables from their artifacts (a test asserts the log quotes each as printed), and
`power_at_size.sbatch` reads a test window that falls below its projected size.

## Comparators

| script | what it does |
|---|---|
| `retrieval_comparator.sbatch` | Few-shot retrieval as the adapters' comparator, reading the corpora the partition runs read. |
| `rules_distil.sbatch` | Distils a rules file from each half's reviews, or reads an organization's written conventions page by page. |
| `rules_guides.py` | Snapshots each organization's written coding conventions, pinned, for the rules-file comparator. |

## Corpus collection

| script | what it does |
|---|---|
| `fetch_chromium.sh` | Collects Chromium over the train and development windows through the CLI, over git. Refuses to run while `notedb.GIT_PERMITTED` does not permit Chromium's git host; H2's pool came over REST. |
| `control_window.sh` | Collects the pre-cutoff control window, built exactly like the post-cutoff window. |
| `resume_when_allowed.sh` | Finishes a month's build once the host is answering again. |
| `extract_bot_templates.py` | Extracts Qt's Sanity Bot message templates from the hook that writes them. |
| `contamination_windows.py` | Assembles the two sides of the contamination battery, matched month for month. |

## Label audit

| script | what it does |
|---|---|
| `label_audit_sample.py` | Draws a stratified sample of training examples for auditing whether each label is real. |
| `label_audit_blind.py` | Blinds an audit sheet for its raters: neutral ids, a fixed random order, no organization. |
| `label_audit_page.py` | Builds the page a human uses to check one rater's labels blind, and the second-rater page, which reveals no label. |
| `label_audit_decision.py` | Runs a decision model as a third blind rater, through Ollama. |
| `label_audit_open_rater.sbatch` | Runs the open-weight rater at pinned weights. |

## Cluster operations

| script | what it does |
|---|---|
| `cluster_env.sh` | Builds uv and the venv for the machine it runs on; `make cluster-env` runs it. |
| `wait_for_job.sh` | Waits for a Slurm job to leave the queue, then prints its accounting and log tail. |
| `preflight_pilot.py` | Runs every check a pilot job depends on, on the login node, before queueing anything. |
| `bench_throughput.py` | Measures 7B throughput on a GH200, with compilation separated from steady state. |
| `memory_probe.sbatch` | Measures peak GPU memory of the registered 7B at the longest admissible item. |

## Organization-level RQ1 and instrument checks

These predate the H1 and H2 decomposition and stay as the record the registered choices rest on.

| script | what it does |
|---|---|
| `rq1.sbatch` | The OpenStack against Qt contrast, in `MODE=pilot` or `MODE=windows`. |
| `pilot.sbatch` | The pilot: whether an adapted 7B clears the exact-match floor on this corpus. |
| `placebo_gate.sbatch` | The gate run against two halves of one organization. |
| `project_contrast.sbatch` | The same contrast between two projects inside one organization. |
| `project_corpora.py` | Builds those two projects' corpora, one per side. |
| `calibration.sbatch` | The weakest house style the contrast can see, by planting conventions of known strength. |
| `estimands.py` | What the estimand choice costs, on a run that has already happened. |
| `decoding_check.sbatch` | Re-evaluates a saved calibration adapter at a chosen temperature and repetition penalty, to test whether the decoder amplifies a planted convention. |
| `decoder_check.sbatch` | Rescores a stored H1 partition run at an explicit repetition penalty, its adapters reused, so the decoder is the only change. It stops without decoding when the run already records the registered penalty and its adapters' digests. |
| `foreign_arms.sbatch` | Adds H2's two matched foreign arms to a partition run, reusing its halves' adapters; `EXPLORATORY=1` trains the exploratory source's (Fuchsia's). |
| `determinism_check.sbatch` | Four passes of the base model over the same prompts, to locate run-to-run variation in greedy decoding. |
| `prompt_format_probe.sbatch` | Measures how much of the pilot's base-model floor is the prompt format. |
| `contamination_battery.sbatch` | The contamination battery, run on the windows `contamination_windows.py` assembles. |

## RQ2 client updates

| script | what it does |
|---|---|
| `client_updates.sbatch` | RQ2's client updates: one small training run per client, saved for the geometry and defence analyses. |
| `dual_adapter_updates.sbatch` | The adapter-instance cut: two adapters a client, only the global one communicated. |
| `fdlora_schedule.sbatch` | FDLoRA's schedule (Lu et al., arXiv:2406.07925): a global module seeded from the personalized ones. |
| `adapter_geometry.sbatch` | Pairwise cosines between every saved update. |
| `adapter_projection.sbatch` | Sketches every client update to a short vector, so a defence can be simulated. |

## Site and tests

| script | what it does |
|---|---|
| `log_to_blog.py` | Publishes the research log as a dated journal, one post per entry, at build time. |
| `prune_site.py` | Removes every built page the nav does not name. |
| `jgit_fixtures.py` | Derives `tests/fixtures/jgit_edits.json` from JGit itself. |
