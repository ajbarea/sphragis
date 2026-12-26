# Sphragis — Active Implementation Log

What is being built right now. The dated record of findings, numbers and corrections is
`docs/research-log.md`; milestones, open decisions and the Completed log are `ROADMAP.md`.
Figures are quoted from artifacts through `scripts/reading.py`, never transcribed.

---

## Start here: the members' pilots, in this order

Branch `feat/member-pilot-results`, worktree `.claude/worktrees/fa-pilots`; run everything from it.
Development data only. The runs were submitted on 2026-12-22 and take days.

**Where it stands (2026-12-25; research log, same date).** .NET: steps 2 and 3 done, pilot
inconclusive. Step 4: δ's plant failed, 6 of 10. The marker's ten runs are submitted (TIGRIS 1474813
to 1474842, pinned dc490a7, `submitted-2026-12-25.txt`). **Next, when they are whole:** run step 2
again for .NET, which publishes the `-plant0.5` files, then step 4 with the marker, and send the
orchestrator pass or fail before anything else on .NET.

- **Pass** (`rule_met` true): `"dotnet": ("marker", 0.5)` in `cells.PLANT_BY_ORG` and its comment;
  rerun `planted_check.py` for `code1.0` and `marker0.5`, so both record the registered plant; in
  `test_reading.py` replace .NET's own test with `dotnet-code1.0` and `dotnet-marker0.5` in the
  registered list, and exempt `dotnet-code1.0` beside `qt-code1.0` in that test's last line; the
  comment on members without a plant in `test_decomposition.py`; the text calling the marker Qt's in
  `neutral.py`, `planted.py`, `placebo_corpus.py` and `partition_run.sbatch`; registered decisions,
  `outcome-neutral.md`, `scripts.md`, `protocol.md`; the log. Then step 5.
- **Fail:** .NET is withdrawn as an apparatus failure, no step 5. Record it in the log, registered
  decisions, those three docs and the table below. `REPLICATION_MEMBERS` stays as it is: a withdrawn
  member is reported, not removed. Write the record the final read takes and commit it:
  `scripts/planted_withdrawal.py --org dotnet --admissible
  datasets/results/admissible-partitions-dotnet.json --out
  datasets/results/planted-withdrawal-dotnet.json` with both `planted-check-dotnet-*.json` files.

Apache: no run whole yet; steps 2 to 7 when they are.

**0. Look.** `python3 ~/ajsoftworks/sphragis-data-local/github/pilot-watch.py` copies logs, results
and plant manifests back and prints one line. Exit 0 nothing new, 3 a failed job, 4 a run newly
whole, 6 login needed, 7 cluster down. It never submits. Its runs are the lines of
`submitted-*.txt` beside it: a resubmitted job's id replaces the failed one there, new jobs get a new
file, and a new pinned commit goes into its `PINS`.

**1. A failed job comes first.** Its log is `pilots/logs/sphragis-<job>-<id>.log` beside the watch.
The jobs after it in the chain never start. `submit-member.sh <org> <pilot|planted|marker>
<first-run>`, beside the watch, submits all three steps of every run from that one on, from the
`fa-pilots` checkout. Use it only where the training run itself has no result: `partition_run` stops on
an existing one, and the two steps after it then never start. Where only a later step failed, submit
that step alone, with its own `make submit-pinned` line.

**Apache's 32 scoring jobs failed this way (issue #337).** They stop on an example too long for the
model, and only the scoring step runs again. Once the old scoring jobs have ended, run this from a
clean worktree on a branch that holds PR #338 (`submit-pinned` pushes the branch, so a detached
worktree fails), not from `fa-pilots`:

```bash
mapfile -t S < <(python3 -c 'import json
print(*json.load(open("datasets/results/admissible-partitions-apache.json"))["admissible"][:22], sep="\n")')
for k in $(seq 22); do
  RUN="ORG=apache,PARTITION_SEED=${S[k-1]},SEEDS=$k,TRAIN_SIZE=1850"
  echo "apache pilot run $k seed ${S[k-1]}"
  make submit-pinned JOB=likelihood_score TIME=04:00:00 SBATCH_ARGS="--export=ALL,$RUN"
  [ "$k" -gt 10 ] && continue
  echo "apache planted run $k seed ${S[k-1]}"
  make submit-pinned JOB=likelihood_score TIME=04:00:00 \
    SBATCH_ARGS="--export=ALL,$RUN,PLANT=1.0,PLANT_CONVENTION=code"
done
git rev-parse --short HEAD
```

Then add that short commit to `PINS` in `pilot-watch.py`, and in `submitted-2026-12-22.txt` replace
each run's likelihood id with its new one. Before Apache is read (steps 2 to 4), bring main into
`feat/member-pilot-results`: its older readers do not leave the example out.

