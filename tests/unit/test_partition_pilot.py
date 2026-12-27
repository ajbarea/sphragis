"""scripts/partition_pilot.py end to end: runs in, report out, and the report through the gates."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from sphragis.corpus.chains import chains_sha256
from sphragis.experiment import cells, decomposition, length, partitions
from sphragis.experiment.cells import (
    K_COVERAGE,
    REGISTERED_METRIC,
    REGISTERED_SENSITIVITIES,
    require_test_read,
)
from sphragis.experiment.grid import EvalRun, run_id
from sphragis.experiment.neutral import SCORED_IDENTITY
from sphragis.experiment.partitions import COVERAGE_NULL_TRIALS, spread_targets

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "partition_pilot", ROOT / "scripts" / "partition_pilot.py"
)
assert _spec is not None and _spec.loader is not None
partition_pilot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(partition_pilot)

ADMISSIBLE = [11, 4, 9, 2]
TRAIN_SIZE = 100
N = 24


def _results(org: str, seed: int) -> dict:
    """Own-half wins on every other change in each half; the sibling adapter never matches."""
    results = {}
    for window, first in ((f"{org}-a", 0), (f"{org}-b", N)):
        for trained in (f"{org}-a", f"{org}-b"):
            results[run_id(EvalRun(f"adapter:{trained}", window, seed))] = [
                {
                    "id": f"x{i}",
                    "change_id": f"c{i}",
                    "exact_match": 1.0 if trained == window and i % 2 == 0 else 0.0,
                }
                for i in range(first, first + N)
            ]
        # The base model, which every adapter beats on its own half (outcome-neutral check 2).
        results[run_id(EvalRun("base", window, None))] = [
            {"id": f"x{i}", "change_id": f"c{i}", "exact_match": 0.0}
            for i in range(first, first + N)
        ]
    return results


def _source(org: str, root: str, window: str = "dev") -> str:
    return f"train -> {window} windows under /data/{root}/{org}-a/refined"


#: The outcome-neutral battery a generation run records (`scripts/rq1_pilot.py`), one that held.
HELD = {"apparatus_holds": True, "checks": [{"name": "positive_control", "passed": True}]}


def _inputs(
    tmp_path: Path, org: str, window: str = "dev", battery: dict | None = HELD
) -> list[str]:
    admissible = tmp_path / "admissible.json"
    admissible.write_text(json.dumps({"admissible": ADMISSIBLE, "size_floor": TRAIN_SIZE}))
    runs = []
    for k, partition in enumerate(ADMISSIBLE, start=1):
        run = tmp_path / f"run-{k}.json"
        source = _source(org, f"corpus-partition-{org}-p{partition}", window)
        run.write_text(
            json.dumps(
                {
                    "seeds": [k],
                    "max_new_tokens": 256,
                    "lora_rank": 32,
                    "train_size": TRAIN_SIZE,
                    "corpora": {org: {"source": source}},
                    "results": _results(org, k),
                    **({} if battery is None else {"outcome_neutral": battery}),
                    # Every test-window run is made under the rule and records what it left out.
                    **({length.KEY: length.record({org: []})} if window == "test" else {}),
                }
            )
        )
        runs.append(str(run))
    return [*runs, "--admissible", str(admissible), "--org", org]


def _planted(tmp_path: Path, org: str) -> list[str]:
    """A planted development run that passes outcome-neutral check 5."""
    convention, fraction = cells.registered_plant(org)
    # cluster-env.sh tags the marker plant by its fraction alone.
    tag = f"{'' if convention == 'marker' else convention}{fraction}"
    root = f"corpus-partition-{org}-p{ADMISSIBLE[0]}-plant{tag}"
    results = {
        run_id(EvalRun(f"adapter:{trained}", window, 1)): [
            {"id": f"x{i}", "change_id": f"c{i}", "exact_match": float(i % 2)} for i in range(N)
        ]
        for window in (f"{org}-a", f"{org}-b")
        for trained in (f"{org}-a", f"{org}-b")
    }
    path = tmp_path / "planted.json"
    path.write_text(
        json.dumps(
            {
                "train_size": TRAIN_SIZE,
                "max_new_tokens": 256,
                "lora_rank": 32,
                "corpora": {h: {"source": _source(org, root)} for h in (f"{org}-a", f"{org}-b")},
                "verdict": {"verdict": "pass", "binding": True},
                "results": results,
                length.KEY: length.record({f"{org}-a": [], f"{org}-b": []}),
            }
        )
    )
    return ["--planted", str(path)]


# The development pilot K is sized on, and the per-run spread its simulation is calibrated to.
SIZING = {"sd_upper": 0.03}
PILOT = {"per_run": [0.02, -0.01, 0.005, 0.03], "runs_left_out": [], "sizing": SIZING}


def _sensitivity(
    tmp_path: Path, levels: list[float], bound: float, org: str, *, pilot: dict = PILOT
) -> Path:
    """A partition simulation calibrated on `pilot`, its bounds at both named spread targets: one
    cell for a replication member, two for one Gerrit organization on its two co-primary scores."""
    path = tmp_path / "sensitivity.json"
    cells = {k: {"minimum_detectable_effect": bound} for k in ("1", "2")}
    by_level = {str(c): {"by_cells": cells} for c in levels}
    targets = {name: {"by_level": by_level} for name in ("pilot_estimate", "sizing_bound_90")}
    path.write_text(
        json.dumps(
            {
                "org": org,
                "runs": len(ADMISSIBLE),
                "planned_changes": 1,
                "refused_changes": None,
                "spread_targets": spread_targets(pilot),
                "by_target": targets,
            }
        )
    )
    return path


def _sizing(tmp_path: Path, org: str, **fields: object) -> list[str]:
    """A development pilot that sized K at every run given."""
    path = tmp_path / "sizing.json"
    artifact = {"org": org, "window": "development", "k_source": "all runs", **PILOT}
    sizing = {**SIZING, "runs": len(ADMISSIBLE)}
    path.write_text(json.dumps({**artifact, "sizing": sizing, **fields}))
    return ["--sizing", str(path)]


def _chains(tmp_path: Path, org: str) -> list[str]:
    """A relation-chain artifact putting each change in a chain of its own."""
    path = tmp_path / "chains.json"
    chains = {f"c{i}": f"chain-c{i}" for i in range(2 * N)}
    train = {"clusters_by_change": 2 * N, "clusters_by_chain": 2 * N}
    path.write_text(json.dumps({"org": org, "change_chain": chains, "windows": {"train": train}}))
    return ["--chains", str(path)]


def _test_chains(tmp_path: Path, org: str, windows: tuple[str, ...] = ("test",)) -> list[str]:
    """The test window's own chain artifact, its first two changes in one chain."""
    path = tmp_path / f"relation-chains-{org}-test.json"
    chains = {f"c{i}": f"chain-c{max(i, 1)}" for i in range(2 * N)}
    counts = {"clusters_by_change": 2 * N, "clusters_by_chain": 2 * N - 1}
    held = {"org": org, "change_chain": chains, "windows": dict.fromkeys(windows, counts)}
    held["authored_patch_sets_without_parents"] = 3
    path.write_text(json.dumps(held))
    _commit(path)
    return ["--test-chains", str(path)]


def _commit(path: Path) -> None:
    """Commit `path` alone in a repository of its own directory."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    who = ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "core.hooksPath=/dev/null"]
    for step in (["init", "-q"], ["add", path.name], [*who, "commit", "-q", "-m", "chains"]):
        subprocess.run(["git", *step], cwd=path.parent, env=env, check=True)


def _by_chain(path: Path, chains: str) -> None:
    """Mark an artifact as made under relation chains, as a chain simulation writes it."""
    artifact = json.loads(path.read_text())
    artifact["cluster_unit"] = _chain_unit(chains)
    path.write_text(json.dumps(artifact))


def _chain_unit(chains: str) -> dict:
    """The unit an artifact drawn from the chains file `chains` records."""
    return {
        "unit": "chain",
        "file": chains,
        "sha256": chains_sha256(json.loads(Path(chains).read_text())),
    }


@pytest.fixture(autouse=True)
def _members_plant_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    """LLVM, read here as a member, has no registered check 5 (`cells.registered_plant` refuses it);
    these tests register the code plant for it, and for Apache, whatever `cells` says."""
    members = {org: (cells.PLANT_CONVENTION, cells.PLANT_FRACTION) for org in ("apache", "llvm")}
    monkeypatch.setattr(cells, "PLANT_BY_ORG", {**cells.PLANT_BY_ORG, **members})


@pytest.fixture(autouse=True)
def _aosp_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    """The synthetic H2 runs here carry AOSP arms from pool `p1`; registering both lets the
    source and pool guards admit them."""
    monkeypatch.setattr(decomposition, "FOREIGN_SOURCE", "aosp")
    monkeypatch.setattr(decomposition, "FOREIGN_POOL_SHA256", "p1")
    # The synthetic runs number `ADMISSIBLE`; registering that as H2's K reads them at it.
    monkeypatch.setattr(decomposition, "H2_RUNS", len(ADMISSIBLE))


def _main(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["partition_pilot.py", *argv])
    partition_pilot.main()


def test_a_gerrit_pilot_writes_its_report_with_the_cell_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "pilot.json"
    sensitivity = _sensitivity(tmp_path, [0.975, 0.95], 0.4, "openstack")
    _main(
        monkeypatch,
        [
            *_inputs(tmp_path, "openstack"),
            "--sensitivity",
            str(sensitivity),
            "--spread-target",
            "pilot_estimate",
            "--h1-cells",
            "1",
            "--out",
            str(out),
        ],
    )
    report = json.loads(out.read_text())
    assert report["levels"] == [0.975, 0.95]
    assert report["org"] == "openstack"
    assert report["bounds"] == {"0.975": 0.4, "0.95": 0.4}
    assert report["sensitivity"]["cell"] == ["H1", None]


def test_an_h1_read_takes_no_bounds_simulated_for_h2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sensitivity = _sensitivity(tmp_path, [0.975, 0.95], 0.4, "openstack")
    simulated = json.loads(sensitivity.read_text())
    sensitivity.write_text(json.dumps({**simulated, "hypothesis": "H2", "foreign_source": "aosp"}))
    argv = [*_inputs(tmp_path, "openstack"), "--sensitivity", str(sensitivity)]
    argv += ["--spread-target", "pilot_estimate", "--h1-cells", "1"]
    with pytest.raises(SystemExit, match=r"of the cell \('H2', 'aosp'\), not \('H1', None\)"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "pilot.json")])
    assert not (tmp_path / "pilot.json").exists()


def _registered_without(
    tmp_path: Path, org: str, ids: dict[str, list[str]] | None = None
) -> list[str]:
    """Every registered sensitivity for a test read, from one listing over every example."""
    path = tmp_path / f"sensitivity-ids-{org}-test.json"
    listing = {
        "org": org,
        "window": "test",
        "ids": ids or {name: [] for name in REGISTERED_SENSITIVITIES},
        "universe": [f"x{i}" for i in range(2 * N)],
    }
    path.write_text(json.dumps(listing))
    return [arg for name in listing["ids"] for arg in ("--without", f"{name}={path}")]


def _replication_argv(
    tmp_path: Path,
    window: str,
    bound: float = 0.4,
    simulated: str = "apache",
    ids: dict[str, list[str]] | None = None,
) -> list[str]:
    level = decomposition.REPLICATION_CONFIDENCE
    sensitivity = _sensitivity(tmp_path, [level], bound, simulated)
    argv = [
        *(_registered_without(tmp_path, "apache", ids) if window == "test" else []),
        *_inputs(tmp_path, "apache", window),
        *(
            [*_planted(tmp_path, "apache"), *_sizing(tmp_path, "apache")]
            if window == "test"
            else []
        ),
        "--replication",
        "--sensitivity",
        str(sensitivity),
        "--spread-target",
        "sizing_bound_90",
    ]
    if window == "test":
        argv = _registered_metric(argv)
    return [*argv, "--out", str(tmp_path / "pilot.json")]


@pytest.fixture
def members(monkeypatch: pytest.MonkeyPatch) -> None:
    """Apache a frozen replication member, OpenStack the one admitted Gerrit organization."""
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", ("apache",))
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack",))


def _simulation(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "sensitivity.json").read_text())


def test_a_replication_member_reads_its_test_window_through_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    level = decomposition.REPLICATION_CONFIDENCE
    _main(monkeypatch, _replication_argv(tmp_path, "test"))
    report = json.loads((tmp_path / "pilot.json").read_text())
    assert report["levels"] == [level] and report["window"] == "test"
    assert report["planted_convention"]["passed"] is True
    assert report["sensitivity"]["org"] == "apache" and report["k_source"].endswith(": runs")
    simulations = {"apache": _simulation(tmp_path)}
    gate = decomposition.replication_gate({"apache": report}, simulations=simulations)
    assert gate["cells"]["apache"]["verdict"] == report["verdicts"][str(level)] == "supported"
    assert gate["partial_conjunction"]["at_least"] == 1
    assert gate["cells"]["apache"]["size"] == {"projected": 1, "realised": report["changes"]}
    assert gate["below_projection"] == []


def test_a_member_with_a_refused_rate_reads_only_under_a_k_found_at_both_sizes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """.NET's case: its K and its bound each record the size its refused training rate gives."""
    argv = _replication_argv(tmp_path, "test")
    simulated = tmp_path / "sensitivity.json"
    simulated.write_text(json.dumps({**_simulation(tmp_path), "refused_changes": 9}))
    with pytest.raises(SystemExit, match="refused size None, and its projection refused 9"):
        _main(monkeypatch, argv)
    sizing = tmp_path / "sizing.json"
    beside = {"refused_rate": {"planned_changes": 9}}
    sizing.write_text(json.dumps({**json.loads(sizing.read_text()), **beside}))
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "pilot.json").read_text())
    assert report["k_from"]["refused_changes"] == report["sensitivity"]["refused_changes"] == 9
    simulations = {"apache": _simulation(tmp_path)}
    gate = decomposition.replication_gate({"apache": report}, simulations=simulations)
    assert gate["cells"]["apache"]["verdict"] == "supported"


