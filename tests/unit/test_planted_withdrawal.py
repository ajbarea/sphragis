"""The record that withdraws an organization failing check 5 on every plant (issue #333)."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from sphragis.experiment import cells, length
from sphragis.experiment.neutral import withdrawing_failures
from sphragis.experiment.runs import REGISTERED_MADE_WITH

ROOT = Path(__file__).resolve().parents[2]


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


planted_check = _script("planted_check")
planted_withdrawal = _script("planted_withdrawal")

ORG = "dotnet"
#: .NET's first ten admissible partitions, and the next one.
FIRST = [1, 2, 3, 4, 6, 7, 8, 9, 10, 11]
PASSES = {"estimate": 0.1, "low": 0.05, "high": 0.15}
#: Clears zero, but its upper tail is long enough to project below the floor.
THIN = {"estimate": 0.1, "low": 0.0001, "high": 0.5}
CODE, MARKER = ("code", 1.0), ("marker", 0.5)


@pytest.fixture(autouse=True)
def _unregistered(monkeypatch: pytest.MonkeyPatch) -> None:
    """.NET as it stands until a plant passes on it, whatever `cells` registers later."""
    plants = {org: plant for org, plant in cells.PLANT_BY_ORG.items() if org != ORG}
    monkeypatch.setattr(cells, "PLANT_BY_ORG", plants)


def _arms(empty: str) -> dict[str, list[dict[str, Any]]]:
    """A planted run's four adapter arms, one of them empty."""
    rows = [{"id": f"x{i}", "change_id": f"c{i}", "exact_match": i % 2} for i in range(4)]
    arms = {f"adapter:{ORG}-{o}|{ORG}-{h}|s1": rows for o in "ab" for h in "ab"}
    return {**arms, empty: []}


Reader = Callable[..., Path]


@pytest.fixture
def read_plant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Reader:
    """`planted_check.py`'s artifact for one plant over ten synthetic runs."""

    def read(
        plant: tuple[str, float],
        *,
        verdicts: dict[int, str] | None = None,
        halves: dict[int, dict[str, float]] | None = None,
        partitions: list[int] = FIRST,
        org: str = ORG,
        train_size: int = 1850,
        metric: str = "logprob_per_token",
        exact: float | None = None,
        **changes: Any,
    ) -> Path:
        convention, fraction = plant
        tag = f"-plant{'' if convention == 'marker' else convention}{fraction}"
        folder = tmp_path / f"{org}{tag}-{len(list(tmp_path.iterdir()))}"
        folder.mkdir()
        argv = ["planted_check.py", "--org", org, "--convention", convention]
        argv += ["--fraction", str(fraction)]
        for k in partitions:
            rows = [
                {
                    "id": f"x{i}",
                    "change_id": f"c{i}",
                    "exact_match": float(i % 2) if exact is None else exact,
                }
                for i in range(4)
            ]
            root = f"/data/corpus-partition-{org}-p{k}-n1850{tag}"
            half = (halves or {}).get(k, PASSES)
            run = {
                "corpora": {
                    f"{org}-{h}": {"source": f"train -> dev windows under {root}/{org}-{h}/refined"}
                    for h in "ab"
                },
                "train_size": train_size,
                **REGISTERED_MADE_WITH,
                "metric": metric,
                "verdict": {
                    "verdict": (verdicts or {}).get(k, "pass"),
                    "binding": {f"{org}-{h}": half for h in "ab"},
                },
                "results": {f"adapter:{org}-{o}|{org}-{h}|s1": rows for o in "ab" for h in "ab"},
                **length.written({f"{org}-{h}": [] for h in "ab"}),
                **changes,
            }
            path = folder / f"p{k}.json"
            path.write_text(json.dumps(run))
            argv += ["--run", str(path)]
        out = folder / f"planted-check-{org}{tag}.json"
        monkeypatch.setattr(sys, "argv", [*argv, "--out", str(out)])
        planted_check.main()
        return out

    return read


@pytest.fixture
def withdraw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict[str, Any]]:
    """`planted_withdrawal.py` over the artifacts; a refusal must leave no record."""

    def run(*plants: Path, org: str = ORG, listed: str = ORG) -> dict[str, Any]:
        admissible = tmp_path / "admissible.json"
        admissible.write_text(json.dumps({"org": listed, "admissible": [*FIRST, 12, 14]}))
        out = tmp_path / "withdrawal.json"
        argv = ["planted_withdrawal.py", "--org", org, "--admissible", str(admissible)]
        monkeypatch.setattr(sys, "argv", [*argv, "--out", str(out), *map(str, plants)])
        try:
            planted_withdrawal.main()
        except SystemExit:
            assert not out.exists()
            raise
        return json.loads(out.read_text())

    return run


def test_both_plants_failed_withdraws_the_organization(read_plant, withdraw) -> None:
    record = withdraw(
        read_plant(CODE, verdicts={2: "mixed", 3: "mixed"}),
        read_plant(MARKER, verdicts={4: "fail"}),
    )
    assert withdrawing_failures(record, org=ORG) == [
        "planted_convention:dotnet|code1.0",
        "planted_convention:dotnet|marker0.5",
    ]
    assert record["org"] == ORG and record["apparatus_holds"] is False and "provenance" in record
    assert record["lora_rank"] == 32


