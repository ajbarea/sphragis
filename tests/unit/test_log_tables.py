"""Each research-log table `scripts/log_tables.py` prints is in the log as printed."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("log_tables", ROOT / "scripts" / "log_tables.py")
assert _spec is not None and _spec.loader is not None
log_tables = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(log_tables)

RESULTS = ROOT / "datasets" / "results"
LOG = (ROOT / "docs" / "research-log.md").read_text()

#: The tables the log quotes from these artifacts, each as the generator prints it.
TABLES = {
    "Qt at K = 10": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-qt-rp1.0-logprob_per_token.json"
    ),
    "Qt at K = 15": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-qt-rp1.0-logprob_per_token-k15.json"
    ),
    "Wikimedia at K = 20": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-wikimedia-rp1.0-logprob_per_token-k20.json"
    ),
    "OpenStack at K = 10 by chain": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-openstack-rp1.0-logprob_per_token-chains.json"
    ),
    "Wikimedia at K = 20 by chain": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-wikimedia-rp1.0-logprob_per_token-chains-k20.json"
    ),
    "Qt at K = 10 by chain": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-qt-rp1.0-logprob_per_token-chains.json"
    ),
    "H2, Qt against Chromium, at K = 10 by chain": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-chains.json"
    ),
    "H2, Qt against Chromium, at K = 40 by chain": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-chains-k40.json"
    ),
    "Six-cell, s′ and calibrated H2 sizing": lambda: log_tables.sizing(
        [
            RESULTS / f"partition-sensitivity-{name}.json"
            for name in (
                "openstack-rp1.0-cells6-logprob_per_token-chains-k10",
                "wikimedia-rp1.0-cells6-logprob_per_token-chains-k20",
                "qt-rp1.0-cells6-logprob_per_token-chains-k10",
                "openstack-rp1.0-logprob_per_token-other-chains-k10",
                "wikimedia-rp1.0-logprob_per_token-other-chains-k20",
                "wikimedia-rp1.0-logprob_per_token-other-chains-k20-calibrated",
                "qt-rp1.0-logprob_per_token-other-chains-k10",
                "qt-rp1.0-foreignchromium-logprob_per_token-chains-k40-calibrated",
            )
        ]
    ),
    "Qt's K": lambda: log_tables.k_coverage(RESULTS / "k-coverage-qt-likelihood.json"),
    "Qt's K by chain": lambda: log_tables.k_coverage(
        RESULTS / "k-coverage-qt-likelihood-chains.json"
    ),
    "OpenStack's K by chain": lambda: log_tables.k_coverage(
        RESULTS / "k-coverage-openstack-likelihood-chains.json"
    ),
    "Wikimedia's K by chain": lambda: log_tables.k_coverage(
        RESULTS / "k-coverage-wikimedia-likelihood-chains.json"
    ),
    "Wikimedia's K": lambda: log_tables.k_coverage(
        RESULTS / "k-coverage-wikimedia-likelihood.json"
    ),
    ".NET's K at both sizes": lambda: log_tables.k_coverage(
        RESULTS / "k-coverage-dotnet-likelihood.json"
    ),
    "Apache's K": lambda: log_tables.k_coverage(RESULTS / "k-coverage-apache-likelihood.json"),
    ".NET at K = 20, at 97.5% alone": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-dotnet-rp1.0-logprob_per_token-k20.json"
    ),
    "Apache at K = 10, at 97.5% alone": lambda: log_tables.sensitivity(
        RESULTS / "partition-sensitivity-apache-rp1.0-logprob_per_token-k10.json"
    ),
    "s split, OpenStack and Wikimedia": lambda: log_tables.split(["openstack", "wikimedia"]),
    "s split, Qt": lambda: log_tables.split(["qt"]),
    "s split without lexer-unsure rows": lambda: log_tables.split(
        ["openstack", "wikimedia", "qt"], lexer_sure=True
    ),
}


@pytest.mark.parametrize("name", sorted(TABLES))
def test_the_log_quotes_each_table_as_its_artifact_prints_it(name: str) -> None:
    table = TABLES[name]()
    # Whole: a row the log adds after the table fails as a changed one does.
    whole = re.compile(rf"(?m)^{re.escape(table)}\n(?!\|)")
    assert whole.search(LOG + "\n"), f"{name}: the log's table differs from\n{table}"


def test_sizing_reads_a_run_made_before_calibration_existed() -> None:
    path = RESULTS / "partition-sensitivity-qt-rp1.0-logprob_per_token-chains.json"
    row = log_tables.sizing([path]).splitlines()[-1]
    assert row.startswith("| H1 Qt, s | 10 |")
    assert "calibrated" not in row


@pytest.mark.parametrize(
    "name",
    [
        # null-only: no detectable effects at the sizing bound
        "partition-sensitivity-openstack-rp1.0-logprob_per_token-chains-k12-null.json",
        # made before runs recorded their hypothesis
        "partition-sensitivity-qt-rp1.0-logprob_per_token.json",
    ],
)
def test_sizing_refuses_a_run_it_cannot_read_by_name(name: str) -> None:
    with pytest.raises(
        SystemExit, match=f"{re.escape(name)}: not a full partition-sensitivity run"
    ):
        log_tables.sizing([RESULTS / name])


def test_a_k_found_at_two_sizes_prints_both_grids(tmp_path: Path) -> None:
    def at(size: int, *rates: tuple[int, float, bool]) -> dict:
        grid = [
            {"runs": k, "null_false_positive": {"0.975": rate}, "within_nominal": held}
            for k, rate, held in rates
        ]
        return {"planned_changes": size, "grid": grid}

    path = tmp_path / "k.json"
    beside = at(3_445, (10, 0.02, False), (12, 0.012, True))
    whole = {**at(2_925, (10, 0.01, True)), "nominal": {"0.975": 0.0125}, "refused_rate": beside}
    path.write_text(json.dumps(whole))
    printed = log_tables.k_coverage(path).strip().split("\n")
    rows = [[cell.strip() for cell in row.strip("|").split("|")] for row in printed]
    assert rows[0][:2] == ["test changes", "K"]
    assert [r for r in rows if r[0].isdigit()] == [
        ["2925", "10", "0.01", "yes"],
        ["3445", "10", "0.02", "no"],
        ["3445", "12", "0.012", "yes"],
    ]