def test_the_gate_refuses_a_members_development_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    _main(monkeypatch, _replication_argv(tmp_path, "dev"))
    report = json.loads((tmp_path / "pilot.json").read_text())
    assert report["window"] == "development"
    with pytest.raises(ValueError, match="development window"):
        decomposition.replication_gate(
            {"apache": report}, simulations={"apache": _simulation(tmp_path)}
        )


@pytest.mark.parametrize("org", ["apache", "openstack"])
@pytest.mark.parametrize(
    ("drop", "extra", "match"),
    [
        ("--sensitivity", [], "needs --sensitivity"),
        ("--sizing", [], "needs --sizing"),
        (None, ["--bootstrap-seed", "8"], "registered 10000 at 7"),
        (None, ["--resamples", "20000"], "registered 10000 at 7"),
    ],
)
def test_a_test_window_is_read_only_under_what_was_fixed_before_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    members: None,
    org: str,
    drop: str | None,
    extra: list[str],
    match: str,
) -> None:
    sensitivity = _sensitivity(tmp_path, [0.975, 0.95], 0.4, org)
    given = {
        "--sensitivity": ["--sensitivity", str(sensitivity)],
        "--sizing": _sizing(tmp_path, org),
    }
    argv = [*_inputs(tmp_path, org, "test"), *_planted(tmp_path, org), *extra]
    argv += [a for flag, args in given.items() if flag != drop for a in args]
    argv += ["--replication"] if org == "apache" else ["--h1-cells", "2"]
    argv = _registered_metric(argv)
    with pytest.raises(SystemExit, match=match):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o.json")])
    assert not (tmp_path / "o.json").exists()


def test_a_members_test_window_waits_for_the_freeze(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", None)
    with pytest.raises(SystemExit, match="not a frozen replication member"):
        _main(monkeypatch, _replication_argv(tmp_path, "test"))


def test_bounds_come_from_the_organizations_own_simulation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="simulates openstack, not apache"):
        _main(monkeypatch, _replication_argv(tmp_path, "dev", simulated="openstack"))