def test_a_plant_failing_on_projection_alone_counts_as_failed(read_plant, withdraw) -> None:
    thin = read_plant(MARKER, halves={7: THIN})
    reading = json.loads(thin.read_text())
    assert reading["passed"] == 10 and not reading["rule_met"]
    record = withdraw(read_plant(CODE, verdicts={2: "mixed"}), thin)
    assert len(withdrawing_failures(record, org=ORG)) == 2


def _edit_count(path: Path, *counts: dict[str, Any]) -> None:
    """Give the artifact's first runs these records, none where one is empty."""
    reading = json.loads(path.read_text())
    for run, count in zip(reading["by_run"], counts, strict=False):
        run.pop(length.KEY, None)
        run |= count
    path.write_text(json.dumps(reading))


def test_a_plant_whose_run_does_not_know_its_count_withdraws_nothing(read_plant, withdraw) -> None:
    """Its verdict may count an example too long for the model, so it is not known to have failed,
    here or at the gate, which reads the record by the same function."""
    code, marker = (read_plant(p, verdicts={2: "mixed"}) for p in (CODE, MARKER))
    known = json.loads(marker.read_text())["by_run"][1][length.KEY]
    _edit_count(marker, {}, length.stated(None))
    with pytest.raises(SystemExit, match=r"dotnet: .*p2\.json: .*left out for length is unknown"):
        withdraw(code, marker)
    _edit_count(marker, {}, {length.KEY: known})
    record = withdraw(code, marker)
    record["checks"][1]["evidence"]["by_run"][1] |= length.stated(None)
    with pytest.raises(ValueError, match=r"p2\.json: .*left out for length is unknown"):
        withdrawing_failures(record, org=ORG)


def test_a_plant_read_before_the_rule_still_withdraws(read_plant, withdraw) -> None:
    code, marker = (read_plant(p, verdicts={2: "mixed"}) for p in (CODE, MARKER))
    for path in (code, marker):
        _edit_count(path, *[{}] * len(FIRST))
        assert length.KEY not in path.read_text()
    assert len(withdrawing_failures(withdraw(code, marker), org=ORG)) == 2


def test_degenerate_adapters_are_the_apparatus_failing(read_plant, withdraw) -> None:
    record = withdraw(read_plant(CODE, exact=0.0), read_plant(MARKER, exact=0.0))
    assert len(withdrawing_failures(record, org=ORG)) == 2


def test_one_failed_plant_withdraws_nothing(read_plant, withdraw) -> None:
    code, marker = (read_plant(p, verdicts={2: "mixed"}) for p in (CODE, MARKER))
    for plants in ((code,), (marker,), (code, read_plant(MARKER)), (code, marker, marker)):
        # A file given twice is one reading, so the third case names two copies.
        given = [*plants]
        if len(plants) == 3:
            copy = marker.with_name("copy.json")
            copy.write_text(marker.read_text())
            given[2] = copy
        with pytest.raises(SystemExit, match="only when every plant"):
            withdraw(*given)


def test_another_organizations_reading_withdraws_nothing(read_plant, withdraw) -> None:
    code = read_plant(CODE, verdicts={2: "mixed"})
    apache = read_plant(MARKER, verdicts={2: "mixed"}, org="apache")
    with pytest.raises(SystemExit, match="not read by its own planted_check.py artifact"):
        withdraw(code, apache)
    marker = read_plant(MARKER, verdicts={2: "mixed"})
    with pytest.raises(SystemExit, match="are of 'apache', not dotnet"):
        withdraw(code, marker, listed="apache")
    record = withdraw(code, marker)
    with pytest.raises(ValueError, match="another organization's"):
        withdrawing_failures(record, org="apache")


@pytest.mark.parametrize(
    ("bad", "match"),
    [
        # Files that are not the check's runs fail it without the apparatus having failed.
        ({"train_size": 1900}, "is not a run of the plant"),
        ({"metric": "exact_match"}, "is not read on 10 runs"),
        ({"partitions": FIRST[:9]}, "is not read on 10 runs"),
        ({"partitions": [*FIRST[:9], FIRST[0]]}, "is not read on 10 runs"),
        ({"partitions": [*FIRST[:9], 12]}, "different partitions"),
    ],
)
def test_a_plant_the_rule_was_not_applied_to_withdraws_nothing(
    read_plant, withdraw, bad: dict, match: str
) -> None:
    code = read_plant(CODE, verdicts={2: "mixed"})
    with pytest.raises(SystemExit, match=match):
        withdraw(code, read_plant(MARKER, verdicts={2: "mixed"}, **bad))


def test_both_plants_are_read_on_the_first_admissible_partitions(read_plant, withdraw) -> None:
    later = [*FIRST[:9], 12]
    plants = [read_plant(p, verdicts={2: "mixed"}, partitions=later) for p in (CODE, MARKER)]
    with pytest.raises(SystemExit, match="not the first admissible"):
        withdraw(*plants)


