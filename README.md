<div align="center">

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/seal-hero.svg"><img src="docs/assets/seal-hero-light.svg" alt="A crimson wax seal" width="240"></picture>

# Sphragis

### Can a model learn an organization's house style from the code it reviews?

*The corpus, the measurement, and the experiment behind a pre-registered study of whether a
coding agent adapted to one organization's review history learns that organization's
conventions, and what a declared boundary protects once it can.*

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![uv](https://img.shields.io/badge/uv-package_manager-DE5FE9?style=flat-square)](https://docs.astral.sh/uv/)
[![Pre-registered](https://img.shields.io/badge/OSF-pre--registered-B5179E?style=flat-square)](https://osf.io/jhnva)
[![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)

</div>

---

## What is this?

A coding agent becomes useful once it knows how an organization writes software: its internal
APIs, its error-handling patterns, its naming rules, what its reviewers reject. None of that is
in public training data. Organizations would gain from pooling what generalizes, but pooling
risks exposing proprietary practice.

That whole direction rests on one unverified premise: **that there is something
organization-specific to learn in the first place.** Sphragis tests the premise before anything
is built on it.

The study is confirmatory and its pass rule is fixed in advance, in code, in
[`sphragis/experiment/decomposition.py`](sphragis/experiment/decomposition.py). Its plan is registered on
OSF before any test data exist: the gate exists in order to be allowed to fail.

## Why "Sphragis"

A *sphragis* is a seal: the mark pressed into wax that shows whose a thing is and holds it
closed. Classical poets used one to stamp their identity into a work, and Theognis set his on
his verses so no one else could pass them off as their own. This repository asks whether an
organization leaves the same kind of mark in the code it reviews, and what a declared boundary
protects once that mark can be learned.

The apparatus also seals, literally: the confirmatory test window is defined and hashed before
anyone may collect it.

## Layout

```text
sphragis/
  corpus/      fetch, build, refine, dedup, split, freeze  the review corpus
  measure/     score, stats, contamination                 the instruments the gate reads
  experiment/  decomposition, partitions, neutral, runner  the gate, the runs and the checks
  provenance.py                                            commit, versions, platform
  durable.py, refusal.py                                   hard-stop-safe writes, refusals as exits
scripts/                    cluster jobs and analysis tools (docs/scripts.md)
harvest.py                  asserts every figure on the site against its artifact
docs/                       the documentation site: the protocol, the registered
                            decisions, the outcome-neutral tests, the artifact index
docs/research-log.md                                       the dated record
docs/superpowers/specs/                                    the design specs
docs/superpowers/plans/                                    task-by-task execution plans
```

## Quick start

```bash
make sync          # install
make test          # the suite
make lint          # ruff format + ruff check + ty
make docs          # build the documentation site into site/
```

## Documentation

The site is what a reader who is not going to read the code needs: the question and the
gate, every decision that is fixed before the seal opens with the evidence that chose it,
the checks that have to pass before the gate is read at all, and an index of every
committed measurement with the script that wrote it.

| page | holds |
|---|---|
| `docs/index.md` | the landing page |
| `docs/protocol.md` | the question, H1 and H2, the pass rule, the seal |
| `docs/registered-decisions.md` | every registered choice, the measurement behind it, and the data read before the Stage 1 report |
| `docs/outcome-neutral.md` | what must hold for the study to be interpretable |
| `docs/artifacts.md` | generated: every artifact under `datasets/results/` and its writer |
| `docs/scripts.md` | what the jobs and main tools under `scripts/` do, and the order H1 is read in |
| `docs/research-log.md` | the dated record, superseded readings included |

`make docs-serve` renders it locally with live reload. The site is published at
<https://ajbarea.github.io/sphragis/>. Each push to `main` that touches the docs builds and
deploys it.

`make docs-harvest` fails when a figure registered in `harvest.py` has drifted from its artifact
or the artifact index is stale. The test suite runs the same check, and also checks the dataset
page's table against its artifact and fails on an unregistered figure with three or more
decimals. `harvest.py` does not check shorter unregistered figures or the research log.

## Building a corpus

```bash
set -a; . ./.env; set +a   # .env.example says how to make the salt, once

uv run python -m sphragis.corpus fetch  --org openstack --month 2024-10
uv run python -m sphragis.corpus build  --org openstack
uv run python -m sphragis.corpus refine --org openstack   # label rules, from the raw snapshots
uv run python -m sphragis.corpus dedup  --org openstack   # reports, writes nothing
uv run python -m sphragis.corpus split  --org openstack   # reports, writes nothing
uv run python -m sphragis.corpus freeze --org openstack
uv run python -m sphragis.corpus verify --org openstack
uv run python -m sphragis.corpus verify --org openstack --reproduce   # reruns dedup and split
```

`refine` applies the data audit's label rules to every built month, and `dedup`, `split` and
`freeze` read only its output. `stamp` records the build rules on the months built before the
build recorded them (the legacy months only). `dedup` and `split` deliberately only report, so the corpus can be inspected before
anything is committed. `freeze` is the single stage that writes windows to disk, and
`verify` re-derives every window's hash and fails on drift. With `--reproduce` it also reruns
dedup and split from the refined examples and compares each window with its frozen file byte for
byte, which catches a change to code the rule digests do not cover.

Chromium's infra-dev list granted the REST API on 2026-10-15 at one client and no more than one
request a second; AJ reads the answer as a rate, not a count (research log, 2026-10-19), so Chromium
is fetched over REST scoped to every code project in Qt's training months, each month listed in
two-day ranges under the host's 10,000-result cap (`cli.REST_PERMITTED`, `GrantScope.listing_days`),
and its git host stays refused for bulk collection
(`sphragis.corpus.notedb.GIT_PERMITTED`). AJ reads that answer as covering AOSP at the same rate:
AOSP's git host is open only for the release tag whose trees `scripts/aosp_census.py` read, and
android-review's REST API only for the census's C++-majority projects and changes created
2024-10-01 to 2025-03-26 (`cli.REST_PERMITTED`'s scope). A scoped host answers only the
requests the client builds for it: the merged changes of a month the grant covers, or of any range
of days within one (not only the ranges a fetch registers; `scripts/host_scoping.py`'s ranged
counts use others), of one granted project (or of every project, none named, where the scope is
all of them, and then a project only by a name that reads as itself), and an admitted change's
comments or diffs (`cli.out_of_scope_request`), so a path that forgets its check fails closed. AJ reads the same
answer as covering fuchsia-review, scoped to every code project in Qt's training months, each
month listed whole (`GrantScope.every_project`). These grants name this
study's collector, not every clone, so
their hosts are read only on a machine that lists each of them in `~/.config/sphragis/grants`
(one host a line, `android.googlesource.com` and `android-review.googlesource.com` apart;
`sphragis.corpus.grants`). Gerrit keeps each
change's review record in the repository (NoteDb), and `--via git` reads it, one repository per
`--project`, into the same snapshot shape, from a host whose permission covers change refs (none
does yet); `build` then needs no network for those rows:

```bash
uv run python -m sphragis.corpus fetch --via git --org aosp --month 2024-11 \
    --project platform/hardware/interfaces
```

`build` is resumable: an already-built month is skipped, a month stopped partway resumes from
`raw/<month>.build.partial.jsonl`, and a second build of the same organization is refused while
one runs; `fetch` refuses to replace an existing snapshot. Pass `--overwrite` for either. This matters more than it sounds. A month of
OpenStack is 24 requests; the same month of Qt is 387, because Qt caps a page at ten
changes regardless of what you ask for.

The CLI also accepts `wikimedia`, `lineageos`, `qt`, `chromium`, `aosp` and `fuchsia` (Gerrit),
and `apache`, `llvm`, `dotnet`, `grafana`, `openjdk` and `hashicorp` (GitHub). A GitHub
organization is collected with `--via github`, which reads `GITHUB_TOKEN` (for example
`GITHUB_TOKEN=$(gh auth token)`). Other flags of the CLI:

- `--month YYYY-MM` and `--cutoff YYYY-MM-DD`: the month to fetch, and the date before which
  changes are dropped.
- `--project`, repeatable: restricts `fetch` to these projects. `--branch`, repeatable, restricts
  `--via git` to these branches.
- `--root`: the corpus directory, `datasets/gerrit` by default.
- `--request-interval`: the minimum seconds between requests to one host.
- `--allow-mixed-routes`: lets a month's route (rest or git) differ from the organization's other
  months.
- `--expect-month YYYY-MM`: `build` exits 0 if that month was built or is current, and with a
  distinct code if its snapshot is refused or missing.

The salt is what makes the pseudonyms irreversible and stable. Without a stable salt a
corpus built today will not compare with one built tomorrow, so the commands refuse to run
without it.

## Developing the model code on a local GPU

The registered 7B peaks at 22.8 to 41.1 GB allocated in rank-32 training (research log,
2026-10-03) and will not fit a typical desktop card, but the model code can be developed
against `Qwen2.5-Coder-1.5B` on a smaller card.

```bash
make gpu-local                                   # the experiment extra: cu130 torch on Linux
uv run --no-sync --extra experiment python -m sphragis.experiment.model \
    --smoke --model-id Qwen/Qwen2.5-Coder-1.5B-Instruct
```

`--no-sync` matters: the extra is not a default, so a plain `uv run` re-syncs it away.

`make test` here also runs the model-stack tests (`test_model_stack.py`,
`test_token_statistics.py`). In CI the `model-stack` job runs them, with the CPU build of torch; the
other jobs install `dev` without the extra, so they skip there. A skip for any other reason fails
the run.

## Running on the clusters

Jobs run on RIT Research Computing under the `fl-mlm` project account. TIGRIS (aarch64,
GH200 96 GB) is the default target; SPORC (x86_64, A100 40 GB, or H100 80 GB) is reached
through the same TIGRIS login and checkout. Both mount one `$HOME`, so uv and the venv are
built per machine type (`.venv-aarch64`, `.venv-x86_64`).

```bash
make deploy                                      # cluster checkout = this pushed commit
make cluster-env CLUSTER=sporc                   # once per machine type
make submit JOB=partition_run CLUSTER=sporc TIME=08:00:00 \
    SBATCH_ARGS=--export=ALL,ORG=openstack,PARTITION_SEED=<seed>,TRAIN_SIZE=<n>,SEEDS=<k>,RUN_TAG=sporc-a100
make submit JOB=rq1 SBATCH_ARGS=--export=ALL,MODE=windows   # the OpenStack against Qt contrast
```

`partition_run` is one run of the registered H1 reading; its `ORG`, `PARTITION_SEED`, `TRAIN_SIZE`
and `SEEDS` come from the organization's admissible list. [docs/scripts.md](docs/scripts.md) gives
the order the reading runs in.

`CLUSTER` is `tigris`, `sporc` or `sporc-h100`, and `ACCOUNT=` overrides the project account. Scripts keep their TIGRIS `#SBATCH` lines
and `submit` overrides them on the command line. Their `--time` values were measured on a
GH200, so pass `TIME` elsewhere. Off TIGRIS every result and adapter path gets the cluster
name as a suffix, so a run there never overwrites a GH200 result; `RUN_TAG` names it instead.
`SEEDS` and `TRAIN_SIZE` add `-s<seeds>` and `-n<size>` after it in the scripts that take them,
so another seed or size never overwrites the default run. Every result a job script writes
records its cluster, job and GPU,
including peak GPU memory, which training also logs as each adapter finishes: keep one result
set on one GPU type.

A result is written once: a job that finds its output present stops before the work starts, and
`OVERWRITE=1` replaces it deliberately. `LEGACY_CORPUS=1` lets a job read corpus files cut before
the current label rules, and the result records it. `SPHRAGIS_DATA` sets the cluster data root,
and `SPHRAGIS_CHECKOUT` the checkout a job runs from. `make deploy` refuses while jobs are queued
that its change could alter; `make deploy FORCE=1` overrides.

## Make targets

`make help` lists every target. The ones not shown above:

| target | does |
|---|---|
| `verify` | `lint` and `test`, then prints `LINT_RC`, `TEST_RC` and `ALL GREEN`; the gate to run before a commit |
| `fmt` | applies ruff formatting and autofixes |
| `test-cov` | the suite with coverage |
| `corpus-verify`, `corpus-reproduce` | `corpus verify` and `corpus verify --reproduce`, for the default `--org openstack` |
| `data-audit` | audits a built and refined corpus: drops, bots, successor kinds, the unregistered-bot queue (`ORGS=` names the organizations) |
| `redact`, `redact-check` | take third-party addresses out of the result artifacts, or report them; run `redact` before committing a fresh result, after `scripts/withhold_text.py` has digested its model text (the suite refuses a tracked result still carrying it) |
| `docs-index`, `docs-harvest` | regenerate `docs/artifacts.md` (after staging a result), or assert every figure on the site |
| `pull-logs`, `backup-datasets`, `backup-github` | copy the cluster's job logs into `datasets/logs`, or the raw snapshots (Gerrit, or the GitHub family's corpus) to the cluster's data root |
| `submit-pinned` | `submit` from a worktree pinned at this pushed commit, so a deploy cannot change what queued jobs run |
| `clean` | removes caches and build artifacts |

## Two invariants

**The measurement never needs a GPU.** No module under `sphragis/measure/` may import torch,
transformers, peft or datasets, and a test enforces it in a clean interpreter. The
outcome-neutral checks withdraw the organization they fail on, and a condition that can only be
exercised on a cluster is one that never fires.

**Dependencies are pinned, not floated.** This is a paper artifact that has to reproduce years
from now. That is the opposite policy from a testbed that rides its framework's latest release,
which is why this is its own repository rather than a directory inside one.

## Status

The corpus, the measurement and the experiment are built. Development-window readings are on
the site. The confirmatory read waits for the sealed test window, fetched from 2027-02-01. See [ROADMAP.md](ROADMAP.md).