def test_runs_decoded_at_different_penalties_are_not_read_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run without a recorded penalty decoded at the checkpoint's 1.1, not at 1.0."""
    argv = _inputs(tmp_path, "openstack")
    first = Path(argv[0])
    first.write_text(json.dumps(json.loads(first.read_text()) | {"repetition_penalty": [1.0]}))
    with pytest.raises(SystemExit, match="decoded differently"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o.json")])


def _with_likelihood(argv: list[str]) -> None:
    """Give every row of the written runs a per-token log-probability: exact match, shifted."""
    for path in argv:
        if not path.endswith(".json") or "run-" not in path:
            continue
        run = json.loads(Path(path).read_text())
        for arm, rows in run["results"].items():
            # The base model a nat per token below every adapter (outcome-neutral check 2).
            below = 2.0 if arm.startswith("base|") else 1.0
            for row in rows:
                row["logprob_per_token"] = row["exact_match"] - below
                row["logprob"] = 10 * (row["exact_match"] - 1.0)
                row["logprob_per_token:other"] = (row["exact_match"] - 1.0) / 2
        Path(path).write_text(json.dumps(run))


def _registered_metric(argv: list[str]) -> list[str]:
    """A test read as registered: its runs scored on the registered metric, its planted run and
    bounds made on it, and its K from a coverage artifact over the pilot `--sizing` names."""
    _with_likelihood(argv)
    for arg in argv:
        path = Path(arg)
        if path.name in ("planted.json", "sensitivity.json") and path.is_file():
            path.write_text(
                json.dumps(json.loads(path.read_text()) | {"metric": REGISTERED_METRIC})
            )
        if path.name == "sizing.json" and path.is_file():
            pilot = json.loads(path.read_text())
            coverage = {
                "kind": K_COVERAGE,
                "org": pilot.get("org"),
                "metric": REGISTERED_METRIC,
                "runs": pilot["sizing"]["runs"],
                # The sizes K was found at, the simulation's (`cells.require_both_sizes`).
                "planned_changes": 1,
                "refused_rate": None,
                # H2's K is the coverage rule read at its registered K (`k_coverage.py
                # --registered-runs`).
                **(
                    {"registered_runs": pilot["sizing"]["runs"]}
                    if pilot.get("hypothesis") == "H2"
                    else {}
                ),
                "spread_targets": spread_targets(pilot),
                # A coverage artifact is made for its pilot's cell, H1's or H2's.
                **{k: pilot[k] for k in ("hypothesis", "foreign_source") if k in pilot},
                # A coverage artifact is made in the unit of the pilot it covers.
                **({"cluster_unit": pilot["cluster_unit"]} if "cluster_unit" in pilot else {}),
            }
            path.write_text(json.dumps(coverage))
    return [*argv, "--metric", REGISTERED_METRIC]


def test_a_run_without_the_metric_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _inputs(tmp_path, "openstack")
    with pytest.raises(SystemExit, match="carry no logprob_per_token"):
        _main(
            monkeypatch, [*argv, "--metric", "logprob_per_token", "--out", str(tmp_path / "o.json")]
        )


def test_an_unregistered_metric_reports_nothing_against_a_sesoi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The estimate and intervals stand; verdicts, margins and K wait on a registered SESOI."""
    argv = _inputs(tmp_path, "openstack")
    _with_likelihood(argv)
    out = tmp_path / "o.json"
    _main(monkeypatch, [*argv, "--metric", "logprob", "--out", str(out)])
    report = json.loads(out.read_text())
    assert report["metric"] == "logprob" and report["sesoi"] is None
    assert report["intervals"] and report["estimate"] is not None
    assert report["verdicts"] is None and report["within_sesoi"] is None
    assert report["sizing"]["runs"] is None


def test_the_per_token_likelihood_reads_its_registered_sesoi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The SESOI comes from likelihood-sesoi.json, and every reading compares against it."""
    registered = tmp_path / "likelihood-sesoi.json"
    registered.write_text(json.dumps({"sesoi": 0.5}))
    import sphragis.experiment.decomposition as decomposition

    monkeypatch.setattr(decomposition, "LIKELIHOOD_SESOI", registered)
    argv = _inputs(tmp_path, "openstack")
    _with_likelihood(argv)
    out = tmp_path / "o.json"
    _main(monkeypatch, [*argv, "--metric", "logprob_per_token", "--out", str(out)])
    report = json.loads(out.read_text())
    assert report["sesoi"] == 0.5
    assert report["verdicts"] is not None and report["sizing"]["runs"] is not None


def test_k_is_not_sized_on_an_unregistered_metric(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _inputs(tmp_path, "openstack")
    _with_likelihood(argv)
    sizing = tmp_path / "sizing.json"
    sizing.write_text(json.dumps(PILOT))
    with pytest.raises(SystemExit, match="no registered SESOI"):
        _main(
            monkeypatch,
            [
                *argv,
                "--metric",
                "logprob",
                "--sizing",
                str(sizing),
                "--out",
                str(tmp_path / "o.json"),
            ],
        )


def test_a_run_with_one_half_on_the_test_window_is_not_read_as_development(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _inputs(tmp_path, "openstack")
    first = Path(argv[0])
    run = json.loads(first.read_text())
    run["corpora"]["openstack-b"] = {
        "source": run["corpora"]["openstack"]["source"].replace("-> dev", "-> test")
    }
    first.write_text(json.dumps(run))
    with pytest.raises(SystemExit, match="not one of the two windows"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o.json")])


@pytest.mark.parametrize(
    ("org", "flag"),
    [("apache", []), ("openstack", ["--replication"]), ("openjdk", [])],
)
def test_replication_is_for_the_github_family_and_every_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, org: str, flag: list[str]
) -> None:
    with pytest.raises(SystemExit, match="--replication|not a registered Gerrit organization"):
        _main(monkeypatch, [*_inputs(tmp_path, org), *flag, "--out", str(tmp_path / "o.json")])


@pytest.mark.parametrize(
    ("extra", "bound", "frozen", "match"),
    [
        (["--resamples", "1500"], 0.4, None, "between draws"),
        (["--resamples", "500"], 0.4, None, "at least 1000"),
        (["--hypotheses", "3"], 0.4, None, "--hypotheses does not apply"),
        (["--h1-cells", "2"], 0.4, None, "--h1-cells 1"),
        ([], 0.4, ("llvm",), "not among the frozen members"),
        ([], 0.0, None, "not detectable effects"),
    ],
)
def test_a_replication_pilot_refuses_what_the_gate_would_refuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    extra: list[str],
    bound: float,
    frozen: tuple[str, ...] | None,
    match: str,
) -> None:
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", frozen)
    sensitivity = _sensitivity(tmp_path, [decomposition.REPLICATION_CONFIDENCE], bound, "apache")
    argv = [
        *_inputs(tmp_path, "apache"),
        "--replication",
        "--sensitivity",
        str(sensitivity),
        "--spread-target",
        "pilot_estimate",
        *extra,
        "--out",
        str(tmp_path / "o.json"),
    ]
    with pytest.raises(SystemExit, match=match):
        _main(monkeypatch, argv)
    assert not (tmp_path / "o.json").exists()


def test_a_test_read_refuses_a_simulation_at_another_k(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _replication_argv(tmp_path, "test")
    sensitivity = json.loads((tmp_path / "sensitivity.json").read_text())
    (tmp_path / "sensitivity.json").write_text(json.dumps({**sensitivity, "runs": 24}))
    with pytest.raises(SystemExit, match="sensitivity is at K = 24"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "pilot.json").exists()


def test_a_test_read_refuses_a_pilot_that_does_not_name_its_organization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _replication_argv(tmp_path, "test")
    sizing = json.loads((tmp_path / "sizing.json").read_text())
    del sizing["org"]
    (tmp_path / "sizing.json").write_text(json.dumps(sizing))
    with pytest.raises(SystemExit, match="does not name its organization"):
        _main(monkeypatch, argv)


def test_a_test_read_refuses_a_pilot_as_its_k_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """The coverage rule fixes K, so the pilot's own sizing alone is no K for a test read."""
    argv = _gerrit_test_argv(tmp_path)
    pilot = {"org": "openstack", "window": "development", "k_source": "all runs", **PILOT}
    pilot |= {"metric": REGISTERED_METRIC, "sizing": {**SIZING, "runs": len(ADMISSIBLE)}}
    (tmp_path / "sizing.json").write_text(json.dumps(pilot))
    with pytest.raises(SystemExit, match="is not a K coverage artifact"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "o.json").exists()


def test_every_half_must_be_built_from_the_runs_admissible_partition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _inputs(tmp_path, "openstack")
    first = Path(argv[0])
    run = json.loads(first.read_text())
    run["corpora"]["openstack-b"] = {
        "source": _source("openstack", "corpus-partition-openstack-p99")
    }
    first.write_text(json.dumps(run))
    with pytest.raises(SystemExit, match="must use admissible partition"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o.json")])


def _gerrit_test_argv(
    tmp_path: Path,
    *extra: str,
    pilot: dict = PILOT,
    names: tuple[str, ...] = REGISTERED_SENSITIVITIES,
) -> list[str]:
    sensitivity = _sensitivity(tmp_path, [0.975, 0.95], 0.4, "openstack", pilot=pilot)
    chains = _chains(tmp_path, "openstack")
    sizing = _sizing(tmp_path, "openstack")
    for made in (sensitivity, Path(sizing[1])):
        _by_chain(made, chains[1])
    argv = [
        *_inputs(tmp_path, "openstack", "test"),
        *_planted(tmp_path, "openstack"),
        *sizing,
        *_registered_without(tmp_path, "openstack", {name: [] for name in names}),
        "--sensitivity",
        str(sensitivity),
        *chains,
        *_test_chains(tmp_path, "openstack"),
        *extra,
    ]
    return [*_registered_metric(argv), "--out", str(tmp_path / "o.json")]


def test_a_test_read_draws_the_test_chains_and_records_both_digests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    _main(monkeypatch, argv)
    recorded = json.loads((tmp_path / "o.json").read_text())["cluster_unit"]
    frozen, test = (argv[argv.index(name) + 1] for name in ("--chains", "--test-chains"))
    assert recorded["sha256"] == _chain_unit(frozen)["sha256"]
    assert recorded["test_sha256"] == chains_sha256(json.loads(Path(test).read_text()), "test")
    assert (recorded["changes"], recorded["chains"]) == (2 * N, 2 * N - 1)
    assert recorded["authored_patch_sets_without_parents"] == 3


def test_a_test_read_takes_only_the_organizations_one_committed_test_chain_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    at = argv.index("--test-chains") + 1
    path = Path(argv[at])
    renamed = path.with_name("relation-chains-openstack-test-2.json")
    renamed.write_text(path.read_text())
    _commit(renamed)
    with pytest.raises(SystemExit, match="is not openstack's one test chain file"):
        _main(monkeypatch, [*argv[:at], str(renamed), *argv[at + 1 :]])
    path.write_text(path.read_text() + " ")
    with pytest.raises(SystemExit, match="is not committed as it stands"):
        _main(monkeypatch, argv)


def test_a_test_read_refuses_another_organizations_frozen_chains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    frozen = Path(argv[argv.index("--chains") + 1])
    frozen.write_text(json.dumps({**json.loads(frozen.read_text()), "org": "qt"}))
    with pytest.raises(SystemExit, match="the chain artifact is 'qt''s"):
        _main(monkeypatch, argv)


def test_a_test_read_by_chain_needs_the_test_windows_own_chains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    at = argv.index("--test-chains")
    with pytest.raises(SystemExit, match="--test-chains goes with --chains"):
        _main(monkeypatch, [*argv[:at], *argv[at + 2 :]])
    _test_chains(tmp_path, "openstack", ("test", "train"))
    with pytest.raises(SystemExit, match="not test"):
        _main(monkeypatch, argv)


def test_the_test_windows_chains_do_not_stand_in_for_the_frozen_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), "--chains", _test_chains(tmp_path, "openstack")[1]]
    with pytest.raises(SystemExit, match="has no training chains"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o.json")])


def test_a_development_read_takes_no_test_chains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), *_chains(tmp_path, "openstack")]
    argv += _test_chains(tmp_path, "openstack")
    with pytest.raises(SystemExit, match="--test-chains goes with --chains"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o.json")])


def test_a_chain_test_read_takes_the_k_artifact_k_coverage_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """The artifact is the script's own output and carries the pilot's unit."""
    argv = _gerrit_test_argv(tmp_path)
    chains = argv[argv.index("--chains") + 1]
    unit = _chain_unit(chains)
    pilot: dict = {"org": "openstack", "window": "development", "metric": REGISTERED_METRIC}
    pilot |= PILOT | {"levels": [0.95], "sizing": {**SIZING, "runs": 4}, "cluster_unit": unit}
    null = {"null_false_positive": {"0.95": 0.001}}
    simulation = {
        "org": "openstack",
        "metric": REGISTERED_METRIC,
        "runs": 4,
        "null_trials": COVERAGE_NULL_TRIALS,
        "planned_changes": 1,
        "spread_targets": spread_targets(pilot),
        "by_target": {"sizing_bound_90": null},
        "cluster_unit": unit,
    }
    files = {"pilot": pilot, "grid": simulation}
    for name, artifact in files.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(artifact))
    # K = 4 is the grid's only point, so the rule reads it without the registered grid.
    monkeypatch.setattr(partitions, "K_GRID", (4,))
    spec = importlib.util.spec_from_file_location("k_coverage", ROOT / "scripts" / "k_coverage.py")
    assert spec is not None and spec.loader is not None
    k_coverage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(k_coverage)
    # The script names a chain K by its unit, so the read takes it under that name.
    sizing = tmp_path / "k-coverage-openstack-likelihood-chains.json"
    argv[argv.index("--sizing") + 1] = str(sizing)
    monkeypatch.setattr(
        sys,
        "argv",
        ["k_coverage.py", "--pilot", str(tmp_path / "pilot.json"), "--org", "openstack"]
        + ["--grid", str(tmp_path / "grid.json"), "--out", str(sizing)],
    )
    k_coverage.main()
    assert json.loads(sizing.read_text())["cluster_unit"] == unit
    _main(monkeypatch, argv)
    assert json.loads((tmp_path / "o.json").read_text())["k_from"]["runs"] == 4


def test_a_gerrit_test_read_takes_its_levels_cells_and_target_from_the_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    _main(monkeypatch, _gerrit_test_argv(tmp_path))
    report = json.loads((tmp_path / "o.json").read_text())
    registered = decomposition.registered_read("openstack")
    assert report["levels"] == registered["levels"] == [0.95]
    assert report["sensitivity"]["spread_target"] == "sizing_bound_90"
    assert report["sensitivity"]["cells"] == 2


@pytest.mark.parametrize(
    "extra",
    [
        ["--hypotheses", "2"],
        ["--spread-target", "pilot_estimate"],
        ["--h1-cells", "1"],
    ],
)
def test_a_test_read_refuses_a_choice_that_differs_from_the_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, extra: list[str]
) -> None:
    with pytest.raises(SystemExit, match="differ from the registered"):
        _main(monkeypatch, _gerrit_test_argv(tmp_path, *extra))
    assert not (tmp_path / "o.json").exists()


def _on_coprimary(argv: list[str]) -> list[str]:
    """A registered test read's arguments moved to the co-primary score: every run row scores it,
    and its bounds and K source are made on it; its check 5 stays the cell's, on the registered
    score, which is the only planted run a scorer writes."""
    from sphragis.experiment.decomposition import COPRIMARY_METRIC

    for arg in argv:
        path = Path(arg)
        if not (arg.endswith(".json") and path.is_file()):
            continue
        record = json.loads(path.read_text())
        if "run-" in arg:
            for rows in record["results"].values():
                for row in rows:
                    row[COPRIMARY_METRIC] = row["logprob_per_token"] / 2
        elif path.name in ("sensitivity.json", "sizing.json"):
            record["metric"] = COPRIMARY_METRIC
            # The co-primary's K source is the coverage rule read at the cell's K
            # (`k_coverage.py --registered-runs`).
            if record.get("kind") == K_COVERAGE:
                record["registered_runs"] = record["runs"]
        path.write_text(json.dumps(record))
    at = argv.index("--metric") + 1
    return [*argv[:at], COPRIMARY_METRIC, *argv[at + 1 :]]


def test_a_gerrit_test_read_on_the_coprimary_score_is_registered_on_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    from sphragis.experiment.decomposition import COPRIMARY_METRIC

    argv = _on_coprimary(_gerrit_test_argv(tmp_path))
    # Its K source is the coverage rule read at the s cell's K; one the grid found is refused.
    sizing = tmp_path / "sizing.json"
    coverage = json.loads(sizing.read_text())
    sizing.write_text(json.dumps({k: v for k, v in coverage.items() if k != "registered_runs"}))
    with pytest.raises(SystemExit, match="its K source is not the coverage rule read at K"):
        _main(monkeypatch, argv)
    sizing.write_text(json.dumps(coverage))
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "o.json").read_text())
    assert report["metric"] == COPRIMARY_METRIC
    assert report["sensitivity"]["cells"] == 2
    assert report["k_from"]["registered_runs"] == report["runs"]