def test_an_organization_with_a_registered_plant_is_not_withdrawn_here(
    read_plant, withdraw, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cells, "PLANT_BY_ORG", {ORG: MARKER})
    plants = [read_plant(p, verdicts={2: "mixed"}) for p in (CODE, MARKER)]
    with pytest.raises(SystemExit, match="its registered plant"):
        withdraw(*plants)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"rule_met": True}, "records rule_met True"),
        ({"projected_pass": float("nan")}, "records no result"),
        ({"projected_pass": None}, "records no result"),
        ({"passed": "no"}, "records no result"),
        ({"by_run": []}, "is not read on 10 runs"),
        ({"by_run": None}, "records no runs"),
        ({"kind": "k_coverage"}, "not read by its own planted_check.py artifact"),
    ],
)
def test_the_gate_reads_the_record_again(read_plant, withdraw, change: dict, match: str) -> None:
    """The gate applies the rule to the recorded runs, not only the record's own flags."""
    record = withdraw(
        read_plant(CODE, verdicts={2: "mixed"}), read_plant(MARKER, verdicts={2: "mixed"})
    )
    reading = record["checks"][1]["evidence"]
    for key, value in change.items():
        (reading if key in reading and key != "passed" else reading["by_run"][3])[key] = value
    with pytest.raises(ValueError, match=match):
        withdrawing_failures(record, org=ORG)


def test_ten_passing_runs_recorded_as_a_failure_are_refused(read_plant, withdraw) -> None:
    record = withdraw(
        read_plant(CODE, verdicts={2: "mixed"}), read_plant(MARKER, verdicts={2: "mixed"})
    )
    for run in record["checks"][1]["evidence"]["by_run"]:
        run["passed"] = True
        run["evidence"]["verdict"] = "pass"
    with pytest.raises(ValueError, match="records rule_met False, reads True"):
        withdrawing_failures(record, org=ORG)
    # Nor when the reading says it met the rule and only the record's own flag says it failed.
    record["checks"][1]["evidence"]["rule_met"] = True
    with pytest.raises(ValueError, match="meets the rule, so it is its check 5"):
        withdrawing_failures(record, org=ORG)


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"results": {}}, "hold no rows"),
        ({"results": {f"adapter:{ORG}-a|{ORG}-a|s1": []}}, "hold no rows"),
        ({"results": _arms(empty="adapter:dotnet-b|dotnet-b|s1")}, "hold no rows"),
        ({"lora_rank": 256}, "made with"),
        ({"repetition_penalty": [1.1]}, "made with"),
        ({"repetition_penalty": None}, "made with"),
        ({"max_new_tokens": 8}, "made with"),
        ({"inference_dtype": ["bfloat16"]}, "made with"),
        ({"model_id": "Qwen/Qwen2.5-Coder-1.5B-Instruct"}, "made with"),
        ({"model_id": None}, "made with"),
    ],
)
def test_runs_that_are_not_the_check_withdraw_nothing(
    read_plant, withdraw, changes: dict[str, Any], why: str
) -> None:
    code = read_plant(CODE, verdicts={2: "mixed"})
    marker = read_plant(MARKER, verdicts={2: "mixed"}, **changes)
    with pytest.raises(SystemExit, match=why):
        withdraw(code, marker)


def test_one_plants_runs_relabelled_are_not_the_other_plant(read_plant, withdraw) -> None:
    code = read_plant(CODE, verdicts={2: "mixed"})
    relabelled = json.loads(code.read_text()) | {"convention": "marker", "fraction": 0.5}
    marker = code.with_name("relabelled.json")
    marker.write_text(json.dumps(relabelled))
    with pytest.raises(SystemExit, match="is not a run of the plant 'marker'"):
        withdraw(code, marker)


def test_two_artifacts_of_one_name_are_refused(
    read_plant, withdraw, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, marker = (read_plant(p, verdicts={2: "mixed"}) for p in (CODE, MARKER))
    same = marker.with_name(code.name)
    same.write_text(marker.read_text())
    with pytest.raises(SystemExit):
        withdraw(code, same)
    assert "share a file name" in capsys.readouterr().err


@pytest.mark.parametrize("missing", ["partition", "metric"])
def test_a_run_missing_a_field_is_refused_by_name(read_plant, withdraw, missing: str) -> None:
    code, marker = (read_plant(p, verdicts={2: "mixed"}) for p in (CODE, MARKER))
    artifact = json.loads(marker.read_text())
    del artifact["by_run"][0][missing]
    marker.write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="not read on 10 runs of different partitions"):
        withdraw(code, marker)


def test_a_run_whose_flag_and_verdict_disagree_is_refused(read_plant, withdraw) -> None:
    code, marker = (read_plant(p, verdicts={2: "mixed"}) for p in (CODE, MARKER))
    artifact = json.loads(marker.read_text())
    artifact["by_run"][0]["passed"] = False
    marker.write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="records no result"):
        withdraw(code, marker)