**2. Publish an organization's runs once its 22 pilot runs are whole.** A running job's result is an
empty file, which the `find` below leaves out. The key is in the main checkout's `.env`, and its id
must come out as `299aa664286ac190`. Never generate a key, whatever the error message says.

```bash
ORG=dotnet
P=~/ajsoftworks/sphragis-data-local/github/pilots
RUNS22=$(python3 -c "import json
a = json.load(open('datasets/results/admissible-partitions-$ORG.json'))['admissible'][:22]
print(*(f'p{p}-s{k}' if k > 1 else f'p{p}' for k, p in enumerate(a, 1)))")
uv run --no-sync --no-active --env-file ~/ajsoftworks/sphragis/.env python scripts/withhold_text.py \
  --out-dir datasets/results $(find $P/results -name "*-partition-$ORG-*.json" -size +0)
make redact
```

**3. The pilot, on the whole score.**

```bash
uv run --no-sync --no-active python scripts/partition_pilot.py --replication --org $ORG \
  --metric logprob_per_token --admissible datasets/results/admissible-partitions-$ORG.json \
  --out datasets/results/partition-pilot-$ORG-likelihood.json \
  $(for r in $RUNS22; do echo datasets/results/likelihood-partition-$ORG-$r-n1850-rp1.0.json; done)
```

The four sensitivities are one more call: the same command with
`--without NAME=datasets/results/sensitivity-ids-$ORG-dev.json` given four times, for `ai_assisted`,
`backport_only`, `layout_only` and `found_before_checkpoint`, and `--out
datasets/results/partition-pilot-$ORG-likelihood-sensitivities.json`.

**4. Check 5, once its 10 planted runs are whole.** `planted_check.py --org $ORG --convention code
--fraction 1.0`, with one `--run RESULT=MANIFEST` per run and `--out
datasets/results/planted-check-$ORG-code1.0.json`. RESULT is
`datasets/results/likelihood-partition-$ORG-<run>-n1850-plantcode1.0-rp1.0.json`; MANIFEST is
`$P/planted-corpora/corpus-partition-$ORG-<run>-n1850-plantcode1.0/placebo.json`. If it fails, the
end-of-line marker at 0.5 is run the same way: `submit-member.sh $ORG marker`, then
`planted_check.py --convention marker --fraction 0.5` on the `-plant0.5` files. The plant that
passes goes into `cells.PLANT_BY_ORG`. If neither does, the organization is withdrawn, as registered
(`cells.PLANT_ORDER`): report that before anything else is run for it.

**5. K.** Commit and push the pilot first, since a pinned job runs a pushed commit. Then submit the
null at each K of the grid (10 12 15 20 25 30 35 40):

```bash
C=/home/ajb6289/ajsoftworks/sphragis-data/corpus-v3
make submit-pinned JOB=partition_sensitivity CPU_ONLY=1 TIME=06:00:00 \
  SBATCH_ARGS="--cpus-per-task=32 --export=ALL,ORG=$ORG,METRIC=logprob_per_token,RUN_TAG=rp1.0,CELLS=1,CORPUS_WINDOWS=$C,RUNS=10,NULL_ONLY=1"
```

.NET needs each a second time with `,PLANNED_FROM=refused`: its K must hold at 3,445 changes as well
as at 2,925. Apache has 13,795 changes against the 3,103 the 6 hours were enough for, so run one with
`,SMOKE=1` first and set `TIME` from it. The watch brings the results to `$P/results/`; copy the
`partition-sensitivity-$ORG-*` files into `datasets/results/`, then:

```bash
S=datasets/results/partition-sensitivity-$ORG-rp1.0-logprob_per_token
uv run --no-sync --no-active python scripts/k_coverage.py --org $ORG \
  --pilot datasets/results/partition-pilot-$ORG-likelihood.json --grid $S-k??-null.json \
  --out datasets/results/k-coverage-$ORG-likelihood.json   # .NET: --refused-grid $S-k??-null-refused-rate.json
```

**6. The bound.** The submission of step 5 with `RUNS=<K>` and no `NULL_ONLY` or `PLANNED_FROM`,
`TIME=36:00:00`. For .NET that is at 2,925 changes.

**7. Record it.** Research log entry with figures from the artifacts, weak results as they are; real
GPU-hours from `sacct` for Apache's test read; the table under "Ready for 2027-02-01"; `git add` the
results, then `make docs-index`. PR, fresh Opus reviews until clean, merge.

## In flight