def test_a_replication_member_is_not_read_on_the_coprimary_score(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """The co-primary is H1's on the Gerrit cells; the GitHub family reads the whole score."""
    with pytest.raises(SystemExit, match="differ from the registered"):
        _main(
            monkeypatch,
            _on_coprimary(_replication_argv(tmp_path, "test")[:-2])
            + ["--out", str(tmp_path / "pilot.json")],
        )


def test_a_test_read_refuses_a_simulation_calibrated_on_another_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    other = {**PILOT, "per_run": [0.01, 0.0, 0.002, 0.04]}
    with pytest.raises(SystemExit, match="calibrated on another pilot"):
        _main(monkeypatch, _gerrit_test_argv(tmp_path, pilot=other))
    assert not (tmp_path / "o.json").exists()


def test_a_gerrit_test_read_waits_for_the_admitted_organizations_to_be_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", None)
    with pytest.raises(SystemExit, match="frozen admitted"):
        _main(monkeypatch, _gerrit_test_argv(tmp_path))


def test_a_test_read_of_an_organization_outside_the_frozen_members_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", ("llvm",))
    with pytest.raises(SystemExit, match="not among the frozen members"):
        _main(monkeypatch, _replication_argv(tmp_path, "test"))
    assert not (tmp_path / "pilot.json").exists()


def test_a_development_read_needs_no_calibration_from_its_sizing_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "minimal.json"
    path.write_text(json.dumps({"k_source": "all runs", "sizing": {"runs": len(ADMISSIBLE)}}))
    out = tmp_path / "o.json"
    _main(monkeypatch, [*_inputs(tmp_path, "openstack"), "--sizing", str(path), "--out", str(out)])
    assert "spread_targets" not in json.loads(out.read_text())["k_from"]


def _ids(
    tmp_path: Path,
    ids: list[str],
    *,
    org: str = "openstack",
    window: str = "dev",
    universe: list[str] | None = None,
) -> Path:
    path = tmp_path / "sensitivity-ids.json"
    every = [f"x{i}" for i in range(2 * N)] if universe is None else universe
    listing = {"org": org, "window": window, "ids": {"ai_assisted": ids}, "universe": every}
    path.write_text(json.dumps(listing))
    return path


def test_a_sensitivity_reads_the_cell_again_without_its_examples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "pilot.json"
    # Own wins on every even example; drop them all and the cell falls to zero.
    even = [f"x{i}" for i in range(0, 2 * N, 2)]
    ids = _ids(tmp_path, even)
    _main(
        monkeypatch,
        [*_inputs(tmp_path, "openstack"), "--without", f"ai_assisted={ids}", "--out", str(out)],
    )
    report = json.loads(out.read_text())
    assert report["estimate"] == pytest.approx(0.5)
    reduced = report["without"]["ai_assisted"]
    assert reduced["estimate"] == pytest.approx(0.0) and reduced["removed"] == len(even)
    assert reduced["examples"] == report["examples"] - len(even)
    assert set(reduced["intervals"]) == set(report["intervals"])
    assert "verdicts" not in reduced


@pytest.mark.parametrize(
    "listing,message",
    [
        ({"org": "wikimedia"}, "lists wikimedia's examples, not openstack's"),
        ({"window": "test"}, "lists the test window, not this read's"),
    ],
)
def test_a_sensitivity_for_another_read_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listing: dict, message: str
) -> None:
    ids = _ids(tmp_path, ["x0"], **listing)
    with pytest.raises(SystemExit, match=message):
        _main(
            monkeypatch,
            [
                *_inputs(tmp_path, "openstack"),
                "--without",
                f"ai_assisted={ids}",
                "--out",
                str(tmp_path / "o.json"),
            ],
        )


def test_a_sensitivity_naming_ids_the_file_lacks_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(tmp_path, ["x0"])
    with pytest.raises(SystemExit, match="lists no 'backport_only' ids"):
        _main(
            monkeypatch,
            [
                *_inputs(tmp_path, "openstack"),
                "--without",
                f"backport_only={ids}",
                "--out",
                str(tmp_path / "o.json"),
            ],
        )


def test_a_test_window_read_reports_its_sensitivities_through_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    flagged = {
        "ai_assisted": ["x0", "x2"],
        "backport_only": [],
        "layout_only": [],
        "found_before_checkpoint": [],
    }
    _main(monkeypatch, _replication_argv(tmp_path, "test", ids=flagged))
    report = json.loads((tmp_path / "pilot.json").read_text())
    reduced = report["without"]["ai_assisted"]
    assert (reduced["listed"], reduced["removed"]) == (2, 2)
    assert {"p_one_sided", "bootstrap_se"} <= set(reduced)
    simulations = {"apache": _simulation(tmp_path)}
    gate = decomposition.replication_gate({"apache": report}, simulations=simulations)
    assert gate["cells"]["apache"]["verdict"] == "supported"
    assert gate["cells"]["apache"]["without"] == report["without"]


@pytest.mark.parametrize(
    "spec,message", [("ai_assisted", "give NAME=FILE"), ("=x.json", "give NAME=FILE")]
)
def test_a_malformed_sensitivity_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: str, message: str
) -> None:
    with pytest.raises(SystemExit, match=message):
        _main(
            monkeypatch,
            [*_inputs(tmp_path, "openstack"), "--without", spec, "--out", str(tmp_path / "o.json")],
        )


def test_a_sensitivity_named_twice_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(tmp_path, ["x0"])
    twice = ["--without", f"ai_assisted={ids}", "--without", f"ai_assisted={ids}"]
    with pytest.raises(SystemExit, match="names 'ai_assisted' twice"):
        _main(
            monkeypatch,
            [*_inputs(tmp_path, "openstack"), *twice, "--out", str(tmp_path / "o.json")],
        )


def test_listed_ids_absent_from_the_runs_are_counted_not_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(tmp_path, ["x0", "other-corpus-1", "other-corpus-2"])
    out = tmp_path / "o.json"
    _main(
        monkeypatch,
        [*_inputs(tmp_path, "openstack"), "--without", f"ai_assisted={ids}", "--out", str(out)],
    )
    reduced = json.loads(out.read_text())["without"]["ai_assisted"]
    assert (reduced["listed"], reduced["removed"]) == (3, 1)


@pytest.mark.parametrize(
    ("name", "missed"), [("ai_assisted", "ai_unsearched"), ("backport_only", "backport_unread")]
)
def test_what_a_rule_never_reached_is_counted_beside_its_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, missed: str
) -> None:
    """A pull request GitHub no longer returns stays in the cell; its reading says how many."""
    out = tmp_path / "o.json"
    for extra, expected in (({missed: ["x1", "x3", "elsewhere"]}, 2), ({missed: []}, 0)):
        ids = _ids(tmp_path, ["x0"])
        listing = {**json.loads(ids.read_text()), "ids": {name: ["x0"]}, **extra}
        ids.write_text(json.dumps(listing))
        argv = [*_inputs(tmp_path, "openstack"), "--without", f"{name}={ids}", "--out", str(out)]
        _main(monkeypatch, argv)
        reduced = json.loads(out.read_text())["without"][name]
        assert (reduced["unsearched"], reduced["removed"]) == (expected, 1)


def test_a_backport_reading_claims_no_count_its_listing_never_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Gerrit hosts' rule reads every branch from the corpus, so its listing has none unread."""
    out = tmp_path / "o.json"
    ids = _ids(tmp_path, ["x0"])
    ids.write_text(json.dumps({**json.loads(ids.read_text()), "ids": {"backport_only": ["x0"]}}))
    argv = [*_inputs(tmp_path, "openstack"), "--without", f"backport_only={ids}"]
    _main(monkeypatch, [*argv, "--out", str(out)])
    assert "unsearched" not in json.loads(out.read_text())["without"]["backport_only"]


def test_a_sensitivity_that_empties_a_half_is_reported_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(tmp_path, [f"x{i}" for i in range(N)])
    out = tmp_path / "o.json"
    _main(
        monkeypatch,
        [*_inputs(tmp_path, "openstack"), "--without", f"ai_assisted={ids}", "--out", str(out)],
    )
    reduced = json.loads(out.read_text())["without"]["ai_assisted"]
    assert "unreadable" in reduced and reduced["listed"] == N


def test_a_listing_made_from_another_corpus_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(tmp_path, ["x0"], universe=[f"x{i}" for i in range(N)])
    with pytest.raises(SystemExit, match=f"made from another corpus: {N} of the runs' examples"):
        _main(
            monkeypatch,
            [
                *_inputs(tmp_path, "openstack"),
                "--without",
                f"ai_assisted={ids}",
                "--out",
                str(tmp_path / "o.json"),
            ],
        )


def test_a_test_read_without_its_registered_sensitivities_is_refused_before_any_draw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    missing = r"needs --without for \['backport_only', 'layout_only', 'found_before_checkpoint'\]"
    with pytest.raises(SystemExit, match=missing):
        _main(monkeypatch, _gerrit_test_argv(tmp_path, names=("ai_assisted",)))


def test_an_unregistered_sensitivity_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(tmp_path, ["x0"])
    with pytest.raises(SystemExit, match="'tool_generated' is not a registered sensitivity"):
        _main(
            monkeypatch,
            [
                *_inputs(tmp_path, "openstack"),
                "--without",
                f"tool_generated={ids}",
                "--out",
                str(tmp_path / "o.json"),
            ],
        )


def test_a_test_read_on_another_metric_than_the_registered_one_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    argv[argv.index("--metric") + 1] = "exact_match"
    with pytest.raises(SystemExit, match=r"\{'metric': 'exact_match'\} differ from the registered"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "o.json").exists()


def test_a_test_read_takes_its_k_from_the_coverage_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """The coverage rule's K, with the pilot's spread targets its simulation is checked against."""
    argv = _gerrit_test_argv(tmp_path)
    coverage = {
        "kind": K_COVERAGE,
        "org": "openstack",
        "metric": REGISTERED_METRIC,
        "runs": len(ADMISSIBLE),
        "spread_targets": spread_targets(PILOT),
        "cluster_unit": _chain_unit(argv[argv.index("--chains") + 1]),
    }
    (tmp_path / "sizing.json").write_text(json.dumps(coverage))
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "o.json").read_text())
    assert report["k_source"] == f"{tmp_path / 'sizing.json'}: runs"
    assert report["k_from"]["runs"] == report["runs"] == len(ADMISSIBLE)
    assert report["k_from"]["spread_targets"] == spread_targets(PILOT)
    # A coverage artifact of another organization is no K for this one.
    (tmp_path / "sizing.json").write_text(json.dumps(coverage | {"org": "wikimedia"}))
    (tmp_path / "o.json").unlink()
    with pytest.raises(SystemExit, match="'wikimedia''s K, not openstack's"):
        _main(monkeypatch, argv)


def _rewrite_run(tmp_path: Path, k: int, change) -> None:
    path = tmp_path / f"run-{k}.json"
    path.write_text(json.dumps(change(json.loads(path.read_text()))))


