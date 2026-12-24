# Sphragis — Active Implementation Log

What is being built right now. The dated record of findings, numbers and corrections is
`docs/research-log.md`; milestones, open decisions and the Completed log are `ROADMAP.md`.
Figures are quoted from artifacts through `scripts/reading.py`, never transcribed.

---

## In flight

- **Issue #314, the test fetch joins the frozen windows (branch `feat/314-frozen-windows-join`).**
  `corpus/frozen.py`: once a corpus holds a month of the test fetch, the earlier windows are the
  frozen split files; late changes join no window and are counted. `relation_chains.py --test-window`
  and `partition_pilot.py --test-chains`: the test window's own chain file, the fifth step of the
  second OSF update. The two rules on test examples are in the code. Open: nothing writes the test window's digest or its funnel row
  yet (`freeze` writes the earlier windows only); needed after the fetch, before the paper.
  Verify: `uv run pytest tests/unit/corpus/test_frozen.py tests/unit/test_corpus_reads.py
  tests/unit/test_relation_chains.py tests/unit/test_partition_pilot.py
  tests/unit/test_admissible_partitions.py tests/unit/test_backport_lookup.py
  tests/unit/test_foreign_pool_coverage.py`.

- **Issue #314, a Gerrit organization's test read (branch `fix/314-test-read`).** Done: the loader
  asks the seal, the fetch ends at the window's end, no corpus file with a test-window example is
  trained on, the label audit and the funnel follow the seal (research log, 2026-12-22). Its open
  items are the entry above. Verify:
  `uv run pytest tests/unit/corpus/test_windowed.py tests/unit/test_rq1_pilot_guards.py
  tests/unit/test_dataset_funnel.py tests/unit/corpus/test_cli.py`.

- **Issue #312, the replication members before the fetch (branch `feat/member-pilots`).** Seals,
  the exact near-duplicate filter, the GitHub reading of the capture model. Apache's
  projection is written, and .NET's under the rule of 2026-12-22. Next: on TIGRIS copy the two corpora to
  `sphragis-data/corpus-v3/{apache,dotnet}`, then `submit-member.sh <org> pilot` and `planted`,
  then `partition_pilot.py --metric logprob_per_token --replication`, the simulations
  (`partition_sensitivity`, `METRIC=logprob_per_token RUN_TAG=rp1.0 CELLS=1`) and `k_coverage.py`.
  .NET also needs the null grid at its refused size (`PLANNED_FROM=refused RUNS=<K> NULL_ONLY=1`),
  given to `k_coverage.py --refused-grid`.
  Verify: `uv run pytest tests/unit/corpus/test_dedup.py tests/unit/corpus/test_split.py
  tests/unit/test_censoring.py tests/unit/experiment/test_neutral.py`.

- **Five steps added after registration.** .NET's planned test size, backports on GitHub,
  deduplicating test examples and reused Change-Ids, decided 2026-12-22 (PR #319); relation chains for
  test changes, proposed 2026-12-22 and decided with the OSF update (branch
  `feat/314-frozen-windows-join`): registered decisions, "Added after registration", and the research
  log. All five are in the code (PRs #320, #322 and branch `feat/github-backports`), and filed as
  the second OSF update, accepted 2026-12-24. Verify: `uv run pytest
  tests/unit/test_docs_site.py tests/unit/test_log_tables.py`.

- **Issue #313, the registered H1 sensitivities for Apache and .NET (branch
  `feat/github-backports`).** Done: the AI-trailer reading (`github_merges.py`), both checkpoint
  lookups on development, the GitHub backport rule with its fixed repository list
  (`github_release_lines.py`, `backports.github_backport`), and both development listings
  (`sensitivity-ids-{apache,dotnet}-dev.json`). Next: read them beside the development pilots; after
  the fetch, the same readers on the test window. The layout rule does not read C#: in
  the paper .NET's reading without layout-only revisions is marked not informative for C#, never as a
  check passed (research log, 2026-12-22). Verify: `uv run pytest tests/unit/test_github_release_lines.py
  tests/unit/test_github_merges.py tests/unit/test_sensitivity_ids.py
  tests/unit/corpus/test_backports.py tests/unit/corpus/test_lookup.py`.

- **Issue #302, readers and the git route follow the seal: done, PR #315 merged (795a88b).**
  `corpus/windowed.py` decides what a reader sees; `EVAL_WINDOW=test` runs the partition chain on the
  test window, tagged `-test`; `fetch --via git` refuses the window's months. What a Gerrit test read
  still needs is issue #314.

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
   | First OSF update filed, `seal.json` for the five organizations | ✅ filed 2026-12-19, a date that no longer opens the seal; seals beside the corpora of Apache and .NET, here and on TIGRIS; the Gerrit three still to copy |
   | Second OSF update: the five steps added after registration | ✅ filed and accepted 2026-12-24; its date is in the five committed `seal.json` files and is the earliest one taken (`split.SEAL_OPENERS`), so they open on 2027-02-01. 📋 The copies beside the corpora of Apache and .NET, here and on TIGRIS, still hold the first update's date and stay shut until they are copied again |
   | Readers and a test-window run path follow the seal (#302) | ✅ PR #315 |
   | Dedup fast enough for 25 months of Apache | ✅ on this branch, same output on all five corpora |
   | Apache: test-size projection | ✅ 13,795 changes |
   | .NET: test-size projection | ✅ 2,925 changes from the development rate, 3,445 from the refused one (`project-windows-dotnet-v3.json`); 📋 the simulations at both sizes, after its pilot |
   | Apache: compute for the test read | ❌ unplanned: an estimated 29 to 51 GPU-hours a decoding pass, two passes a run, K runs (research log, 2026-12-22); re-estimate from the pilot |
   | Apache, .NET: pilot (22 runs each), K, one-cell simulation | 🔄 pilots queued on TIGRIS 2026-12-22, jobs 1468451 to 1468588, pinned at cace12e; results copied to `sphragis-data-local/github/pilots/` |
   | Apache, .NET: check 5 (10 runs each on δ's plant, the marker if it fails) | 🔄 δ's plant queued, jobs 1468589 to 1468648 |
   | Apache, .NET: the four registered H1 sensitivities | layout ✅ (not informative for .NET's C#); AI trailers ✅ and checkpoint lookup ✅ on development; backports ✅ rule in the code and the repository list fixed; 📋 the readings beside the pilots. `partition_pilot.py` refuses a test read without all four |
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