- **Issue #332, a run decodes once.** #333, the final read's withdrawals, is merged (PR #335). It
  leaves two rules. Test-window runs are pinned at or after its merge, 0c382c7: the gates refuse a
  withdrawal record that names no LoRA rank, and older runs write none. And until it is decided at
  which rank the rank-256 rerun's planted run is made, 32 and 256 are both accepted.
  - #332 (branch `feat/decode-once-332`, worktree `.claude/worktrees/decode-332`, PR #336):
    `stored_decode.py` picks the run a job reads, the first decode where it records penalty 1.0
    and its adapters' digests.
    **Done:** the code, reviewed clean at 3f9b80b. Main with #338 is merged in: a first decode from
    before the length rule still holds Apache's too-long example, and the scoring step leaves it out
    and records it as it does from a second decode (`test_length_jobs.py`). All 64 .NET and Apache
    runs record their digests. 20 OpenStack and Wikimedia runs at 1.0 do not: each would need a
    rescoring before it is scored again, and none has one yet. The proof's .NET half is equal
    (TIGRIS 1474883 against the pilot's 1468453): every row and the verdict.
    **Verify:** `uv run --no-sync pytest tests/unit/test_length_jobs.py
    tests/unit/experiment/test_runs.py tests/unit/experiment/test_cluster_env.py`.
    **Next:**
    1. A fresh Opus reviewer reads the merge and the two tests it added.
    2. The proof's Apache half. Its first job, 1474884, stopped on the too-long example (#337). Submit
       it again from this worktree. It reads only the first decode, from a data root of its own, so it
       cannot claim the name the regular scoring job (1475733) writes. Never point it at
       `sphragis-data`:

       ```bash
       make submit-pinned JOB=likelihood_score TIME=01:30:00 \
         SBATCH_ARGS="--export=ALL,SPHRAGIS_DATA=/home/ajb6289/ajsoftworks/sphragis-data-proof-332,ORG=apache,PARTITION_SEED=1,SEEDS=1,TRAIN_SIZE=1850"
       ```

    3. When it and 1475733 have COMPLETED, compare them. This prints `equal` or `not equal`, and
       fails if a file is not there yet. `proof-332.py`, beside the watch, names the old jobs and is
       not used:

       ```bash
       ssh -o BatchMode=yes tigris 'cd ~/ajsoftworks && python3 - apache' <<'PY'
       import json, sys
       n = f"partition-{sys.argv[1]}-p1-n1850"
       roots = ("sphragis-data-proof-332", "sphragis-data")
       a, b = (json.load(open(f"{r}/results/likelihood-{n}-rp1.0.json")) for r in roots)
       read = [run["scored_from"].split("/")[-1] for run in (a, b)]
       same = all(a.get(k) == b.get(k) for k in ("results", "verdict", "left_out_for_length"))
       same = same and any(a["results"].values())
       print("equal" if same and read == [f"rq1-{n}.json", f"rq1-{n}-rp1.0.json"] else "not equal")
       PY
       ```

    4. Not equal: do not merge; report it. Equal: put the row counts in the research log and in the
       PR, and in the Apache compute row below say one pass a run (about 330 GPU-hours at K = 10).
    5. Merge on that, green CI and no open comment. Then `submit-member.sh`, beside the watch, can
       drop its `decoder_check` step, **but only once the checkout it submits from has this merge**:
       it pins the HEAD of `.claude/worktrees/fa-pilots`, and that branch's older
       `likelihood_score.sbatch` stops without a second decode. So bring main into
       `feat/member-pilot-results` first, by whoever holds that worktree. Then drop the step and
       nothing else (the scoring job depends on the partition job), check it with `bash -n`, and
       correct step 1 of "Start here" (two steps a run, not three) and the H2 chain below, which
       still names `decoder_check`. Any run without a second decode is pinned at or after #336's
       merge.
    6. Remove the proof's data root on TIGRIS. Its `adapters` and `hf-cache` are links to the real
       ones, so unlink those first and never delete through them. Delete the branch
       `keep/decode-332-e24ee17` on origin, this branch's old head.

- **Issue #312, the replication members' development pilots (branch `feat/member-pilot-results`).**
  Seals, the exact near-duplicate filter, both projections and the capture model are merged (PRs
  #316, #320). On TIGRIS since 2026-12-22, pinned at cace12e: 22 pilot and 10 check-5 runs
  each, .NET's done and Apache's running (jobs 1468451 to 1468648), copied back to
  `sphragis-data-local/github/pilots/` by the watch. Next: "Start here", above.
  Verify: `uv run pytest tests/unit/corpus/test_dedup.py tests/unit/test_censoring.py
  tests/unit/experiment/test_neutral.py`.

- **Issue #314, a Gerrit organization's test read.** Merged (PRs #317, #322, #326): the loader asks
  the seal, the fetch ends at the window's end, the earlier windows are the frozen split files
  (`corpus/frozen.py`), the test window has its own chain file (`relation_chains.py --test-window`,
  `partition_pilot.py --test-chains`), and `power_at_size.py` draws the simulation's chains. Open:
  nothing writes the test window's digest or its funnel row (`freeze` writes the earlier windows
  only); needed after the fetch, before the paper. Verify: `uv run pytest
  tests/unit/corpus/test_frozen.py tests/unit/test_corpus_reads.py
  tests/unit/test_relation_chains.py tests/unit/test_power_at_size.py`.

- **Issue #313, the registered H1 sensitivities for Apache and .NET.** Merged (PRs #318, #325): the
  readers, both checkpoint lookups, the GitHub backport rule and both development listings
  (`sensitivity-ids-{apache,dotnet}-dev.json`). Read beside .NET's development pilot; Apache's next;
  after the fetch, the same readers on the test window. The layout rule does not read C#: in the paper
  .NET's reading without layout-only revisions is marked not informative for C#, never as a check
  passed (research log, 2026-12-22). Verify: `uv run pytest tests/unit/test_sensitivity_ids.py
  tests/unit/test_github_release_lines.py tests/unit/corpus/test_backports.py`.

- **Five steps added after registration.** All in the code (PRs #320, #322, #325); registered
  decisions, "Added after registration". Filed as the second OSF update and accepted 2026-12-24
  (PRs #330, #331); the five seals record that date and open on 2027-02-01.

- **Issue #337, a held-out example too long for the model (branch `fix/long-held-out-examples`,
  worktree `.claude/worktrees/long-example`).** A sixth step, proposed 2026-12-25; the third OSF
  update decides it. `experiment/length.py` counts an example, decides whether it fits and reads what
  a run left out; Apache's runs were decoded before it, so readers use
  `datasets/results/long-examples-apache-dev.json`. Next: review, merge, then the scoring step again
  for Apache's 32 runs ("Start here", step 1). Verify: `uv run pytest
  tests/unit/experiment/test_length.py tests/unit/test_length_jobs.py
  tests/unit/test_partition_pilot.py tests/unit/test_planted_check.py
  tests/unit/experiment/test_decomposition.py`.

- **Issue #277, check 5 and δ from one plant (papers S1): done, PR #281 merged (bc68789).** δ's
  plant (quote style on Python/PHP/JS, control-keyword spacing on C++/Java/C#, f = 1.0) is check 5
  on OpenStack and Wikimedia (10/10 each, TIGRIS 1027701 to 1027791); Qt keeps the end-of-line
  marker at 0.5 (10/10), by AJ's decision after δ's plant passed 9/10 there (research log
  2026-11-17, a disclosed deviation). `cells.registered_plant` refuses an organization never read
  under item 4; `cells.PLANT_ORDER` fixes the order it takes (δ's plant, else the marker, else
  withdrawn). Six Opus rounds on the post-run diff, the last clean. The paper edit is papers#155
  (open for Heph; branch `feat/check5-one-plant`, worktree `papers/.claude/worktrees/check5-one-plant`;
  Fable APPROVE WITH NITS, its should-fix items fixed and verified). Data:
  `~/ajsoftworks/sphragis-data-local/check5-code/` and `check5-marker-qt/`. Verify: `uv run pytest
  tests/unit/measure/test_reading.py tests/unit/test_planted_check.py
  tests/unit/experiment/test_neutral.py`; `harvest.py --check`.

- **Issue #274, the gate binds H2 on s and s′: done, PR #276 merged (900e58d).** H2 read only at
  its registered K; the 95% two-cell detects harvested. Worktrees gate-274, headless-fix-276 and
  plant-277 removed; h2-sprime and headless-fix-275 kept (4 commits past main from the #275 squash, and
  h2-sprime has staged edits).

- **Issue #253, the code mirrors the Stage 1 report's registered rules (papers 1b6e349): done.** ✅
  #261 (b7e5dd1): the calibrated bounded side (`p_bounded`), a failed check withdraws its
  organization on its recorded battery (`neutral.withdrawing_failures`), the small-window rule
  (`power_at_size.py` detectable effect, `small_window`), the mixed row. ✅ #262 (8cf872a): the
  spread rule (`partitions.spread_reading`, `partition_sensitivity.py --test-read`), H2's test read
  (`partition_pilot.py --hypothesis H2`) and `confirmatory_gate` (was `h1_test_gate`) under Holm
  over both; the per-cell names reading. ✅ #263 (3fce3da): the four development pilots re-read with
  their registered sensitivities (research log, 2026-11-11; Wikimedia's 97.5% cell reads bounded, as
  the paper says), registered-decisions.md and the protocol page mirror the paper's readings, the
  HSRO amendment (research log, 2026-10-28). The papers harvest at 1b6e349 passes against these
  artifacts. ✅ #264's fix (PR #267): provenance asks the code's checkout, recording the
  script's, the working directory's and a job's beside it. ✅ This branch (`feat/253-test-reads`):
  the readings the paper registers beside the gate, each in `partition_pilot.py`'s reads and the
  gate: check 2 on the crossed 95% interval over the cell's runs (a failure withdraws, the battery
  written; `replication_gate` takes `withdrawn` too), the H1 + H2 sum over H2's K on C++
  (`joint`), H2 on s′ and Qt's vocabulary (`on_s_prime`, `vocabulary`), the change-averaged
  estimate (`change_averaged`); `require_registered_analyses` refuses a test read without them.
  The four development pilots carry them (research log, 2026-11-11, second entry). PR #268.
  ✅ Rank 256 (90-conditional.tex:52-56, branch `feat/253-rank256`): `LORA_RANK=256` through the
  partition chain (`-r256` after the corpus root), each read records its runs' rank and a test read
  is held to it, the gates read the rerun at `lora_rank=256` nested under `rerun`, and
  `rank_reading` gives capacity-limited / bounded at both / bounded at 32 only beside the rank-32
  verdicts; `likelihood_sesoi.py` keeps the rerun out of δ. Nothing registered in 1b6e349 is left
  unbuilt. Verify: `uv run pytest tests/unit/experiment/test_decomposition.py
  tests/unit/test_partition_pilot.py tests/unit/test_likelihood_sesoi.py`; papers harvest at
  1b6e349.
- **Issue #258, second raters for the label audit (AJ 2026-11-10): PR #260, review clean.**
  `label_audit_page.py --second-rater` builds the page with no reveal for the human's 77 checked
  OpenStack items; `label_audit_agreement.py --second-raters` reads the store export back
  (research log, 2026-11-10). Eight fresh Opus rounds, the last clean (findings by round in the
  PR). Page published privately at claude.ai/artifact/QwjuoMD8S33CmBjNnesngv (rules:
  `scripts/label_audit/rater2-capabilities.json`; built from `scratch/audit-v2/batches`, rebuilt
  from the September check page). AJ shares it by email as Editor (needs-you). Read-back once
  labels arrive: `ArtifactData list answers`, then `list answers/<id>/items` with
  `out_dir scratch/rater2/export` per rater, then the docstring command to
  `datasets/results/label-audit-v2-rater2.json`. Follow-up: #259 (bootstrap speed).
  **Issue #270, a friendlier first visit (AJ 2026-11-12): PR #271 merged (2b4c403), review clean.** Practice
  item first, the rubric beside each item ("Tricky cases" toggle), friendly button names over
  the same five stored labels, a goal of 10 first, warm palette in `page.css` (shared with the
  check page). `test_..._keeps_its_published_instrument_word_for_word` pins definitions, rules,
  names, stored values and the rules file to the published page; the contrast test gates 4.5:1.
  Built page: main checkout `scratch/rater2/label-audit-rater2-ux.html`, built at 2b4c403 with
  the module docstring's `--second-rater` command (same 77 items, same order as the published
  build; no sideways scroll on any of them at 390 or 1920). Next: Heph republishes it to the
  same URL with `rater2-capabilities.json`; then the read-back (target 11-18). Verify:
  `uv run pytest tests/unit/corpus/test_label_audit_tools.py`.

- **Issue #232, five registered-design decisions (AJ 2026-10-30).**
  PR #246, the sized runs, is merged (0d12cc3; research log, 2026-11-02, "Six-cell, s′ and
  calibrated H2 simulations"): every H1 cell on s and s′ and H2 at K = 40 calibrated detect below δ.
  The table is printed by `log_tables.py sizing` and guarded in `test_log_tables.py`;
  registered-decisions "Stated power" quotes it.
  P4's numbers are merged, papers#123 (cb5e201; five review rounds and a verify pass, reports in
  `sphragis-data-local/p4-review/papers123-*.md`), harvest 87 verified against this main
  checkout, and on Overleaf (`make overleaf PAPER=org-house-style`, facd216). Next: a
  share-ready pass on P4 (papers `org-house-style/`): a one-figure design overview and a short
  glossary, reviewed until clean. papers#126 (branch `p4/share-ready`) shortens P4's data-read
  paragraph and names the itemized decision record, issue #250 (PR #251) (branch `docs/data-read-before`):
  registered-decisions "Data read before this report", one row per change with its log entry. Verify: `uv run pytest tests/unit/test_log_tables.py`, `harvest.py --check`
  here and in papers. Open for AJ (needs-you.md): the H1 + H2 sum on Qt's draws.
  **Share-ready review clean (2026-11-03):** rounds 1-6 and two verify passes
  (`sphragis-data-local/p4-review/share-ready-*.md`), the last 0 / 0 / 0. Merge order: this PR
  (#251), then papers#126, then `make overleaf PAPER=org-house-style`. papers#128 (unitless decimal
  ranges) is merged: papers#129 (de5dc6e), six independent review rounds and a verify pass
  (`sphragis-data-local/p4-review/papers129-*.md`). Next: the Reznik email draft (fleet queue
  item 4, Heph).
- **H2's development pilot and simulation (issue #228): done.**
  PR #229 (research log, 2026-10-29): the pilot is inconclusive and no grid K holds H2's null at
  both levels. PR #230 (2026-10-30, "H2 at K = 40 by chain"): the full simulation at K = 40 detects
  below δ at every spread point, +0.0109 at the sizing bound at 97.5% (K = 10: +0.0174), with its
  null 0.01325 against 0.0125 at that point. The registration took K = 40 with a calibrated
  critical p (#232, PR #233), and PR #246 ran its calibrated simulation; its detectable effect
  is in P4's Table II (papers#123).
- **Simulations under relation chains** (research log, 2026-10-22, "Relation chains simulated",
  and 2026-10-25, "Wikimedia at K = 20 by chain"): every organization's K and its full
  simulation at that K are read under chains (OpenStack 10, Wikimedia 20, Qt 10; Qt's moved from
  15 by change). `k-coverage-<org>-likelihood-chains.json` is a Gerrit test read's K source.
  The paper (papers#111: organizations table, calibration, a run-by-chain crossed interval) and
  the deck (talks#34) read the chain K artifacts and simulations. The deck's split figure and team
  readings still read the by-change development pilots, since no chain split files exist; its
  `chains_hold` asserts the verdicts match under chains.
  Every pilot, K and simulation now records the chains it drew by a digest of what a read takes
  from the chains file (`chains.chains_sha256`), and the coverage rule, the simulation, the test
  read and both gates refuse chains that differ; the artifacts made before the digest resolve
  through `cells.CHAINS_SHA256_BEFORE_RECORDED`. `require_test_read` checks the read's, its K's
  and its bounds' cluster unit against `registered_read` (Gerrit by chain, GitHub by change).
- **Qt's simulations** (IMPL 3d): the development pilot is read (H1 supported on likelihood), its
  planted check 5 passes (research log, 2026-10-18), and its K under the coverage rule and its
  simulation at that K are read by change (2026-10-18, 2026-10-19) and by chain, the Gerrit test
  read's unit (2026-10-22). Qt's generation runs stay off the
  repository (their predictions can repeat review text); the likelihood rescorings are committed.
  The guard knows any written-grant host's run by its content, 20 pre-grant Qt files aside
  (research log, 2026-10-19, "The published-text guard reads a granted host from its content").
  Every other run is published through `scripts/withhold_text.py`, which digests its model text
  and keys its plain prompt and rules hashes, 120 earlier files pinned as they are (research log,
  2026-10-19, "Plain hashes of generated text keyed for publication").
- **The GitHub replication family** (research log, 2026-10-18): all four collected, frozen and
  split-checked; Apache and .NET are members, LLVM and Grafana cannot qualify.
- **H2's foreign source is Chromium** (research log, 2026-10-27, "Chromium's pool covers every
  matched draw with its first project"): first in item 1's order, its pool's first project,
  `chromium/src`, covers all 80 matched draws and 40 partitions against Qt, so
  `decomposition.FOREIGN_SOURCE = "chromium"`. Fuchsia's pool also covers (2026-10-20) and is not
  used; AOSP's and V8's do not. Its development pilot was read on 2026-10-29 (inconclusive, +0.0107). The pool's raw data stay in
  `sphragis-data-local/chromium-pool/` (not published); its logs are in
  `datasets/logs/chromium-pool-2026-10-20/`.
- **H2 in the partition design** (research log, 2026-10-18): the matched foreign arms run
  beside each H1 partition run (`foreign_arms.sbatch`, chained decoder_check -> foreign_arms ->
  likelihood_score), `partition_pilot.py --hypothesis H2` reads the development cell, and
  `partition_sensitivity.sbatch` with `FOREIGN_SOURCE` simulates it (`power.cell_contrast`,
  `plan_cell`). Both read Qt's 22 development runs with their arms, submitted 2026-10-28 from
  9716914 (TIGRIS jobs 613360 to 613405, `foreign_arms.sbatch` with `FOREIGN_SOURCE=chromium` and
  the cleared pool, each followed `afterok` by `likelihood_score.sbatch`).

## Next

0. **Ready for 2027-02-01 (the route: research log, 2026-12-08).** The study runs under its OSF
   registration (jhnva) and goes to ASE 2027 (abstract 2027-03-04, paper 2027-03-10), ICSE 2028 the
   fallback. What the fetch, the runs and the paper need, as of 2026-12-22 (the OSF rows, 2026-12-24):

   | Needed | State |
   |---|---|
   | First OSF update filed, `seal.json` for the five organizations | ✅ filed 2026-12-19, a date that no longer opens the seal |
   | Second OSF update: the five steps added after registration | ✅ filed and accepted 2026-12-24; its date is in the five committed `seal.json` files and is the earliest one taken (`split.SEAL_OPENERS`), so they open on 2027-02-01. Copied 2026-12-24 beside the corpora of Apache and .NET here, and beside all five in `corpus-v3` on TIGRIS; each has the committed file's SHA-256 |
   | Third OSF update: held-out examples too long for the model are left out and counted (#337) | 📋 proposed 2026-12-25, not filed |
   | Readers and a test-window run path follow the seal (#302) | ✅ PR #315 |
   | Dedup fast enough for 25 months of Apache | ✅ PR #316, same output on all five corpora |
   | Apache: test-size projection | ✅ 13,795 changes |
   | .NET: test-size projection | ✅ 2,925 changes from the development rate, 3,445 from the refused one (`project-windows-dotnet-v3.json`); 📋 the simulations at both sizes, after its pilot |
   | Apache: compute for the test read | ❌ unplanned: about 33 hours a decoding pass from its pilot's jobs, two passes a run, so about 660 GPU-hours at K = 10, half of it a second pass that repeats the first (issue #332; research log, 2026-12-25) |
   | Apache, .NET: pilot (22 runs each), K, one-cell simulation | .NET: ✅ pilot, inconclusive; 📋 K and simulation wait for its check 5. Apache: 🔄 pilot running on TIGRIS |
   | Apache, .NET: check 5 (10 runs each on δ's plant, the marker if it fails) | .NET: ❌ δ's plant failed, 6 of 10; 🔄 the marker, jobs 1474813 to 1474842; withdrawn if it fails too. Apache: 🔄 δ's plant running |
   | Apache, .NET: the four registered H1 sensitivities | layout ✅ (not informative for .NET's C#); AI trailers ✅ and checkpoint lookup ✅ on development; backports ✅ rule in the code and the repository list fixed; readings beside the pilots: .NET ✅, Apache 📋. `partition_pilot.py` refuses a test read without all four |
   | Gerrit H1 and H2: K, simulations, check 5, chains, sensitivities on dev | ✅ |
   | Relation chains, AI trailers, backport lookup and sensitivity ids for the test window | 📋 scripts exist (`fetch_parents.py` for the new months, where a refetched month needs its old parents file gone; then `relation_chains.py --test-window`, its file committed before any test read; `ai_trailers.py --through-test`, `--window test`) |
   | After the fetch: every month re-refined, admissible partitions rechecked | 📋 a new raw month changes each refined month's source digest; the earlier windows are then read from the frozen split files (`corpus/frozen.py`) |
   | After the read: spread rule, `power_at_size.py`, rank-256 rerun | ✅ scripts exist; `power_at_size.py` draws the simulation's chains (#321) |
   | A Gerrit test read end to end (#314) | loader, fetch end, frozen windows, the two rules on test examples and test chains ✅ built; ❌ nothing writes the test window's own digest |
   | Anonymous, history-free export of this repository for double-anonymous review | ❌ not started |
   | Paper: sections that need no results | 📋 papers#178, open |
   | TIGRIS maintenance 2027-01-05 and 2027-02-09, 08:00 to 20:00 | plan runs around both |

1. Done (#298): `REPLICATION_MEMBERS` is Apache and .NET, as the registered plan's Table II
   names them; `replication_gate()` reads the family from them.
2. Done (#298): `ADMITTED_ORGANIZATIONS` is OpenStack, Wikimedia and Qt, as the registered plan
   names them; H2 is confirmatory on Qt against Chromium's pool. Once frozen, `decomposition_gate`
   refuses every read: no decomposition-sensitivity artifact bounds Wikimedia's H1 cell or Qt's
   H2 cell (`detectable_effects` returns only H1 bounds); `confirmatory_gate` is the registered
   read and is unaffected.
3. H2 as a Qt cell against a C++-matched foreign adapter (research log, 2026-10-14), in order:
   (a) done 2026-10-27: Chromium's pool covers every draw, first in the order, so
   `FOREIGN_SOURCE = "chromium"`; `partition_pilot.py`, `partition_sensitivity.py` and
   `rq1_pilot.py` refuse an H2 step against another source (`require_registered_source`). The pool,
   cleared of Qt's copies as the stop rule read it, was written on 2026-10-27 at the registered
   digest (research log, "Chromium's pool cleared of Qt's copies"):
   `sphragis-data-local/chromium-pool/cleared/chromium.jsonl` with its `.source.json` record, the
   file `rq1_pilot.py --foreign-pool` and `foreign_arms.sbatch FOREIGN_POOL` take. Both were
   copied to TIGRIS on 2026-10-28 (`~/ajsoftworks/sphragis-data/chromium-pool/cleared/`, sha256
   equal at both ends: `chromium.jsonl` 03f3faa3, its record 79c3267a); (b) done 2026-10-14: `registered_design`, `matched_clusters`, the
   gate's C++ population and `whole_hunk_supplement`; the commit that fixes the source sets
   `FOREIGN_SOURCE` before the first H2 development contrast, and a foreign pool over check 4 is
   recorded by setting `H2_WITHDRAWN`; (c) the matched foreign
   sampler is `holdout.matched_foreign_draw` (2026-10-14); the two foreign adapters per run in the
   partition jobs take `FOREIGN_SOURCE=chromium` and the cleared pool from the job's
   environment; the H2 development read and its simulation are done (PRs #229, #230, #246),
   though `detectable_effects` still returns only H1's bounds (item 2); (d) Qt's terms arrived 2026-10-15 and its host
   is in `REST_PERMITTED`: its fetch, freeze, split check, development pilot for K and both
   cells' simulation are done; what remains is the H2 test read over partitions through
   `require_test_read`.
4. PR #246 sized every H1 cell at six cells, which assumes Qt is admitted. If Qt is not admitted
   by 2026-11-20, rerun every cell's simulation at the admitted H1 cell count
   (`partition_sensitivity.py --cells`).
5. Decisions that are AJ's: purging changes withdrawn from the hosts out of the raw snapshots;
   GitHub Pro (Student Pack) for required checks on papers `main`. Decided 2026-10-19: AJ reads
   Chrome Infra's answer as a rate covering Chromium, AOSP and Fuchsia; by that reading Chromium's
   pool, first in the order, is H2's source (2026-10-27).

## Standing

A test window below its projected size is read with `power_at_size.py` run on its report
(`power_at_size.sbatch`, with `CHAINS=1` for OpenStack, Wikimedia and Qt), and its artifact passed to
the gate as `powers`.

The test window is sealed until its seal records the second OSF update (or in-principle acceptance)
and today has reached the fetch horizon, 2027-02-01 (`split.seal_refusal`). The five committed seals
record the update, filed 2026-12-24, so only the horizon keeps them shut. The registered
Stage 1 plan is papers `org-house-style/house-style-stage1-plan.pdf` at ff921a3, pinned to this
repository at f0a17f0. `make redact` before committing a fresh result, `make pull-logs` after a job finishes,
and `make docs-index` *after* staging, never before. A host is read only as its registry admits
it: Qt's REST API at the terms granted 2026-10-15, Chromium's, AOSP's and Fuchsia's under Chrome
Infra's rate answer of the same day (`REST_PERMITTED`); over git, AOSP alone
(`GIT_PERMITTED`).

## Cluster data root

TIGRIS/SPORC jobs now read and write under `$SPHRAGIS_DATA` (default
`$HOME/ajsoftworks/sphragis-data`, overridable), set by `sphragis/experiment/cluster-env.sh`:
`results/` (every `claim_result` output), `adapters/` (what was `$HOME/scratch`), `corpus/` and
`corpus-windows*` (what was `$HOME/corpus*`), and `hf-cache/hub` (`HF_HUB_CACHE`). `$HOME` itself
now holds only system files and `~/ajsoftworks`. `datasets-backup/` holds the second copy of `datasets/gerrit` and `datasets/gerrit-control`: the
raw REST snapshots are untracked and cannot be refetched, so `make backup-datasets` after every
fetch, which copies and then compares every file by sha256; `make backup-github` does the same for
the GitHub family's corpus (`datasets-backup/gerrit-github`). RC keeps no backups; the adapters
are not copied anywhere, since they regenerate from the corpus and a pinned commit.

Pinned worktrees are created under
`$HOME/ajsoftworks/sphragis-pinned`, a sibling checkout, not data. The 33 under
`$HOME/sphragis-pinned` were removed with `git worktree remove` on 2026-09-26 after checking that
every job log in them was already in `datasets/logs/` byte for byte and nothing else was untracked.