def _identity(tmp_path: Path, k: int) -> dict:
    """The fields a rescoring copies from its run: the fixture run's own, else a stand-in."""
    run = json.loads((tmp_path / f"run-{k}.json").read_text())
    return {key: run.get(key, f"stand-in {key}") for key in SCORED_IDENTITY}


def _rescore(tmp_path: Path, k: int, identity: dict) -> None:
    """Run k as a likelihood rescoring: no battery of its own, its generation run named."""
    _rewrite_run(
        tmp_path,
        k,
        lambda run: (
            {key: v for key, v in run.items() if key != "outcome_neutral"}
            | identity
            | {"scored_from": f"/cluster/results/rq1-run-{k}.json"}
        ),
    )


FAILED = {"apparatus_holds": False, "checks": [{"name": "non_degeneracy", "passed": False}]}


@pytest.mark.parametrize(
    "change",
    [
        lambda run: run | {"outcome_neutral": FAILED},
        lambda run: {k: v for k, v in run.items() if k != "outcome_neutral"},
        # A recorded true over a failed check is not a battery that held.
        lambda run: run | {"outcome_neutral": {**FAILED, "apparatus_holds": True}},
    ],
    ids=["failed", "missing", "contradicted"],
)
def test_a_test_read_refuses_a_run_whose_battery_did_not_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, change
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    _rewrite_run(tmp_path, 2, change)
    with pytest.raises(
        SystemExit, match="outcome-neutral battery missing or failed.*organization is withdrawn"
    ):
        _main(monkeypatch, argv)
    assert not (tmp_path / "o.json").exists()


@pytest.mark.parametrize(("battery", "read"), [(HELD, True), (FAILED, False)])
def test_a_rescored_run_carries_the_battery_of_the_run_it_scored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, battery: dict, read: bool
) -> None:
    """A likelihood run names its generation run by the cluster's path; the battery is read
    from the file of that name beside it."""
    argv = _gerrit_test_argv(tmp_path)
    identity = _identity(tmp_path, 3)
    (tmp_path / "rq1-run-3.json").write_text(json.dumps({**identity, "outcome_neutral": battery}))
    _rescore(tmp_path, 3, identity)
    if read:
        _main(monkeypatch, argv)
        report = json.loads((tmp_path / "o.json").read_text())
        assert all(b["holds"] for b in report["outcome_neutral_runs"])
    else:
        with pytest.raises(SystemExit, match="outcome-neutral battery"):
            _main(monkeypatch, argv)


def test_a_development_read_records_each_runs_battery_without_refusing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "pilot.json"
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(out)]
    _rewrite_run(tmp_path, 1, lambda run: run | {"outcome_neutral": FAILED})
    _main(monkeypatch, argv)
    rows = json.loads(out.read_text())["outcome_neutral_runs"]
    assert [row["holds"] for row in rows] == [False, True, True, True]


def test_a_rescoring_borrows_no_battery_from_another_run_under_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """A generation run rerun over the name a rescoring recorded is not the run it scored."""
    argv = _gerrit_test_argv(tmp_path)
    identity = _identity(tmp_path, 3)
    other = identity | {"model_id": "another-model"}
    (tmp_path / "rq1-run-3.json").write_text(json.dumps({**other, "outcome_neutral": HELD}))
    _rescore(tmp_path, 3, identity)
    with pytest.raises(SystemExit, match="outcome-neutral battery"):
        _main(monkeypatch, argv)


@pytest.mark.parametrize("tag", ["plant0.5", "plantquotes1.0"])
def test_a_planted_run_is_not_read_as_one_of_h1s_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tag: str
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(tmp_path / "pilot.json")]
    _rewrite_run(
        tmp_path,
        2,
        lambda run: (
            run
            | {
                "corpora": {
                    h: {
                        "source": c["source"].replace(
                            f"-p{ADMISSIBLE[1]}/", f"-p{ADMISSIBLE[1]}-{tag}/"
                        )
                    }
                    for h, c in run["corpora"].items()
                }
            }
        ),
    )
    with pytest.raises(SystemExit, match="planted run"):
        _main(monkeypatch, argv)


ARMS = {"foreign-aosp-for-qt-b": "qt-a", "foreign-aosp-for-qt-a": "qt-b"}


def _h2_inputs(
    tmp_path: Path,
    foreign: dict | None = ARMS,
    pool_sha: str = "p1",
    first_pool: str = "p1",
    window: str = "dev",
) -> list[str]:
    """Qt's runs with their matched foreign arms: the sibling wins every C++ example, the foreign
    arm every Python one, so H2 on C++ reads +1 and the whole hunk would read 0."""
    argv = _inputs(tmp_path, "qt", window)
    for k, path in enumerate(argv[: len(ADMISSIBLE)], start=1):
        run = json.loads(Path(path).read_text())
        results = {}
        for window, sibling, first in (("qt-a", "qt-b", 0), ("qt-b", "qt-a", N)):
            for trained in ("qt-a", "qt-b", decomposition.foreign_arm("aosp", sibling)):
                results[run_id(EvalRun(f"adapter:{trained}", window, k))] = [
                    {
                        "id": f"qt:c{i}:f{i}.{'cpp' if i % 2 == 0 else 'py'}:1:1",
                        "change_id": f"c{i}",
                        "exact_match": float(
                            (trained == sibling and i % 2 == 0)
                            or (trained.startswith("foreign") and i % 2 == 1)
                        ),
                    }
                    for i in range(first, first + N)
                ]
            results[run_id(EvalRun("base", window, None))] = [
                {
                    "id": f"qt:c{i}:f{i}.{'cpp' if i % 2 == 0 else 'py'}:1:1",
                    "change_id": f"c{i}",
                    "exact_match": 0.0,
                }
                for i in range(first, first + N)
            ]
        pool = {"source": "aosp", "pool_sha256": pool_sha if k > 1 else first_pool}
        record = {**run, "results": results, "foreign": foreign, "foreign_pool": pool}
        Path(path).write_text(json.dumps(record))
    return argv


def test_an_h2_development_read_is_sibling_against_matched_foreign_on_cpp(
    tmp_path, monkeypatch
) -> None:
    out = tmp_path / "out.json"
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    _main(monkeypatch, [*argv, "--resamples", "2000", "--out", str(out)])
    report = json.loads(out.read_text())
    assert (report["hypothesis"], report["foreign_source"]) == ("H2", "aosp")
    assert report["per_run"] == pytest.approx([1.0] * len(ADMISSIBLE))
    assert report["window"] == "development"


def test_the_exploratory_arm_is_read_beside_the_registered_one_at_its_own_pool(
    tmp_path, monkeypatch
) -> None:
    """Its runs draw from the exploratory pool; the read records itself exploratory."""
    monkeypatch.setattr(decomposition, "FOREIGN_SOURCE", "chromium")
    monkeypatch.setattr(decomposition, "EXPLORATORY_FOREIGN_SOURCE", "aosp")
    monkeypatch.setattr(decomposition, "EXPLORATORY_POOL_SHA256", "p1")
    out = tmp_path / "out.json"
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    _main(monkeypatch, [*argv, "--exploratory", "--resamples", "2000", "--out", str(out)])
    report = json.loads(out.read_text())
    assert (report["foreign_source"], report["exploratory"]) == ("aosp", True)
    # Not as the registered source, nor at another pool.
    with pytest.raises(SystemExit, match="registered foreign source is chromium, not aosp"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o1.json")])
    monkeypatch.setattr(decomposition, "EXPLORATORY_POOL_SHA256", "p9")
    with pytest.raises(SystemExit, match="drew from p1, not the registered pool p9"):
        _main(monkeypatch, [*argv, "--exploratory", "--out", str(tmp_path / "o2.json")])


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--sizing", "k.json"], "sizes and simulates nothing"),
        (["--sensitivity", "s.json"], "sizes and simulates nothing"),
    ],
)
def test_the_exploratory_arm_sizes_and_simulates_nothing(
    tmp_path, monkeypatch, extra: list[str], message: str
) -> None:
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    with pytest.raises(SystemExit, match=message):
        _main(monkeypatch, [*argv, "--exploratory", *extra, "--out", str(tmp_path / "o.json")])


def test_the_exploratory_flag_reads_h2_only(tmp_path, monkeypatch) -> None:
    with pytest.raises(SystemExit, match="comes with --hypothesis H2"):
        _main(
            monkeypatch, [*_inputs(tmp_path, "qt"), "--exploratory", "--out", str(tmp_path / "o")]
        )


def test_an_h2_read_under_chains_draws_the_cells_cpp_changes_by_chain(
    tmp_path, monkeypatch
) -> None:
    # In each half two chains join two C++ changes each, leaving ten C++ chains a half (the floor)
    # where there are twelve C++ changes.
    path = tmp_path / "chains.json"
    chains = {f"c{i}": f"chain-c{i - 2 if i % N in (2, 6) else i}" for i in range(2 * N)}
    train = {"clusters_by_change": 2 * N, "clusters_by_chain": 2 * N - 4}
    path.write_text(json.dumps({"org": "qt", "change_chain": chains, "windows": {"train": train}}))
    out = tmp_path / "out.json"
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    _main(monkeypatch, [*argv, "--chains", str(path), "--resamples", "2000", "--out", str(out)])
    report = json.loads(out.read_text())
    assert report["per_run"] == pytest.approx([1.0] * len(ADMISSIBLE))
    assert (report["cell_examples"], report["changes"]) == (N, N - 4)
    unit = {**_chain_unit(str(path)), "changes": 2 * N, "chains": 2 * N - 4}
    assert report["cluster_unit"] == unit


@pytest.mark.parametrize(
    ("foreign", "flags", "message"),
    [
        (None, [], "carries foreign arms None"),
        ({"foreign-aosp-for-qt-b": "qt-a"}, [], "carries foreign arms"),
        (ARMS, ["--replication"], "H2 is a Gerrit cell"),
    ],
)
def test_an_h2_read_refuses_runs_without_both_arms_or_h1_only_inputs(
    tmp_path, monkeypatch, foreign, flags, message
) -> None:
    argv = [*_h2_inputs(tmp_path, foreign), "--hypothesis", "H2", "--foreign-source", "aosp"]
    with pytest.raises(SystemExit, match=message):
        _main(monkeypatch, [*argv, *flags, "--out", str(tmp_path / "out.json")])


def test_h2_is_qts_cell_and_needs_its_source(tmp_path, monkeypatch) -> None:
    with pytest.raises(SystemExit, match="H2's cell is qt's"):
        argv = [*_inputs(tmp_path, "openstack"), "--hypothesis", "H2", "--foreign-source", "aosp"]
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "out.json")])
    with pytest.raises(SystemExit, match="H2 needs it"):
        _main(monkeypatch, [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--out", "x.json"])


def test_an_h2_read_takes_no_k_sized_for_h1(tmp_path, monkeypatch) -> None:
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    with pytest.raises(SystemExit, match=r"sizes the cell \('H1', None\), not \('H2', 'aosp'\)"):
        _main(monkeypatch, [*argv, *_sizing(tmp_path, "qt"), "--out", str(tmp_path / "o.json")])
    h2_sizing = _sizing(tmp_path, "qt", hypothesis="H2", foreign_source="aosp")
    _main(
        monkeypatch, [*argv, *h2_sizing, "--resamples", "2000", "--out", str(tmp_path / "o.json")]
    )


def test_an_h2_cells_runs_must_share_one_pool(tmp_path, monkeypatch) -> None:
    argv = [
        *_h2_inputs(tmp_path, first_pool="p0"),
        "--hypothesis",
        "H2",
        "--foreign-source",
        "aosp",
    ]
    with pytest.raises(SystemExit, match="one recorded pool"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "o.json")])


def _lexed(argv: list[str], unsure: dict[int, set[str]]) -> list[str]:
    """The runs with each row's lexer record; `unsure` names, per run, ids one arm misread."""
    for k, path in enumerate(argv[: len(ADMISSIBLE)], start=1):
        run = json.loads(Path(path).read_text())
        seen: set[str] = set()
        for rows in run["results"].values():
            for row in rows:
                flagged = row["id"] in unsure.get(k, set()) and row["id"] not in seen
                seen.add(row["id"])
                row.update({"lex_error_chars": int(flagged), "line_disagreement": 0.0})
        Path(path).write_text(json.dumps(run))
    return argv


def test_a_lexer_sure_read_drops_an_example_any_arm_may_have_misread_from_every_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _lexed(_inputs(tmp_path, "openstack"), {1: {"x0", f"x{N}"}, 3: {"x2"}})
    whole, sure = tmp_path / "whole.json", tmp_path / "sure.json"
    _main(monkeypatch, [*argv, "--out", str(whole)])
    _main(monkeypatch, [*argv, "--lexer-sure", "--out", str(sure)])
    whole_report, sure_report = json.loads(whole.read_text()), json.loads(sure.read_text())
    assert whole_report["lexer_sure"] is None
    assert sure_report["lexer_sure"] == {"examples_dropped": 3}
    assert sure_report["examples"] == whole_report["examples"] - 3


def test_a_lexer_sure_read_refuses_a_row_without_its_lexer_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="lexer record"):
        _main(monkeypatch, [*_inputs(tmp_path, "openstack"), "--lexer-sure", "--out", "o.json"])


def test_a_lexer_sure_read_is_a_development_check_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _lexed(_inputs(tmp_path, "openstack", window="test"), {})
    with pytest.raises(SystemExit, match="development"):
        _main(monkeypatch, [*argv, "--lexer-sure", "--out", str(tmp_path / "o.json")])
    dev = _lexed(_inputs(tmp_path, "openstack"), {})
    sensitivity = ["--sensitivity", str(_sensitivity(tmp_path, [0.975, 0.95], 0.4, "openstack"))]
    for extra in (
        _sizing(tmp_path, "openstack"),
        ["--without", "ai_assisted=x.json"],
        sensitivity,
        _planted(tmp_path, "openstack"),
    ):
        with pytest.raises(SystemExit, match="lexer-sure"):
            _main(monkeypatch, [*dev, *extra, "--lexer-sure", "--out", str(tmp_path / "o.json")])


def test_a_lexer_sure_read_counts_only_the_examples_that_leave_the_cell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _lexed(_inputs(tmp_path, "openstack"), {1: {"x0", "x1"}})
    second = Path(argv[1])
    run = json.loads(second.read_text())
    run["results"] = {
        arm: [r for r in rows if r["id"] != "x0"] for arm, rows in run["results"].items()
    }
    second.write_text(json.dumps(run))
    out = tmp_path / "sure.json"
    _main(monkeypatch, [*argv, "--lexer-sure", "--out", str(out)])
    assert json.loads(out.read_text())["lexer_sure"] == {"examples_dropped": 1}


def test_chain_clustering_relabels_every_row_with_its_chain() -> None:
    runs = [({"a": [{"change_id": "I1"}, {"change_id": "I2"}], "b": [{"change_id": "I3"}]}, 1)]
    chains = {
        "org": "openstack",
        "change_chain": {"I1": "chain-7", "I2": "chain-7", "I3": "chain-9"},
    }
    recorded = partition_pilot.cluster_by_chain(runs, chains, "openstack")
    assert [row["change_id"] for rows in runs[0][0].values() for row in rows] == [
        "chain-7",
        "chain-7",
        "chain-9",
    ]
    assert recorded == {"changes": 3, "chains": 2}


@pytest.mark.parametrize(
    ("chains", "match"),
    [
        ({"org": "openstack", "change_chain": {}}, "I1 has no chain"),
        (
            {"org": "wikimedia", "change_chain": {"I1": "chain-1"}},
            "'wikimedia''s, not 'openstack''s",
        ),
    ],
)
def test_chain_clustering_refuses_an_unmapped_change_or_another_organization(
    chains: dict, match: str
) -> None:
    with pytest.raises(SystemExit, match=match):
        partition_pilot.cluster_by_chain([({"a": [{"change_id": "I1"}]}, 1)], chains, "openstack")


def test_a_gerrit_test_read_without_chains_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    at = argv.index("--chains")
    with pytest.raises(SystemExit, match="resamples relation chains: give --chains"):
        _main(monkeypatch, argv[:at] + argv[at + 2 :])


def test_a_test_read_records_the_chains_its_k_and_bounds_were_drawn_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "o.json").read_text())
    unit = _chain_unit(argv[argv.index("--chains") + 1])
    assert {key: report["cluster_unit"][key] for key in unit} == unit
    assert report["k_from"]["cluster_unit"] == report["sensitivity"]["cluster_unit"] == unit


def test_a_k_and_bounds_made_before_digests_were_recorded_carry_the_pinned_one_into_the_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """The committed K and simulations record no digest; the report must carry the one they
    resolve to, since the gates read the report without the artifacts."""
    argv = _gerrit_test_argv(tmp_path)
    chains = argv[argv.index("--chains") + 1]
    digest = chains_sha256(json.loads(Path(chains).read_text()))
    monkeypatch.setitem(cells.CHAINS_SHA256_BEFORE_RECORDED, chains, digest)
    for path in (tmp_path / "sizing.json", Path(argv[argv.index("--sensitivity") + 1])):
        artifact = json.loads(path.read_text())
        del artifact["cluster_unit"]["sha256"]
        artifact["provenance"] = {"generated_at": cells.CHAINS_PINNED_UNTIL.isoformat()}
        path.write_text(json.dumps(artifact))
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "o.json").read_text())
    assert report["k_from"]["cluster_unit"]["sha256"] == digest
    assert report["sensitivity"]["cluster_unit"]["sha256"] == digest


@pytest.mark.parametrize("made", ["sizing.json", "sensitivity"])
def test_a_k_or_bounds_drawn_from_a_since_regenerated_chains_file_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, made: str
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    path = Path(argv[argv.index("--sensitivity") + 1]) if made == "sensitivity" else tmp_path / made
    artifact = json.loads(path.read_text())
    artifact["cluster_unit"]["sha256"] = "0" * 64
    path.write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="was made from other chains than"):
        _main(monkeypatch, argv)


def test_a_k_made_by_change_is_not_read_by_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _gerrit_test_argv(tmp_path)
    sizing = tmp_path / "sizing.json"
    artifact = json.loads(sizing.read_text())
    artifact["cluster_unit"] = {"unit": "change"}
    sizing.write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="was made by change, this read is by chain"):
        _main(monkeypatch, argv)


def test_an_h2_read_against_an_unregistered_source_is_refused(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(decomposition, "FOREIGN_SOURCE", "chromium")
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    with pytest.raises(SystemExit, match="registered foreign source is chromium, not aosp"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "out.json")])


def test_an_h2_read_without_a_registered_source_is_refused(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(decomposition, "FOREIGN_SOURCE", None)
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    with pytest.raises(SystemExit, match="no foreign source is registered"):
        _main(monkeypatch, [*argv, "--out", str(tmp_path / "out.json")])


def test_an_h2_read_on_arms_from_an_unregistered_pool_is_refused(tmp_path, monkeypatch) -> None:
    """One pool across every run, but not the one the stop rule covered."""
    argv = [*_h2_inputs(tmp_path, pool_sha="p2", first_pool="p2"), "--hypothesis", "H2"]
    with pytest.raises(SystemExit, match="drew from p2, not the registered pool p1"):
        _main(monkeypatch, [*argv, "--foreign-source", "aosp", "--out", str(tmp_path / "o.json")])


def _h2_test_argv(tmp_path: Path) -> list[str]:
    """H2's test-window read as registered: Qt's runs with matched AOSP arms on the test window,
    Qt's check 5, a K coverage artifact and a simulation both made for H2's cell, the registered
    sensitivities listed over the runs' examples, and relation chains."""
    cell = {"hypothesis": "H2", "foreign_source": "aosp"}
    sensitivity = _sensitivity(tmp_path, [0.975, 0.95], 0.4, "qt")
    sensitivity.write_text(json.dumps(json.loads(sensitivity.read_text()) | cell))
    chains = _chains(tmp_path, "qt")
    sizing = _sizing(tmp_path, "qt", **cell)
    for made in (sensitivity, Path(sizing[1])):
        _by_chain(made, chains[1])
    runs = _h2_inputs(tmp_path, window="test")
    ids = sorted(
        {
            row["id"]
            for path in runs[: len(ADMISSIBLE)]
            for rows in json.loads(Path(path).read_text())["results"].values()
            for row in rows
        }
    )
    listing = tmp_path / "sensitivity-ids-qt-test.json"
    names = {name: [] for name in REGISTERED_SENSITIVITIES}
    listing.write_text(json.dumps({"org": "qt", "window": "test", "ids": names, "universe": ids}))
    argv = [
        *runs,
        *_planted(tmp_path, "qt"),
        *sizing,
        *[arg for name in names for arg in ("--without", f"{name}={listing}")],
        "--sensitivity",
        str(sensitivity),
        *chains,
        *_test_chains(tmp_path, "qt"),
        "--hypothesis",
        "H2",
        "--foreign-source",
        "aosp",
    ]
    return [*_registered_metric(argv), "--out", str(tmp_path / "o.json")]


def test_h2_reads_its_test_window_at_the_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 6 of #253: H2's test read over partitions, checked by `require_test_read` against
    H2's registered read before the script writes it."""
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack", "qt"))
    _main(monkeypatch, _h2_test_argv(tmp_path))
    report = json.loads((tmp_path / "o.json").read_text())
    registered = decomposition.registered_read("qt", hypothesis="H2")
    assert report["window"] == "test" and report["levels"] == registered["levels"]
    assert registered["levels"] == [0.975, 0.95] and registered["cell"] == ["H2", "aosp"]
    assert (report["hypothesis"], report["foreign_source"]) == ("H2", "aosp")
    assert report["k_from"]["cell"] == ["H2", "aosp"]
    # Its K source's registered K, which a test read of H2 or a co-primary score requires.
    assert report["k_from"]["registered_runs"] == decomposition.H2_RUNS == len(ADMISSIBLE)
    # H2's two cells, s and s', each sized at 0.95^(1/2) (Stage 1 report, "Sample size").
    assert report["sensitivity"]["cell"] == ["H2", "aosp"] and report["sensitivity"]["cells"] == 2
    assert report["per_run"] == pytest.approx([1.0] * len(ADMISSIBLE))
    assert set(report["without"]) == set(REGISTERED_SENSITIVITIES)
    # Read on H2's contrast: dropping nothing leaves the cell's own estimate.
    for name in REGISTERED_SENSITIVITIES:
        assert report["without"][name]["estimate"] == pytest.approx(report["estimate"])
    assert report["p_bounded"] == 1.0 and report["verdicts"] == {
        "0.975": "supported",
        "0.95": "supported",
    }
    # The H2 read is not an H1 one: checked as H1's, its cell is refused.
    with pytest.raises(ValueError, match=r"the read is of the cell \('H2', 'aosp'\)"):
        require_test_read(report, org="qt", expected=decomposition.registered_read("qt"))


def test_an_h2_test_read_refuses_bounds_or_a_k_made_for_h1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack", "qt"))
    argv = _h2_test_argv(tmp_path)
    sensitivity = tmp_path / "sensitivity.json"
    record = json.loads(sensitivity.read_text())
    sensitivity.write_text(json.dumps({k: v for k, v in record.items() if k != "hypothesis"}))
    with pytest.raises(SystemExit, match=r"not \('H2', 'aosp'\)"):
        _main(monkeypatch, argv)


def test_h2_reads_its_s_prime_test_window_at_the_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """H2 binds s' beside s (Stage 1 report, "Research Question and Hypotheses": "each on s and on
    s'"): its s' cell is a registered test read, H2's read on the co-primary score."""
    from sphragis.experiment.decomposition import COPRIMARY_METRIC

    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack", "qt"))
    _main(monkeypatch, _on_coprimary(_h2_test_argv(tmp_path)))
    report = json.loads((tmp_path / "o.json").read_text())
    registered = decomposition.coprimary_read(decomposition.registered_read("qt", hypothesis="H2"))
    assert report["metric"] == registered["metric"] == COPRIMARY_METRIC
    assert report["levels"] == registered["levels"] == [0.975, 0.95]
    assert (report["hypothesis"], report["foreign_source"]) == ("H2", "aosp")
    assert report["k_from"]["metric"] == report["sensitivity"]["metric"] == COPRIMARY_METRIC
    assert report["sensitivity"]["cells"] == registered["cells"] == 2
    require_test_read(report, org="qt", expected=registered)
    # Its joint reading is the s read's, which the s' read does not repeat.
    assert report["joint"] is None and "on_s_prime" not in report
    # Read against the s registration, the s' read is refused.
    with pytest.raises(ValueError, match="the read is on logprob_per_token:other"):
        require_test_read(
            report, org="qt", expected=decomposition.registered_read("qt", hypothesis="H2")
        )


def _set_base(argv: list[str], metric: str, value: float) -> None:
    """Score the base model `value` on `metric` in every written run."""
    for path in argv:
        if path.endswith(".json") and "run-" in path:
            run = json.loads(Path(path).read_text())
            for arm, rows in run["results"].items():
                if arm.startswith("base|"):
                    for row in rows:
                        row[metric] = value
            Path(path).write_text(json.dumps(run))


def test_an_h1_read_on_the_registered_score_reads_check_2_crossed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _inputs(tmp_path, "openstack")
    _with_likelihood(argv)
    out = tmp_path / "out.json"
    _main(monkeypatch, [*argv, "--metric", REGISTERED_METRIC, "--out", str(out)])
    check = json.loads(out.read_text())["positive_control"]
    assert check["name"] == "positive_control_crossed:openstack" and check["passed"] is True
    assert check["evidence"]["runs"] == len(ADMISSIBLE)
    assert check["evidence"]["metric"] == REGISTERED_METRIC
    # On the development window a failed check 2 is reported, and the cell still read.
    _set_base(argv, REGISTERED_METRIC, 0.0)
    _main(monkeypatch, [*argv, "--metric", REGISTERED_METRIC, "--out", str(out)])
    report = json.loads(out.read_text())
    assert report["positive_control"]["passed"] is False and report["verdicts"]
    # Another score's read runs check 2 too, on the registered score.
    _main(monkeypatch, [*argv, "--out", str(out)])
    check = json.loads(out.read_text())["positive_control"]
    assert check["evidence"]["metric"] == REGISTERED_METRIC
    # Runs without the registered score read none on the development window.
    for path in argv:
        if path.endswith(".json") and "run-" in path:
            run = json.loads(Path(path).read_text())
            for rows in run["results"].values():
                for row in rows:
                    del row[REGISTERED_METRIC]
            Path(path).write_text(json.dumps(run))
    _main(monkeypatch, [*argv, "--out", str(out)])
    assert json.loads(out.read_text())["positive_control"] is None


def _at_rank(tmp_path: Path, rank: int) -> None:
    """Every H1 run of the read as the grid at `rank`."""
    for k in range(1, len(ADMISSIBLE) + 1):
        run = tmp_path / f"run-{k}.json"
        run.write_text(json.dumps(json.loads(run.read_text()) | {"lora_rank": rank}))


@pytest.mark.parametrize("rank", [32, 256])
def test_a_test_read_whose_crossed_check_2_fails_writes_the_withdrawal_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, rank: int
) -> None:
    argv = _replication_argv(tmp_path, "test")
    _at_rank(tmp_path, rank)
    _set_base(argv, REGISTERED_METRIC, 0.0)
    with pytest.raises(SystemExit, match="positive_control_crossed:apache failed"):
        _main(monkeypatch, argv)
    battery = json.loads((tmp_path / "pilot.json").read_text())
    assert battery["apparatus_holds"] is False and battery["org"] == "apache"
    assert "provenance" in battery
    # It is the battery the gate withdraws an organization by.
    from sphragis.experiment.neutral import withdrawing_failures

    assert withdrawing_failures(battery, org="apache") == ["positive_control_crossed:apache"]
    assert battery["lora_rank"] == rank


def _planted_file(argv: list[str]) -> Path:
    return Path(argv[argv.index("--planted") + 1])


def _edit_planted(argv: list[str], **changes: object) -> None:
    run = json.loads(_planted_file(argv).read_text())
    _planted_file(argv).write_text(json.dumps({**run, **changes}))


_MIXED = {"verdict": "mixed", "binding": True}


def test_a_test_read_whose_check_5_fails_writes_the_withdrawal_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    from sphragis.experiment.neutral import withdrawing_failures

    argv = _replication_argv(tmp_path, "test")
    _edit_planted(argv, verdict=_MIXED)
    with pytest.raises(SystemExit, match="planted_convention failed"):
        _main(monkeypatch, argv)
    battery = json.loads((tmp_path / "pilot.json").read_text())
    assert battery["org"] == "apache"
    assert withdrawing_failures(battery, org="apache") == ["planted_convention"]
    assert battery["lora_rank"] == 32


@pytest.mark.parametrize(
    "changes",
    [
        {"train_size": TRAIN_SIZE + 1},
        {"results": {}},
        {"repetition_penalty": [1.3]},
        {"max_new_tokens": 64},
        {"model_id": "another"},
        {"lora_rank": 256},
        {"lora_rank": None},
    ],
)
def test_a_wrong_planted_file_withdraws_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, changes: dict
) -> None:
    argv = _replication_argv(tmp_path, "test")
    _edit_planted(argv, verdict=_MIXED, **changes)
    with pytest.raises(SystemExit, match="is not apache's check 5 run"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "pilot.json").exists()


@pytest.mark.parametrize("rank", [32, 256])
def test_a_withdrawal_records_the_rank_it_was_read_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, rank: int
) -> None:
    """The rerun's planted run is at either rank; its failure is the rerun's, never rank 32's."""
    argv = _replication_argv(tmp_path, "test")
    _at_rank(tmp_path, 256)
    _edit_planted(argv, verdict=_MIXED, lora_rank=rank)
    with pytest.raises(SystemExit, match="planted_convention failed"):
        _main(monkeypatch, argv)
    battery = json.loads((tmp_path / "pilot.json").read_text())
    assert battery["lora_rank"] == 256
    assert battery["checks"][0]["evidence"]["made_with"]["lora_rank"] == rank


def test_a_development_read_whose_check_5_fails_stops_and_withdraws_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = [*_replication_argv(tmp_path, "dev"), *_planted(tmp_path, "apache")]
    _edit_planted(argv, verdict=_MIXED)
    with pytest.raises(SystemExit, match="check 5 failed"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "pilot.json").exists()


def test_an_h2_read_on_the_registered_score_carries_its_joint_reading_and_no_s_prime_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = [*_h2_inputs(tmp_path), "--hypothesis", "H2", "--foreign-source", "aosp"]
    _with_likelihood(argv)
    out = tmp_path / "out.json"
    _main(monkeypatch, [*argv, "--metric", REGISTERED_METRIC, "--out", str(out)])
    report = json.loads(out.read_text())
    joint = report["joint"]
    assert joint["runs"] == report["runs"] == len(ADMISSIBLE)
    assert joint["population"] == "cpp" and joint["metric"] == REGISTERED_METRIC
    # On C++ the own adapter never matches and the sibling always does, the foreign arm never.
    assert joint["h1_on_cpp"]["estimate"] == pytest.approx(-1.0)
    assert report["estimate"] == pytest.approx(1.0)
    assert joint["summed"]["estimate"] == pytest.approx(0.0)
    # H2 on s' at its s levels is no longer registered (papers 2f77b02): its s' cell is its own
    # test read, so the s read carries no uncalibrated s' reading.
    assert "on_s_prime" not in report
    # Check 2 runs on H2's read too, each half's own adapter against the base model.
    assert report["positive_control"]["name"] == "positive_control_crossed:qt"


def _rank(argv: list[str], ranks: dict[int, int]) -> None:
    """Record run k's rank as `ranks[k]` (absent where not given)."""
    for path in argv:
        if path.endswith(".json") and "run-" in path:
            k = int(Path(path).stem.split("-")[1])
            run = json.loads(Path(path).read_text())
            run.pop("lora_rank", None)
            if k in ranks:
                run["lora_rank"] = ranks[k]
            Path(path).write_text(json.dumps(run))


def test_runs_at_two_ranks_are_two_studies_never_one_cell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = _inputs(tmp_path, "openstack")
    out = tmp_path / "out.json"
    _main(monkeypatch, [*argv, "--out", str(out)])
    assert json.loads(out.read_text())["lora_rank"] == 32
    _rank(argv, dict.fromkeys(range(1, len(ADMISSIBLE) + 1), 256))
    _main(monkeypatch, [*argv, "--out", str(out)])
    assert json.loads(out.read_text())["lora_rank"] == 256
    _rank(argv, {1: 32, 2: 256, 3: 256, 4: 256})
    with pytest.raises(SystemExit, match="ranks"):
        _main(monkeypatch, [*argv, "--out", str(out)])


def test_a_test_read_is_of_the_registered_rank_or_the_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _replication_argv(tmp_path, "test")
    _rank(argv, dict.fromkeys(range(1, len(ADMISSIBLE) + 1), 64))
    with pytest.raises(SystemExit, match="runs at rank 64, registered 32 and 256"):
        _main(monkeypatch, argv)
    _rank(argv, dict.fromkeys(range(1, len(ADMISSIBLE) + 1), 256))
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "pilot.json").read_text())
    assert report["lora_rank"] == 256
    # The rerun is read by its own gate, never the registered one.
    simulations = {"apache": _simulation(tmp_path)}
    with pytest.raises(ValueError, match="at rank 256, read at 32"):
        decomposition.replication_gate({"apache": report}, simulations=simulations)
    gate = decomposition.replication_gate(
        {"apache": report}, simulations=simulations, lora_rank=256
    )
    assert gate["lora_rank"] == 256 and gate["supplementary"]


LONG: dict = {"id": "x1", "prompt_tokens": 17_710, "target_tokens": 17_652}


def _list_long(tmp_path: Path, org: str, *entries: dict, window: str = "dev") -> None:
    """The committed listing of a window's too-long examples, beside the runs."""
    listing = {
        "org": org,
        "window": window,
        "max_tokens": length.SCORING_MAX_LENGTH,
        "examples": list(entries),
        "universe": [f"x{i}" for i in range(2 * N)],
    }
    (tmp_path / f"long-examples-{org}-{window}.json").write_text(json.dumps(listing))


def _unrecorded(path: Path) -> None:
    """A run as made before the rule, which records nothing it left out."""
    run = json.loads(path.read_text())
    del run[length.KEY]
    path.write_text(json.dumps(run))


def _leaves_out(tmp_path: Path, k: int, org: str, *entries: dict) -> None:
    """Run k as one made under the rule: the examples gone from every arm, and recorded."""
    ids = {e["id"] for e in entries}
    _rewrite_run(
        tmp_path,
        k,
        lambda run: (
            run
            | {
                "results": {
                    arm: [r for r in rows if r["id"] not in ids]
                    for arm, rows in run["results"].items()
                },
                length.KEY: length.record({org: list(entries)}),
            }
        ),
    )


def test_stored_runs_are_read_without_an_example_the_listing_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Runs decoded before the rule still hold it, and their exact match is read without it."""
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(tmp_path / "pilot.json")]
    _main(monkeypatch, argv)
    before = json.loads((tmp_path / "pilot.json").read_text())
    # Unknown is written as unknown: a missing field could be taken for a known zero.
    assert before[length.KEY] == {"max_tokens": length.SCORING_MAX_LENGTH, "count": "unknown"}
    assert "left out for length: unknown" in capsys.readouterr().out
    _list_long(tmp_path, "openstack", LONG)
    _main(monkeypatch, argv)
    after = json.loads((tmp_path / "pilot.json").read_text())
    assert after[length.KEY] == {
        "max_tokens": length.SCORING_MAX_LENGTH,
        "count": 1,
        "examples": [LONG],
        "read_from": "long-examples-openstack-dev.json",
    }
    assert (after["examples"], before["examples"]) == (2 * N - 1, 2 * N)
    assert after["estimate"] > before["estimate"]
    # Its own count, never among the examples missing from some run.
    assert after["dropped"] == 0
    assert "left out for length: 1" in capsys.readouterr().out


def test_a_listing_of_none_leaves_the_report_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(tmp_path / "pilot.json")]
    _main(monkeypatch, argv)
    before = json.loads((tmp_path / "pilot.json").read_text())
    capsys.readouterr()
    _list_long(tmp_path, "openstack")
    _main(monkeypatch, argv)
    after = json.loads((tmp_path / "pilot.json").read_text())
    unknown = before.pop(length.KEY)
    assert unknown["count"] == "unknown" and length.KEY not in after
    assert before | {"provenance": None} == after | {"provenance": None}
    assert "left out for length: 0" in capsys.readouterr().out


def test_runs_made_under_the_rule_report_their_own_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(tmp_path / "pilot.json")]
    for k in range(1, 5):
        _leaves_out(tmp_path, k, "openstack", LONG)
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "pilot.json").read_text())
    assert (report[length.KEY]["count"], report["dropped"]) == (1, 0)
    assert report[length.KEY]["read_from"] == length.RECORDED
    # A run made under the rule that left nothing out says so.
    for k in range(1, 5):
        _leaves_out(tmp_path, k, "openstack")
    _main(monkeypatch, argv)
    assert json.loads((tmp_path / "pilot.json").read_text())[length.KEY]["count"] == 0


@pytest.mark.parametrize("window", ["dev", "test"])
def test_runs_that_leave_out_different_examples_are_not_read_as_dropping_them(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    members: None,
    window: str,
) -> None:
    """One example in 48 is above the 1% that may be missing, so the ceiling is lifted here: the
    refusal is the rule's own, by name."""
    monkeypatch.setattr(partitions, "MAX_DROPPED_SHARE", 1.0)
    argv = _replication_argv(tmp_path, window)
    for k in range(1, 5):
        _leaves_out(tmp_path, k, "apache", *([LONG] if k != 3 else []))
    with pytest.raises(SystemExit, match=r"x1 \(17710 \+ 17652 = 35362 tokens\).*run-3\.json"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "pilot.json").exists()


def test_a_run_that_does_not_say_is_refused_beside_runs_that_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(tmp_path / "pilot.json")]
    for k in (1, 2, 3):
        _leaves_out(tmp_path, k, "openstack")
    with pytest.raises(SystemExit, match=r"run-4\.json.*unknown"):
        _main(monkeypatch, argv)


def test_a_test_read_states_the_count_before_a_score_is_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    members: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = _replication_argv(tmp_path, "test")
    for k in range(1, 5):
        _leaves_out(tmp_path, k, "apache", LONG)
    seen = {}

    def first_score(*args: object, **kwargs: object) -> None:
        seen["out"] = capsys.readouterr().out
        raise ValueError("stop at the first score")

    with monkeypatch.context() as patched:
        patched.setattr(partition_pilot, "positive_control_crossed", first_score)
        with pytest.raises(SystemExit, match="stop at the first score"):
            _main(patched, argv)
    assert "apache test window, left out for length: 1" in seen["out"]
    _main(monkeypatch, argv)
    report = json.loads((tmp_path / "pilot.json").read_text())
    assert report[length.KEY]["count"] == 1
    assert report["examples"] == 2 * N - 1
    # The gate carries the member's count.
    gated = decomposition.replication_gate(
        {"apache": report}, simulations={"apache": _simulation(tmp_path)}
    )
    assert gated["cells"]["apache"][length.KEY] == report[length.KEY]


def test_a_cell_that_mixes_recorded_and_listed_runs_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two runs state their own zero and two are read from the listing: the zero is stated, since
    no report from before the rule held such runs, and both places are named."""
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(tmp_path / "pilot.json")]
    for k in (1, 2):
        _leaves_out(tmp_path, k, "openstack")
    _list_long(tmp_path, "openstack")
    _main(monkeypatch, argv)
    assert json.loads((tmp_path / "pilot.json").read_text())[length.KEY] == {
        "max_tokens": length.SCORING_MAX_LENGTH,
        "count": 0,
        "examples": [],
        "read_from": f"long-examples-openstack-dev.json, {length.RECORDED}",
    }


@pytest.mark.parametrize("window", ["dev", "test"])
@pytest.mark.parametrize("coverage", [False, True], ids=["pilot", "k-coverage"])
def test_a_k_from_a_pilot_that_does_not_know_its_count_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None, window: str, coverage: bool
) -> None:
    argv = _replication_argv(tmp_path, window)
    sizing = _sizing(tmp_path, "apache") if "--sizing" not in argv else []
    argv += sizing
    path = Path(argv[argv.index("--sizing") + 1])
    source = json.loads(path.read_text())
    if coverage:
        source |= {"kind": "k_coverage", "runs": len(ADMISSIBLE)}
    path.write_text(json.dumps(source | length.stated(None)))
    with pytest.raises(SystemExit, match=r"\.json: .*left out for length is unknown"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "pilot.json").exists()


@pytest.mark.parametrize("which", ["run-2.json", "long-examples-openstack-dev.json"])
def test_a_malformed_record_or_listing_stops_the_read_by_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), "--out", str(tmp_path / "pilot.json")]
    _list_long(tmp_path, "openstack")
    path = tmp_path / which
    held = json.loads(path.read_text())
    if which.startswith("run"):
        held[length.KEY] = None
    else:
        del held["universe"]
    path.write_text(json.dumps(held))
    with pytest.raises(SystemExit, match=re.escape(which)):
        _main(monkeypatch, argv)


def test_a_test_read_with_no_count_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    argv = _replication_argv(tmp_path, "test")
    for k in range(1, 5):
        _rewrite_run(tmp_path, k, lambda run: {f: v for f, v in run.items() if f != length.KEY})
    with pytest.raises(SystemExit, match="not read: .*left out for length: unknown"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "pilot.json").exists()


def test_a_planted_run_whose_verdict_counts_a_too_long_example_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its verdict is stored, so the reader cannot take the example out of it."""
    argv = [*_inputs(tmp_path, "openstack"), *_planted(tmp_path, "openstack")]
    argv += ["--out", str(tmp_path / "pilot.json")]
    _unrecorded(_planted_file(argv))
    _main(monkeypatch, argv)
    _list_long(tmp_path, "openstack", LONG)
    with pytest.raises(SystemExit, match=r"planted\.json.*verdict.*x1"):
        _main(monkeypatch, argv)


@pytest.mark.parametrize("known", [False, True], ids=["unknown", "recorded"])
def test_a_development_read_prints_what_its_planted_run_left_out(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    known: bool,
) -> None:
    argv = [*_inputs(tmp_path, "openstack"), *_planted(tmp_path, "openstack")]
    argv += ["--out", str(tmp_path / "pilot.json")]
    if not known:
        _unrecorded(_planted_file(argv))
    _main(monkeypatch, argv)
    count = 0 if known else "unknown"
    assert f"planted.json, left out for length: {count}" in capsys.readouterr().out
    # The report says what the job printed.
    report = json.loads((tmp_path / "pilot.json").read_text())
    assert report["planted_convention"][length.KEY]["count"] == count


def test_a_test_read_whose_planted_run_does_not_say_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """Check 5 would pass on a verdict that may count an example too long for the model."""
    argv = _replication_argv(tmp_path, "test")
    _unrecorded(_planted_file(argv))
    with pytest.raises(SystemExit, match=r"not read: .*planted\.json.*for length: unknown"):
        _main(monkeypatch, argv)
    assert not (tmp_path / "pilot.json").exists()


def test_a_test_read_states_a_listed_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, members: None
) -> None:
    """A development report omits a zero read from a listing; a test read never does."""
    argv = _replication_argv(tmp_path, "test")
    for k in range(1, 5):
        _unrecorded(tmp_path / f"run-{k}.json")
    _list_long(tmp_path, "apache", window="test")
    _main(monkeypatch, argv)
    stated = json.loads((tmp_path / "pilot.json").read_text())[length.KEY]
    assert (stated["count"], stated["read_from"]) == (0, "long-examples-apache-test.json")
