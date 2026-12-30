#!/usr/bin/env python3
"""Assert every number on the docs site against the artifact that produced it.

The site restates decisions that were made from measurements, and a restatement rots the
way a generated table rots: the apparatus moves, the number in the page does not, and
nothing says so. So each figure quoted under `docs/` is registered here as a claim
against a path into a committed artifact, and a figure nothing resolves is reported as
UNBACKED rather than passed over.

A claim passes when the artifact's value rounds to the literal in the page, at the
literal's own precision. Quoting 0.031 for 0.031578947368421074 is correct reporting, and
a comparator demanding string equality would reject every rounded figure on the site.

`--index` regenerates `docs/artifacts.md` from what the scripts declare they write, so the
index is derived rather than maintained. Without it the index is checked, not rewritten,
which is what the test suite runs.

Run: uv run --no-sync --no-active python harvest.py           # report
     uv run --no-sync --no-active python harvest.py --check   # the same, as a gate
     uv run --no-sync --no-active python harvest.py --index   # rewrite docs/artifacts.md
     uv run --no-sync --no-active python harvest.py --scan    # figures no claim asserts

The claim machinery is a copy of `papers/org-house-style/harvest.py`, not an import. That
paper reads this repository's artifacts from outside it; a repository whose stated
invariant is to reproduce years from now does not take a dependency on a manuscript.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import pathlib
import re
import subprocess
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent
DOCS = ROOT / "docs"
SCRIPTS = ROOT / "scripts"
RESULTS = "datasets/results"
INDEX_PAGE = DOCS / "artifacts.md"

# Artifacts the pages quote. The corpus counts live in the frozen manifests rather than
# under datasets/results, because the window sizes are a property of the seal and the
# window report that also carries them is a pre-refreeze artifact.
MANIFEST_OS = "datasets/gerrit/openstack/manifest.json"
MANIFEST_QT = "datasets/gerrit/qt/manifest.json"
DEV = f"{RESULTS}/rq1-qtfull-fp32-seeds.json"
PILOT = f"{RESULTS}/pilot-outcomes.json"
FP32_PILOT = f"{RESULTS}/rq1-pilot-fp32-pilot.json"
UNEQUAL = f"{RESULTS}/rq1-pilot.json"
WINDOW_V3 = f"{RESULTS}/window-report-openstack-v3.json"
CONTAMINATION = f"{RESULTS}/contamination-openstack-6mo-with_context-rp1.0.json"
CALIBRATION = f"{RESULTS}/interval-calibration.json"
CALIBRATION_AVERAGED = f"{RESULTS}/interval-calibration-change-averaged.json"
INFORMATIVENESS = f"{RESULTS}/cluster-informativeness.json"
COVERAGE = f"{RESULTS}/crossed-coverage.json"
# The registered metric's pilots, simulations at each organization's K, and K sources.
PARTITION_PILOT = f"{RESULTS}/partition-pilot-openstack-likelihood.json"
PARTITION_PILOT_WM = f"{RESULTS}/partition-pilot-wikimedia-likelihood.json"
PILOT_CHAINS_OS = f"{RESULTS}/partition-pilot-openstack-likelihood-chains.json"
PILOT_CHAINS_WM = f"{RESULTS}/partition-pilot-wikimedia-likelihood-chains.json"
PILOT_CHAINS_QT = f"{RESULTS}/partition-pilot-qt-likelihood-chains.json"
AT_975 = ["intervals", "0.975"]
AT_95 = ["intervals", "0.95"]
PARTITION_SENSITIVITY = f"{RESULTS}/partition-sensitivity-openstack-rp1.0-logprob_per_token.json"
PARTITION_SENSITIVITY_WM = (
    f"{RESULTS}/partition-sensitivity-wikimedia-rp1.0-logprob_per_token-k20.json"
)
# Each H1 cell's simulation under relation chains, at its K of record.
PARTITION_SENSITIVITY_CHAINS = {
    org: f"{RESULTS}/partition-sensitivity-{org}-rp1.0-logprob_per_token-chains{suffix}.json"
    for org, suffix in (("openstack", ""), ("wikimedia", "-k20"), ("qt", ""))
}
K_COVERAGE_OS = f"{RESULTS}/k-coverage-openstack-likelihood.json"
K_COVERAGE_WM = f"{RESULTS}/k-coverage-wikimedia-likelihood.json"
K_COVERAGE_OS_CHAINS = f"{RESULTS}/k-coverage-openstack-likelihood-chains.json"
K_COVERAGE_WM_CHAINS = f"{RESULTS}/k-coverage-wikimedia-likelihood-chains.json"
K_COVERAGE_QT_CHAINS = f"{RESULTS}/k-coverage-qt-likelihood-chains.json"
K_COVERAGE_NET = f"{RESULTS}/k-coverage-dotnet-likelihood.json"
K_COVERAGE_APACHE = f"{RESULTS}/k-coverage-apache-likelihood.json"
NET_BOUND = f"{RESULTS}/partition-sensitivity-dotnet-rp1.0-logprob_per_token-k20.json"
APACHE_BOUND = f"{RESULTS}/partition-sensitivity-apache-rp1.0-logprob_per_token-k10.json"
APACHE_NULL_K10 = f"{RESULTS}/partition-sensitivity-apache-rp1.0-logprob_per_token-k10-null.json"
SESOI = f"{RESULTS}/likelihood-sesoi.json"
CENSORING = f"{RESULTS}/censoring.json"
MARKER_1 = f"{RESULTS}/calibration-marker-1.json"
#: Check 5 read under its registered rule (research log, 2026-11-16 item 4, and 2026-11-17).
CHECK5_OPENSTACK = f"{RESULTS}/planted-check-openstack-code1.0.json"
CHECK5_WIKIMEDIA = f"{RESULTS}/planted-check-wikimedia-code1.0.json"
CHECK5_QT_CODE = f"{RESULTS}/planted-check-qt-code1.0.json"
CHECK5_QT_MARKER = f"{RESULTS}/planted-check-qt-marker0.5.json"
CHECK5_APACHE = f"{RESULTS}/planted-check-apache-code1.0.json"
CHECK5_NET_CODE = f"{RESULTS}/planted-check-dotnet-code1.0.json"
CHECK5_NET_MARKER = f"{RESULTS}/planted-check-dotnet-marker0.5.json"
PAIRED_APACHE = f"{RESULTS}/planted-paired-apache-code1.0.json"
PAIRED_NET = f"{RESULTS}/planted-paired-dotnet-code1.0.json"

DEV_CROSSED = ["readings", "pooled", "crossed", "per_org"]
NON_DEGENERACY = ["outcome_neutral", "checks", "#name=non_degeneracy", "evidence", "exact_match"]
QT_CONTROL = ["outcome_neutral", "checks", "#name=positive_control:qt|s1", "evidence", "interval"]
NEAR_DUPLICATE = ["openstack", "near_duplicate_rate", "train->dev"]

#: claim id -> (page under docs/, the literal as it appears, artifact path, path into the
#: artifact, options). An option dict may carry `scale` (the page quotes a percentage of a
#: rate), `exact` (the literal must equal the value, not round to it), `text` (the value is
#: a word rather than a number, and with `code` is counted only where the page sets it as
#: inline code, because "pass" and "mixed" are also ordinary words on a page about a gate),
#: `occurrences` (the literal is quoted more than once), `after` (the literal is counted only
#: where this text precedes it, for a small integer such as a K that the page also uses for
#: other quantities), or `reduce`, which with `min:a/b` or
#: `max:a/b` reads `a/b` under every entry at the path and takes the extreme.
H2_K40 = (
    f"{RESULTS}/partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-chains-k40.json"
)
H2_K40_AT = ["by_target", "sizing_bound_90", "by_level"]
H2_K40_CALIBRATED = (
    f"{RESULTS}/partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-chains"
    "-k40-calibrated.json"
)
# H2 on s and s' at two cells, the registered spread point alone (research log, 2026-11-13), and
# its s' K source at K = 40 (2026-11-14).
H2_K40_TWO_CELLS = (
    f"{RESULTS}/partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-chains"
    "-k40-calibrated-sizing_bound_90.json"
)
H2_PRIME_K40_TWO_CELLS = (
    f"{RESULTS}/partition-sensitivity-qt-rp1.0-foreignchromium-logprob_per_token-other-chains"
    "-k40-calibrated-sizing_bound_90.json"
)
H2_PRIME_K_SOURCE = f"{RESULTS}/k-coverage-qt-foreignchromium-likelihood-split-other-chains.json"
# Each H1 cell's sizing at six cells: s, and s' at its s cell's K (Wikimedia's calibrated).
PARTITION_SENSITIVITY_CELLS6 = {
    org: f"{RESULTS}/partition-sensitivity-{org}-rp1.0-cells6-logprob_per_token-chains-k{k}.json"
    for org, k in (("openstack", 10), ("wikimedia", 20), ("qt", 10))
}
PARTITION_SENSITIVITY_OTHER = {
    org: f"{RESULTS}/partition-sensitivity-{org}-rp1.0-logprob_per_token-other-chains-k{k}.json"
    for org, k in (("openstack", "10"), ("wikimedia", "20-calibrated"), ("qt", "10"))
}

CLAIMS: list[tuple[Any, ...]] = [
    # protocol.md: the corpus, and where the dev-window reading stands.
    ("corpus_os", "protocol.md", "5,053", MANIFEST_OS, ["counts"], {"reduce": "sum"}),
    ("corpus_qt", "protocol.md", "9,445", MANIFEST_QT, ["counts"], {"reduce": "sum"}),
    ("seal_os", "protocol.md", "532", MANIFEST_OS, ["counts", "pilot"]),
    ("train_os", "protocol.md", "4,006", MANIFEST_OS, ["counts", "train"]),
    ("dev_os_n", "protocol.md", "515", MANIFEST_OS, ["counts", "dev"]),
    ("seal_qt", "protocol.md", "1,146", MANIFEST_QT, ["counts", "pilot"]),
    ("train_qt", "protocol.md", "7,494", MANIFEST_QT, ["counts", "train"]),
    ("dev_qt_n", "protocol.md", "805", MANIFEST_QT, ["counts", "dev"]),
    # The seal itself: the test window's content hash over no content. Quoted rather than
    # its count, because a page saying the window holds "0" examples is a page whose claim
    # any stray zero satisfies.
    (
        "seal_hash",
        "protocol.md",
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        MANIFEST_OS,
        ["hashes", "test"],
        {"text": True, "occurrences": 2},
    ),
    # The development reads by relation chain, the test read's unit, each against its bound.
    ("dev_runs", "protocol.md", "22", PILOT_CHAINS_OS, ["runs"]),
    ("dev_runs_wm", "protocol.md", "22", PILOT_CHAINS_WM, ["runs"]),
    ("dev_runs_qt", "protocol.md", "22", PILOT_CHAINS_QT, ["runs"]),
    ("dev_changes", "protocol.md", "203", PILOT_CHAINS_OS, ["changes"]),
    ("dev_changes_wm", "protocol.md", "422", PILOT_CHAINS_WM, ["changes"]),
    ("dev_changes_qt", "protocol.md", "363", PILOT_CHAINS_QT, ["changes"]),
    ("dev_sesoi", "protocol.md", "0.0161", SESOI, ["sesoi"]),
    ("dev_h1", "protocol.md", "+0.0231", PILOT_CHAINS_OS, ["estimate"], {"occurrences": 2}),
    ("dev_h1_975_low", "protocol.md", "+0.0082", PILOT_CHAINS_OS, [*AT_975, "low"]),
    ("dev_h1_975_high", "protocol.md", "+0.0400", PILOT_CHAINS_OS, [*AT_975, "high"]),
    ("dev_h1_95_low", "protocol.md", "+0.0097", PILOT_CHAINS_OS, [*AT_95, "low"]),
    ("dev_h1_95_high", "protocol.md", "+0.0380", PILOT_CHAINS_OS, [*AT_95, "high"]),
    ("dev_h1_wm", "protocol.md", "+0.0058", PILOT_CHAINS_WM, ["estimate"], {"occurrences": 2}),
    ("dev_h1_wm_975_low", "protocol.md", "-0.0006", PILOT_CHAINS_WM, [*AT_975, "low"]),
    ("dev_h1_wm_975_high", "protocol.md", "+0.0124", PILOT_CHAINS_WM, [*AT_975, "high"]),
    ("dev_h1_wm_95_low", "protocol.md", "+0.0001", PILOT_CHAINS_WM, [*AT_95, "low"]),
    ("dev_h1_wm_95_high", "protocol.md", "+0.0116", PILOT_CHAINS_WM, [*AT_95, "high"]),
    ("dev_h1_qt", "protocol.md", "+0.0101", PILOT_CHAINS_QT, ["estimate"], {"occurrences": 2}),
    ("dev_h1_qt_975_low", "protocol.md", "+0.0031", PILOT_CHAINS_QT, [*AT_975, "low"]),
    ("dev_h1_qt_975_high", "protocol.md", "+0.0181", PILOT_CHAINS_QT, [*AT_975, "high"]),
    ("dev_h1_qt_95_low", "protocol.md", "+0.0041", PILOT_CHAINS_QT, [*AT_95, "low"]),
    ("dev_h1_qt_95_high", "protocol.md", "+0.0169", PILOT_CHAINS_QT, [*AT_95, "high"]),
    # registered-decisions.md
    # H2 at K = 40 by chain, its full simulation (research log, 2026-10-30).
    (
        "rd_h2_k40_null_975",
        "registered-decisions.md",
        "0.01325",
        H2_K40,
        ["by_target", "sizing_bound_90", "null_false_positive", "0.975"],
        {"after": "rate is "},
    ),
    (
        "rd_h2_k40_null_95",
        "registered-decisions.md",
        "0.0245",
        H2_K40,
        ["by_target", "sizing_bound_90", "null_false_positive", "0.95"],
    ),
    (
        "rd_h2_k40_mde_975",
        "registered-decisions.md",
        "+0.0109",
        H2_K40_CALIBRATED,
        [*H2_K40_AT, "0.975", "by_cells", "1", "minimum_detectable_effect"],
    ),
    (
        "rd_h2_k40_mde_95",
        "registered-decisions.md",
        "+0.0103",
        H2_K40_CALIBRATED,
        [*H2_K40_AT, "0.95", "by_cells", "1", "minimum_detectable_effect"],
    ),
    # H2 on both scores at two cells, and its s' cell's own critical p (#274).
    (
        "rd_h2_s_two_cells_975",
        "registered-decisions.md",
        "+0.0118",
        H2_K40_TWO_CELLS,
        [*H2_K40_AT, "0.975", "by_cells", "2", "minimum_detectable_effect"],
    ),
    (
        "rd_h2_s_prime_two_cells_975",
        "registered-decisions.md",
        "+0.0070",
        H2_PRIME_K40_TWO_CELLS,
        [*H2_K40_AT, "0.975", "by_cells", "2", "minimum_detectable_effect"],
    ),
    (
        "rd_h2_s_two_cells_95",
        "registered-decisions.md",
        "+0.0110",
        H2_K40_TWO_CELLS,
        [*H2_K40_AT, "0.95", "by_cells", "2", "minimum_detectable_effect"],
    ),
    (
        "rd_h2_s_prime_two_cells_95",
        "registered-decisions.md",
        "+0.0065",
        H2_PRIME_K40_TWO_CELLS,
        [*H2_K40_AT, "0.95", "by_cells", "2", "minimum_detectable_effect"],
    ),
    (
        "rd_h2_s_prime_critical_975",
        "registered-decisions.md",
        "0.0148",
        H2_PRIME_K_SOURCE,
        ["critical_p", "0.975"],
    ),
    (
        "rd_h2_s_prime_critical_95",
        "registered-decisions.md",
        "0.0241",
        H2_PRIME_K_SOURCE,
        ["critical_p", "0.95"],
    ),
    (
        "rd_cluster_r_os",
        "registered-decisions.md",
        "-0.026",
        INFORMATIVENESS,
        ["summary", "openstack", "correlation_median"],
    ),
    (
        "rd_cluster_r_qt",
        "registered-decisions.md",
        "-0.006",
        INFORMATIVENESS,
        ["summary", "qt", "correlation_median"],
    ),
    (
        "rd_pooled_fp_45",
        "registered-decisions.md",
        "0.0575",
        CALIBRATION,
        ["ladder", "45", "false_positive_rate"],
    ),
    (
        "rd_pooled_fp_91",
        "registered-decisions.md",
        "0.0480",
        CALIBRATION,
        ["ladder", "91", "false_positive_rate"],
    ),
    (
        "rd_averaged_fp_45",
        "registered-decisions.md",
        "0.0638",
        CALIBRATION_AVERAGED,
        ["ladder", "45", "false_positive_rate"],
    ),
    (
        "rd_averaged_fp_91",
        "registered-decisions.md",
        "0.0555",
        CALIBRATION_AVERAGED,
        ["ladder", "91", "false_positive_rate"],
    ),
    (
        "rd_boundary_qt",
        "registered-decisions.md",
        "+0.045",
        UNEQUAL,
        ["verdict", "binding", "qt", "estimate"],
    ),
    (
        "rd_boundary_qt_low",
        "registered-decisions.md",
        "+0.000",
        UNEQUAL,
        ["verdict", "binding", "qt", "low"],
        {"exact": True},
    ),
    (
        "rd_boundary_dev_low",
        "registered-decisions.md",
        "+0.0000",
        DEV,
        [*DEV_CROSSED, "openstack", "low"],
        {"exact": True},
    ),
    (
        "rd_test_censoring",
        "registered-decisions.md",
        "0.75",
        CENSORING,
        ["differential_missing", "test_by_fetch_month", "2027-02"],
        {"scale": 100},
    ),
    (
        "rd_dev_censoring",
        "registered-decisions.md",
        "10.33",
        CENSORING,
        ["differential_missing", "windows", "dev"],
        {"scale": 100},
    ),
    (
        "rd_minkpp",
        "registered-decisions.md",
        "-0.075",
        CONTAMINATION,
        ["report", "min_k_plus_plus", "gap"],
    ),
    (
        "rd_guided",
        "registered-decisions.md",
        "+0.008",
        CONTAMINATION,
        ["report", "guided_completion", "gap"],
    ),
    (
        "rd_leak_07",
        "registered-decisions.md",
        "0.97",
        WINDOW_V3,
        [*NEAR_DUPLICATE, "0.7", "rate"],
        {"scale": 100},
    ),
    (
        "rd_leak_08",
        "registered-decisions.md",
        "0.00",
        WINDOW_V3,
        [*NEAR_DUPLICATE, "0.8", "rate"],
        {"scale": 100},
    ),
    (
        "rd_coverage_median",
        "registered-decisions.md",
        "0.122",
        COVERAGE,
        ["cells", "#seeds=3,sigma_b=0.02"],
        {"reduce": "add:median_seed_above+median_seed_below"},
    ),
    (
        "rd_coverage_crossed",
        "registered-decisions.md",
        "0.073",
        COVERAGE,
        ["cells", "#seeds=3,sigma_b=0.02"],
        {"reduce": "add:crossed_above+crossed_below"},
    ),
    (
        "rd_partition_fp_low",
        "registered-decisions.md",
        "0.00725",
        PARTITION_SENSITIVITY,
        ["by_target"],
        # Also Wikimedia's lowest 95% rate (rd_partition_fp_95_low_wm).
        {"reduce": "min:null_false_positive/0.975", "occurrences": 2},
    ),
    (
        "rd_partition_fp_high",
        "registered-decisions.md",
        "0.01125",
        PARTITION_SENSITIVITY,
        ["by_target"],
        {"reduce": "max:null_false_positive/0.975"},
    ),
    (
        "rd_partition_fp_nominal",
        "registered-decisions.md",
        "0.0125",
        PARTITION_SENSITIVITY,
        ["levels", "0"],
        # With the replication family's one-sided 0.0125, the chain rates', the K grid's, H2's
        # K = 40 nominal and .NET's K.
        {"reduce": "one_sided", "occurrences": 6},
    ),
    (
        "rd_partition_fp_nominal_95",
        "registered-decisions.md",
        "0.025",
        PARTITION_SENSITIVITY,
        ["levels", "1"],
        {"reduce": "one_sided", "after": "against ", "occurrences": 3},
    ),
    (
        "rd_partition_fp_95_low",
        "registered-decisions.md",
        "0.01775",
        PARTITION_SENSITIVITY,
        ["by_target"],
        {"reduce": "min:null_false_positive/0.95"},
    ),
    (
        "rd_partition_fp_95_high",
        "registered-decisions.md",
        "0.02175",
        PARTITION_SENSITIVITY,
        ["by_target"],
        {"reduce": "max:null_false_positive/0.95"},
    ),
    (
        "rd_partition_fp_95_low_wm",
        "registered-decisions.md",
        "0.00725",
        PARTITION_SENSITIVITY_WM,
        ["by_target"],
        {"reduce": "min:null_false_positive/0.95", "occurrences": 2},
    ),
    (
        "rd_partition_fp_95_high_wm",
        "registered-decisions.md",
        "0.02475",
        PARTITION_SENSITIVITY_WM,
        ["by_target"],
        {"reduce": "max:null_false_positive/0.95", "after": "0.00725 to "},
    ),
    (
        "rd_partition_floor",
        "registered-decisions.md",
        "0.0065",
        PARTITION_SENSITIVITY,
        ["by_target", "pilot_lower_90", "calibration", "spread"],
    ),
    (
        "rd_grid_k15_wm",
        "registered-decisions.md",
        "0.0135",
        K_COVERAGE_WM,
        ["grid", "#runs=15", "null_false_positive", "0.975"],
    ),
    (
        "rd_grid_k35_wm",
        "registered-decisions.md",
        "0.013",
        K_COVERAGE_WM,
        ["grid", "#runs=35", "null_false_positive", "0.975"],
        {"exact": True},
    ),
    (
        "rd_sesoi_exact_match",
        "registered-decisions.md",
        "0.01",
        SESOI,
        ["exact_match_sesoi"],
        {"exact": True},
    ),
    (
        "protocol_sesoi_exact_match",
        "protocol.md",
        "0.01",
        SESOI,
        ["exact_match_sesoi"],
        {"exact": True},
    ),
    (
        "rd_sesoi",
        "registered-decisions.md",
        "0.0161",
        SESOI,
        ["sesoi"],
    ),
    (
        "rd_partition_sd",
        "registered-decisions.md",
        "0.0068",
        PARTITION_PILOT,
        ["sizing", "sd_upper"],
    ),
    (
        "rd_partition_sd_wm",
        "registered-decisions.md",
        "0.0080",
        PARTITION_PILOT_WM,
        ["sizing", "sd_upper"],
    ),
    (
        "rd_partition_k",
        "registered-decisions.md",
        "10",
        K_COVERAGE_OS,
        ["runs"],
        {"after": "OpenStack K = ", "occurrences": 2},
    ),
    (
        "rd_partition_k_wm",
        "registered-decisions.md",
        "20",
        K_COVERAGE_WM,
        ["runs"],
        {"after": "Wikimedia K = ", "occurrences": 2},
    ),
    (
        "rd_partition_k_chains",
        "registered-decisions.md",
        "10",
        K_COVERAGE_OS_CHAINS,
        ["runs"],
        {"after": "OpenStack's K is "},
    ),
    (
        "rd_partition_k_wm_chains",
        "registered-decisions.md",
        "20",
        K_COVERAGE_WM_CHAINS,
        ["runs"],
        {"after": "Wikimedia's K is "},
    ),
    (
        "rd_partition_k_qt_chains",
        "registered-decisions.md",
        "10",
        K_COVERAGE_QT_CHAINS,
        ["runs"],
        {"after": "Qt's K is "},
    ),
    (
        "rd_partition_k_qt_chains_heading",
        "registered-decisions.md",
        "10",
        K_COVERAGE_QT_CHAINS,
        ["runs"],
        {"after": "Qt K = "},
    ),
    (
        "rd_k_net",
        "registered-decisions.md",
        "20",
        K_COVERAGE_NET,
        ["runs"],
        {"after": ".NET K = "},
    ),
    (
        "rd_k_net_refused",
        "registered-decisions.md",
        "20",
        K_COVERAGE_NET,
        ["refused_rate", "runs"],
        {"after": "both sizes give "},
    ),
    (
        "rd_k_net_null_k20",
        "registered-decisions.md",
        "0.0115",
        K_COVERAGE_NET,
        ["grid", "#runs=20", "null_false_positive", "0.975"],
        {"after": "rate at K = 20 is ", "exact": True},
    ),
    (
        "rd_k_net_null_k20_refused",
        "registered-decisions.md",
        "0.011",
        K_COVERAGE_NET,
        ["refused_rate", "grid", "#runs=20", "null_false_positive", "0.975"],
        {"after": "2,925 changes and ", "exact": True},
    ),
    (
        "rd_k_net_null_k15",
        "registered-decisions.md",
        "0.01275",
        K_COVERAGE_NET,
        ["grid", "#runs=15", "null_false_positive", "0.975"],
        {"exact": True},
    ),
    (
        "rd_net_bound",
        "registered-decisions.md",
        "+0.0061",
        NET_BOUND,
        [
            "by_target",
            "sizing_bound_90",
            "by_level",
            "0.975",
            "by_cells",
            "1",
            "minimum_detectable_effect",
        ],
    ),
    (
        "rd_k_apache",
        "registered-decisions.md",
        "10",
        K_COVERAGE_APACHE,
        ["runs"],
        {"after": "Apache K = "},
    ),
    (
        "rd_k_apache_planned",
        "registered-decisions.md",
        "13,794",
        K_COVERAGE_APACHE,
        ["planned_changes"],
    ),
    (
        "rd_apache_sizing_bound",
        "registered-decisions.md",
        "0.0018",
        K_COVERAGE_APACHE,
        ["spread_targets", "sizing_bound_90"],
        {"after": "its sizing bound, "},
    ),
    (
        "rd_apache_floor",
        "registered-decisions.md",
        "0.0020",
        APACHE_NULL_K10,
        ["by_target", "sizing_bound_90", "calibration", "spread"],
        {"after": "simulation's floor, "},
    ),
    (
        "rd_apache_bound",
        "registered-decisions.md",
        "+0.0015",
        APACHE_BOUND,
        [
            "by_target",
            "sizing_bound_90",
            "by_level",
            "0.975",
            "by_cells",
            "1",
            "minimum_detectable_effect",
        ],
    ),
    (
        "rd_partition_fp_low_wm",
        "registered-decisions.md",
        "0.0035",
        PARTITION_SENSITIVITY_WM,
        ["by_target"],
        {"reduce": "min:null_false_positive/0.975"},
    ),
    (
        "rd_partition_fp_high_wm",
        "registered-decisions.md",
        "0.01325",
        PARTITION_SENSITIVITY_WM,
        ["by_target"],
        # H2's K = 40 rate is the same figure by coincidence and has its own claim.
        {"reduce": "max:null_false_positive/0.975", "after": "to "},
    ),
    (
        "rd_cell_power",
        "registered-decisions.md",
        "0.9915",
        PARTITION_SENSITIVITY_CELLS6["openstack"],
        ["cell_power", "6"],
    ),
    *(
        (
            f"rd_chain_fp_{level}_{org}",
            "registered-decisions.md",
            value,
            PARTITION_SENSITIVITY_CHAINS[org],
            ["by_target", target, "null_false_positive", level],
            {"after": after},
        )
        for org, level, target, value, after in (
            ("openstack", "0.975", "sizing_bound_90", "0.0075", "at the stricter level "),
            ("wikimedia", "0.975", "sizing_bound_90", "0.011", "for OpenStack, "),
            ("qt", "0.975", "sizing_bound_90", "0.01175", "for Wikimedia and "),
            ("openstack", "0.95", "sizing_bound_90", "0.019", "at the 95% level "),
            ("wikimedia", "0.95", "sizing_bound_90", "0.02475", "0.019, "),
            ("qt", "0.95", "sizing_bound_90", "0.025", "0.02475 and "),
            ("qt", "0.975", "pilot_upper_99", "0.01875", ""),
        )
    ),
    *(
        (
            f"rd_partition_mde_{score}_{level}_{org}",
            "registered-decisions.md",
            value,
            (PARTITION_SENSITIVITY_CELLS6 if score == "s" else PARTITION_SENSITIVITY_OTHER)[org],
            [
                "by_target",
                "sizing_bound_90",
                "by_level",
                level,
                "by_cells",
                "6",
                "minimum_detectable_effect",
            ],
        )
        for score, org, level, value in (
            ("s", "openstack", "0.975", "+0.0124"),
            ("s", "openstack", "0.95", "+0.0115"),
            ("s", "wikimedia", "0.975", "+0.0080"),
            ("s", "wikimedia", "0.95", "+0.0074"),
            ("s", "qt", "0.975", "+0.0085"),
            ("s", "qt", "0.95", "+0.0079"),
            ("other", "openstack", "0.975", "+0.0096"),
            ("other", "openstack", "0.95", "+0.0090"),
            ("other", "wikimedia", "0.975", "+0.0078"),
            ("other", "wikimedia", "0.95", "+0.0073"),
            ("other", "qt", "0.975", "+0.0054"),
            ("other", "qt", "0.95", "+0.0050"),
        )
    ),
    # outcome-neutral.md
    (
        "on_minkpct",
        "outcome-neutral.md",
        "-0.130",
        CONTAMINATION,
        ["report", "min_k_percent", "gap"],
    ),
    (
        "on_minkpp",
        "outcome-neutral.md",
        "-0.075",
        CONTAMINATION,
        ["report", "min_k_plus_plus", "gap"],
    ),
    ("on_gapk", "outcome-neutral.md", "-0.056", CONTAMINATION, ["report", "gap_k_percent", "gap"]),
    (
        "on_guided",
        "outcome-neutral.md",
        "+0.008",
        CONTAMINATION,
        ["report", "guided_completion", "gap"],
    ),
    ("on_control", "outcome-neutral.md", "+0.333", PILOT, ["interval", "estimate"]),
    ("on_control_low", "outcome-neutral.md", "+0.133", PILOT, ["interval", "low"]),
    ("on_control_high", "outcome-neutral.md", "+0.565", PILOT, ["interval", "high"]),
    ("on_base_em", "outcome-neutral.md", "0.074", FP32_PILOT, [*NON_DEGENERACY, "base|openstack"]),
    (
        "on_adapted_em",
        "outcome-neutral.md",
        "0.407",
        FP32_PILOT,
        [*NON_DEGENERACY, "adapter:openstack|openstack|s1"],
    ),
    ("on_qt_control", "outcome-neutral.md", "+0.218", FP32_PILOT, [*QT_CONTROL, "estimate"]),
    ("on_qt_control_low", "outcome-neutral.md", "+0.120", FP32_PILOT, [*QT_CONTROL, "low"]),
    ("on_qt_control_high", "outcome-neutral.md", "+0.337", FP32_PILOT, [*QT_CONTROL, "high"]),
    (
        "on_leak_07",
        "outcome-neutral.md",
        "0.97",
        WINDOW_V3,
        [*NEAR_DUPLICATE, "0.7", "rate"],
        {"scale": 100},
    ),
    (
        "on_leak_06",
        "outcome-neutral.md",
        "1.36",
        WINDOW_V3,
        [*NEAR_DUPLICATE, "0.6", "rate"],
        {"scale": 100},
    ),
    (
        "on_leak_05",
        "outcome-neutral.md",
        "1.75",
        WINDOW_V3,
        [*NEAR_DUPLICATE, "0.5", "rate"],
        {"scale": 100},
    ),
    (
        "on_check5_os_passed",
        "outcome-neutral.md",
        "10",
        CHECK5_OPENSTACK,
        ["passed"],
        {"after": "plant passed "},
    ),
    (
        "on_check5_wm_passed",
        "outcome-neutral.md",
        "10",
        CHECK5_WIKIMEDIA,
        ["passed"],
        {"after": "plant passed "},
    ),
    ("on_check5_os_min", "outcome-neutral.md", "0.9928", CHECK5_OPENSTACK, ["projected_pass_min"]),
    ("on_check5_wm_min", "outcome-neutral.md", "0.9998", CHECK5_WIKIMEDIA, ["projected_pass_min"]),
    (
        "on_check5_qt_code_passed",
        "outcome-neutral.md",
        "9",
        CHECK5_QT_CODE,
        ["passed"],
        {"after": "rule: "},
    ),
    (
        "on_check5_qt_code_min",
        "outcome-neutral.md",
        "0.3535",
        CHECK5_QT_CODE,
        ["projected_pass_min"],
    ),
    (
        "on_check5_qt_half_a_max",
        "outcome-neutral.md",
        "0.0053",
        CHECK5_QT_CODE,
        ["by_run"],
        {"reduce": "max:plant/qt-a/realised_fraction"},
    ),
    (
        "on_check5_wm_half_a_min",
        "outcome-neutral.md",
        "0.0161",
        CHECK5_WIKIMEDIA,
        ["by_run"],
        {"reduce": "min:plant/wikimedia-a/realised_fraction"},
    ),
    (
        "on_check5_wm_half_a_max",
        "outcome-neutral.md",
        "0.0320",
        CHECK5_WIKIMEDIA,
        ["by_run"],
        {"reduce": "max:plant/wikimedia-a/realised_fraction"},
    ),
    (
        "pr_check5_qt_code_passed",
        "protocol.md",
        "9",
        CHECK5_QT_CODE,
        ["passed"],
        {"after": "plant passed "},
    ),
    (
        "on_check5_qt_marker_passed",
        "outcome-neutral.md",
        "10",
        CHECK5_QT_MARKER,
        ["passed"],
        {"after": "rule, "},
    ),
    (
        "rd_check5_os_passed",
        "registered-decisions.md",
        "10",
        CHECK5_OPENSTACK,
        ["passed"],
        {"after": "It passed "},
    ),
    (
        "rd_check5_wm_passed",
        "registered-decisions.md",
        "10",
        CHECK5_WIKIMEDIA,
        ["passed"],
        {"after": "It passed "},
    ),
    (
        "rd_check5_qt_code_passed",
        "registered-decisions.md",
        "9",
        CHECK5_QT_CODE,
        ["passed"],
        {"after": "it passed "},
    ),
    (
        "rd_check5_qt_marker_passed",
        "registered-decisions.md",
        "10",
        CHECK5_QT_MARKER,
        ["passed"],
        {"after": "rule, "},
    ),
    (
        "on_check5_apache_passed",
        "outcome-neutral.md",
        "10",
        CHECK5_APACHE,
        ["passed"],
        {"after": "plant met the rule: "},
    ),
    (
        "on_check5_apache_min",
        "outcome-neutral.md",
        "0.9968",
        CHECK5_APACHE,
        ["projected_pass_min"],
    ),
    (
        "on_check5_net_code_passed",
        "outcome-neutral.md",
        "6",
        CHECK5_NET_CODE,
        ["passed"],
        {"after": "failed it: "},
    ),
    (
        "on_check5_net_code_min",
        "outcome-neutral.md",
        "0.7686",
        CHECK5_NET_CODE,
        ["projected_pass_min"],
    ),
    (
        "on_check5_net_marker_passed",
        "outcome-neutral.md",
        "10",
        CHECK5_NET_MARKER,
        ["passed"],
        {"after": "rule there, "},
    ),
    (
        "on_paired_a_own_closest",
        "outcome-neutral.md",
        "-0.00002",
        PAIRED_APACHE,
        ["by_run", "#partition=5", "halves", "apache-a", "own_over_base_change", "low"],
    ),
    (
        "rd_paired_a_own_closest",
        "registered-decisions.md",
        "-0.00002",
        PAIRED_APACHE,
        ["by_run", "#partition=5", "halves", "apache-a", "own_over_base_change", "low"],
    ),
    (
        "on_marker_net_smallest",
        "outcome-neutral.md",
        "+0.3110",
        CHECK5_NET_MARKER,
        ["by_run"],
        {"reduce": "min:halves/dotnet-a/estimate"},
    ),
    (
        "on_unplanted_net_largest",
        "outcome-neutral.md",
        "+0.0245",
        PAIRED_NET,
        ["by_half", "dotnet-a", "unplanted_max"],
    ),
    (
        "rd_marker_net_smallest",
        "registered-decisions.md",
        "+0.3110",
        CHECK5_NET_MARKER,
        ["by_run"],
        {"reduce": "min:halves/dotnet-a/estimate"},
    ),
    (
        "rd_unplanted_net_largest",
        "registered-decisions.md",
        "+0.0245",
        PAIRED_NET,
        ["by_half", "dotnet-a", "unplanted_max"],
    ),
    (
        "on_paired_b_rewritten_min",
        "outcome-neutral.md",
        "1,382",
        PAIRED_APACHE,
        ["by_half", "apache-b", "rewritten_min"],
        {"after": "rewrote many examples ("},
    ),
    (
        "on_paired_b_rewritten_max",
        "outcome-neutral.md",
        "1,867",
        PAIRED_APACHE,
        ["by_half", "apache-b", "rewritten_max"],
        {"after": "(1,382 to "},
    ),
    (
        "on_paired_net_b_rewritten_min",
        "outcome-neutral.md",
        "339",
        PAIRED_NET,
        ["by_half", "dotnet-b", "rewritten_min"],
        {"after": "1,867 on Apache, "},
    ),
    (
        "on_paired_net_b_rewritten_max",
        "outcome-neutral.md",
        "558",
        PAIRED_NET,
        ["by_half", "dotnet-b", "rewritten_max"],
        {"after": "339 to "},
    ),
    (
        "on_paired_b_own",
        "outcome-neutral.md",
        "10",
        PAIRED_APACHE,
        ["by_half", "apache-b", "own_over_base_change_above_zero"],
        {"after": "gained against the base model in "},
    ),
    (
        "on_paired_net_b_own",
        "outcome-neutral.md",
        "10",
        PAIRED_NET,
        ["by_half", "dotnet-b", "own_over_base_change_above_zero"],
        {"after": "against the base model in 10 of 10 runs on Apache and "},
    ),
    (
        "on_paired_a_rewritten_min",
        "outcome-neutral.md",
        "90",
        PAIRED_APACHE,
        ["by_half", "apache-a", "rewritten_min"],
        {"after": "rewrote few or none ("},
    ),
    (
        "on_paired_a_rewritten_max",
        "outcome-neutral.md",
        "491",
        PAIRED_APACHE,
        ["by_half", "apache-a", "rewritten_max"],
        {"after": "(90 to "},
    ),
    (
        "on_paired_net_a_rewritten_min",
        "outcome-neutral.md",
        "0",
        PAIRED_NET,
        ["by_half", "dotnet-a", "rewritten_min"],
        {"after": "491 on Apache, "},
    ),
    (
        "on_paired_net_a_rewritten_max",
        "outcome-neutral.md",
        "11",
        PAIRED_NET,
        ["by_half", "dotnet-a", "rewritten_max"],
        {"after": "491 on Apache, 0 to "},
    ),
    (
        "on_paired_a_sibling",
        "outcome-neutral.md",
        "8",
        PAIRED_APACHE,
        ["by_half", "apache-a", "sibling_over_base_change_below_zero"],
        {"after": "lost against the base model on half a in "},
    ),
    (
        "on_paired_net_a_sibling",
        "outcome-neutral.md",
        "10",
        PAIRED_NET,
        ["by_half", "dotnet-a", "sibling_over_base_change_below_zero"],
        {"after": "on half a in 8 of 10 runs on Apache and "},
    ),
    (
        "on_paired_a_own_up",
        "outcome-neutral.md",
        "2",
        PAIRED_APACHE,
        ["by_half", "apache-a", "own_over_base_change_above_zero"],
        {"after": "adapter gained there in "},
    ),
    (
        "on_paired_a_own_down",
        "outcome-neutral.md",
        "3",
        PAIRED_APACHE,
        ["by_half", "apache-a", "own_over_base_change_below_zero"],
        {"after": "runs and lost in "},
    ),
    (
        "on_paired_net_a_own_up",
        "outcome-neutral.md",
        "0",
        PAIRED_NET,
        ["by_half", "dotnet-a", "own_over_base_change_above_zero"],
        {"after": "and gained in "},
    ),
    (
        "on_paired_a_on_rewritten",
        "outcome-neutral.md",
        "8",
        PAIRED_APACHE,
        ["by_half", "apache-a", "own_over_base_change_on_rescored_above_zero"],
        {"after": "half a, it gained in "},
    ),
    (
        "on_paired_a_on_rewritten_read",
        "outcome-neutral.md",
        "8",
        PAIRED_APACHE,
        ["by_half", "apache-a", "on_rescored_read"],
        {"after": "it gained in 8 of the "},
    ),
    (
        "pr_check5_net_code_passed",
        "protocol.md",
        "6",
        CHECK5_NET_CODE,
        ["passed"],
        {"after": "plant passed 9 and "},
    ),
    (
        "rd_check5_apache_passed",
        "registered-decisions.md",
        "10",
        CHECK5_APACHE,
        ["passed"],
        {"after": "Apache passed on δ's plant, "},
    ),
    (
        "rd_check5_net_code_passed",
        "registered-decisions.md",
        "6",
        CHECK5_NET_CODE,
        ["passed"],
        {"after": ".NET passed "},
    ),
    (
        "rd_check5_net_marker_passed",
        "registered-decisions.md",
        "10",
        CHECK5_NET_MARKER,
        ["passed"],
        {"after": "end-of-line marker and passed "},
    ),
    (
        "on_marker_a",
        "outcome-neutral.md",
        "+0.310",
        MARKER_1,
        ["verdict", "binding", "a", "estimate"],
    ),
    (
        "on_marker_b",
        "outcome-neutral.md",
        "+0.316",
        MARKER_1,
        ["verdict", "binding", "b", "estimate"],
    ),
    (
        "on_marker_verdict",
        "outcome-neutral.md",
        "pass",
        MARKER_1,
        ["verdict", "verdict"],
        {"text": True, "code": True},
    ),
    (
        "on_partition_fp_low",
        "outcome-neutral.md",
        "0.00725",
        PARTITION_SENSITIVITY,
        ["by_target"],
        {"reduce": "min:null_false_positive/0.975"},
    ),
    (
        "on_partition_fp_high",
        "outcome-neutral.md",
        "0.01125",
        PARTITION_SENSITIVITY,
        ["by_target"],
        {"reduce": "max:null_false_positive/0.975"},
    ),
    (
        "on_partition_fp_nominal",
        "outcome-neutral.md",
        "0.0125",
        PARTITION_SENSITIVITY,
        ["levels", "0"],
        {"reduce": "one_sided"},
    ),
    (
        "on_partition_fp_low_wm",
        "outcome-neutral.md",
        "0.0035",
        PARTITION_SENSITIVITY_WM,
        ["by_target"],
        {"reduce": "min:null_false_positive/0.975"},
    ),
    (
        "on_partition_fp_high_wm",
        "outcome-neutral.md",
        "0.01325",
        PARTITION_SENSITIVITY_WM,
        ["by_target"],
        {"reduce": "max:null_false_positive/0.975"},
    ),
]


# Claim resolution.


def step(data: Any, part: str) -> Any:
    """One path element: a key, a list index, or `#field=value[,field=value]` selecting a row.

    Several conditions because a coverage cell is identified by its seed count and its seed
    effect together, and either alone matches four rows.
    """
    if part.startswith("#"):
        wanted = dict(condition.split("=", 1) for condition in part[1:].split(","))
        matches = [row for row in data if all(str(row.get(k)) == v for k, v in wanted.items())]
        if len(matches) != 1:
            raise KeyError(f"{len(matches)} rows match {wanted}; a claim needs exactly one")
        return matches[0]
    if isinstance(data, list):
        return data[int(part)]
    if part not in data:
        raise KeyError(part)
    return data[part]


def resolve(artifact: str, path: list[str], options: dict[str, Any]) -> tuple[Any, str | None]:
    """The artifact's value at `path`, or None and the reason it did not resolve."""
    path = [str(part) for part in path]
    file = ROOT / artifact
    if not file.exists():
        return None, f"artifact missing: {artifact}"
    data = json.loads(file.read_text())
    for part in path:
        try:
            data = step(data, part)
        except (KeyError, IndexError, TypeError) as error:
            return None, f"{'.'.join(path)} does not resolve in {artifact} ({error})"

    if options.get("text"):
        if not isinstance(data, str):
            return None, f"{'.'.join(path)} in {artifact} is {type(data).__name__}, not text"
        return data, None

    reduce = options.get("reduce")
    if reduce and reduce.split(":", 1)[0] in ("min", "max"):
        # A range quoted over several entries (spread points, say), checked against its true
        # extremes so that a regenerated artifact moving the extreme cannot pass unnoticed.
        kind, _, sub = reduce.partition(":")
        where = f"{'.'.join(path)} in {artifact}"
        if not isinstance(data, (dict, list)):
            return None, f"{where} is {type(data).__name__}, not entries to reduce"
        values = []
        for entry in data.values() if isinstance(data, dict) else data:
            try:
                for part in sub.split("/"):
                    entry = step(entry, part)
            except (KeyError, IndexError, TypeError, ValueError) as error:
                return None, f"{sub} does not resolve under {where} ({error})"
            # NaN would be skipped by min and max unless it came first.
            if isinstance(entry, bool) or not isinstance(entry, (int, float)) or entry != entry:
                return None, f"{sub} under {where} is {entry!r}, not a number"
            values.append(entry)
        if not values:
            return None, f"{where} has no entries to reduce"
        data = min(values) if kind == "min" else max(values)
    elif reduce == "sum":
        # A window count table quoted as its total.
        data = sum(data.values())
    elif reduce and reduce.startswith("add:"):
        # A two-sided rate is stored as its two tails, and the page quotes the sum.
        fields = reduce.split(":", 1)[1].split("+")
        try:
            data = sum(data[field] for field in fields)
        except (KeyError, TypeError) as error:
            return None, f"{'.'.join(path)} in {artifact} cannot add {fields} ({error})"
    elif reduce == "one_sided":
        # A two-sided confidence level quoted as its one-sided nominal rate, (1 - level) / 2.
        if isinstance(data, bool) or not isinstance(data, (int, float)) or not 0 < data < 1:
            return None, f"{'.'.join(path)} in {artifact} is {data!r}, not a confidence level"
        data = (1 - data) / 2
    elif reduce:
        return None, f"unknown reduce {reduce!r} for {'.'.join(path)} in {artifact}"
    # bool is an int in Python, and a serialization regression writing true where a bound
    # belongs would otherwise verify as 0.0 against a "+0.0000" literal.
    if isinstance(data, bool) or not isinstance(data, (int, float)):
        return None, f"{'.'.join(path)} in {artifact} is {type(data).__name__}, not a number"
    return data * options.get("scale", 1), None


def occurrences(text: str, literal: str, after: str = "") -> int:
    """How many times the literal appears in the page as a whole number, not a substring.

    A plain `in` test passes when the literal is a fragment of another number: "0.0" occurs
    inside 0.075 and 0.003, so the leakage claim it guards could not fail. The count is
    returned rather than a boolean because a figure quoted twice can drift in one copy only,
    which leaves the page inconsistent with itself while every claim still resolves.
    """
    # An unsigned literal must not match a signed number either: 0.000 occurs on its own as
    # the measured seed effect and again as +0.000, a bound of a different interval.
    before = r"(?<![0-9.,])" if literal[0] in "+-" else r"(?<![0-9.,+-])"
    # The literal must not match the whole-number part of a decimal either: 10 inside 10.33. A
    # sentence's closing period, with no digit after it, still ends the number.
    pattern = re.escape(after) + before + re.escape(literal) + r"(?![0-9]|[.,][0-9])"
    return len(re.findall(pattern, text))


def rounds_to(value: float, literal: str) -> bool:
    """The artifact's value, rounded to the literal's precision, is the literal."""
    text = re.sub(r"[+,%]", "", literal)
    decimals = len(text.partition(".")[2])
    return f"{value:.{decimals}f}" == f"{float(text):.{decimals}f}"


def tree_is_dirty() -> bool:
    """Whether the artifacts have uncommitted work, which makes a check unverifiable."""
    try:
        dirty = subprocess.run(
            ["git", "-C", str(ROOT), "status", "--porcelain", "--", "datasets"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return False
    return bool(dirty.strip())


def check_claims() -> tuple[list[str], list[str], list[str]]:
    """Every claim, split into verified, drifted and unbacked."""
    verified, drifted, unbacked = [], [], []
    for claim in CLAIMS:
        cid, page, literal, artifact, path = claim[:5]
        options = claim[5] if len(claim) > 5 else {}
        file = DOCS / page
        if not file.exists():
            unbacked.append(f"{cid}: docs/{page} does not exist")
            continue
        found = occurrences(
            file.read_text(),
            f"`{literal}`" if options.get("code") else literal,
            options.get("after", ""),
        )
        expected = options.get("occurrences", 1)
        if found != expected:
            drifted.append(
                f"{cid}: docs/{page} holds {literal} {found} time(s), not {expected}; "
                "a copy moved, or the claim's count is stale"
            )
            continue
        value, error = resolve(artifact, path, options)
        if error:
            unbacked.append(f"{cid}: {error}")
        elif options.get("text"):
            if value != literal:
                drifted.append(f"{cid}: docs/{page} says {literal}, {artifact} says {value}")
            else:
                verified.append(cid)
        elif options.get("exact") and value != float(re.sub(r"[+,%]", "", literal)):
            drifted.append(
                f"{cid}: docs/{page} says {literal} and the claim is exact, "
                f"{artifact} says {value!r}"
            )
        elif not rounds_to(value, literal):
            drifted.append(f"{cid}: docs/{page} says {literal}, {artifact} says {value:.6g}")
        else:
            verified.append(cid)
    return verified, drifted, unbacked


#: Pages this harvest does not assert. The research log is the dated record and quotes
#: superseded and withdrawn readings on purpose, so a figure there that no current artifact
#: reproduces is the log working rather than drift. The artifact index carries no figures.
UNASSERTED = {"research-log.md", INDEX_PAGE.name}


def unclaimed() -> list[str]:
    """Figures on the authored pages that no claim asserts.

    The docstring above promises the site's numbers are checked, and a claim table can only
    promise that for the rows it holds. This makes the gap visible instead.
    """
    claimed = {(claim[1], claim[2]) for claim in CLAIMS}
    found = []
    for page in sorted(p.name for p in DOCS.glob("*.md") if p.name not in UNASSERTED):
        text = (DOCS / page).read_text()
        # A match starts where a number starts, and is not an arXiv identifier, which is a citation.
        for match in re.finditer(r"(?<![\d.])(?<!arXiv:)[+-]?\d+\.\d{3,}\b", text):
            literal = match.group()
            if (page, literal) in claimed:
                continue
            # Signed and unsigned copies of one figure on the same page: a claim on another page
            # says nothing about this one.
            if any(
                where == page and literal.lstrip("+-") == other.lstrip("+-")
                for where, other in claimed
            ):
                continue
            found.append(f"{page}: {literal}")
    return found


# The artifact index, derived from what the scripts declare they write.


def _stem_to_glob(stem: str) -> str:
    return f"{stem}*"


def _shell_globs(raw: str, job: str) -> list[str]:
    """A `claim_result` path as globs, one per value of the variables the job enumerates.

    A variable the job documents as `VAR=a|b` has two known values and both are expanded,
    which keeps `rq1-$MODE$RESULT_SUFFIX.json` from also matching a post-processing output
    named `rq1-` something. A variable with only a default, or none, stays a wildcard: the
    default is one value of many, and narrowing to it would orphan every other run.
    """
    name = raw.rsplit("/", 1)[-1]
    enumerated = {
        var: values.split("|")
        for var, values in re.findall(r"^#\s*(\w+)=([\w.\-]+(?:\|[\w.\-]+)+)", job, re.M)
    }
    globs = [name]
    for var, values in enumerated.items():
        globs = [g.replace(f"${var}", value) for g in globs for value in values]
    return sorted({re.sub(r"\*+", "*", re.sub(r"\$\{[^}]*\}|\$\w+", "*", g)) for g in globs})


#: Where a declaration came from. A pairing read out of the research log is prose and can
#: name a script that only *reads* an artifact, so it never outranks one read out of code.
FROM_CODE = 1
FROM_LOG = 0


def declared_outputs() -> list[tuple[str, str, int, int]]:
    """(glob, writing script, tier, specificity) for every result a script declares it writes.

    Five sources, in the order a reader would check them:

    1. `claim_result` in the job scripts, which is where every cluster result is named.
    2. the `--out` path in a CPU script's own usage example.
    3. the `--out` argparse default, which on a job script's own run is a bare filename.
    4. a module-level `RESULTS = Path("datasets/results/...")`.
    5. the script's own name, kebab-cased, which is this repository's naming convention
       and is what attributes the tagged variants of a run.

    Then the research log, for the measurements whose producer the code does not name. It
    is the dated record and it states those pairings on one line; reading them from there
    beats hand-listing them here, and the tier keeps prose below code.

    Specificity is the glob's literal length, so `separability-over-time*` wins over
    `separability*` for a file both match.
    """
    declared: list[tuple[str, str, int]] = []

    for job in sorted(SCRIPTS.glob("*.sbatch")):
        text = job.read_text()
        writers = re.findall(r"python (scripts/\w+\.py)", text)
        writer = writers[0] if writers else f"scripts/{job.name}"
        for match in re.finditer(r'^\s*claim_result [A-Z_]+ "([^"]+)"', text, re.M):
            for glob in _shell_globs(match.group(1), text):
                declared.append((glob, writer, FROM_CODE))

    for script in sorted(SCRIPTS.glob("*.py")):
        text = script.read_text()
        name = f"scripts/{script.name}"
        for match in re.finditer(rf"--(?:out|summary)[ =]+{RESULTS}/([\w.\-]+)\.\w+", text):
            declared.append((_stem_to_glob(match.group(1)), name, FROM_CODE))
        for match in re.finditer(r'"--out".*default=Path\("([\w.\-]+)\.\w+"\)', text):
            declared.append((_stem_to_glob(match.group(1)), name, FROM_CODE))
        for match in re.finditer(rf'^RESULTS = Path\("{RESULTS}/([\w.\-]+)\.\w+"\)', text, re.M):
            declared.append((_stem_to_glob(match.group(1)), name, FROM_CODE))
        declared.append((_stem_to_glob(script.stem.replace("_", "-")), name, FROM_CODE))

    declared += _log_pairs({f"scripts/{path.name}" for path in SCRIPTS.glob("*.py")})

    return [(glob, writer, tier, len(glob.replace("*", ""))) for glob, writer, tier in declared]


def _log_pairs(scripts: set[str]) -> list[tuple[str, str, int]]:
    """Artifact/script pairings stated in one dated entry of the research log.

    A handful of measurements are post-processing steps whose output name the code never
    spells: `crossed_reread` writes one file per inference precision and the precision sits
    in the middle of the name, where no prefix taken from the script can reach it. The log
    is the dated record and names both in the same entry, so the pairing is read rather
    than hand-listed.

    Scoped to the entry's opening paragraph, which is where an entry states what it
    measured and with what. Later paragraphs discuss inputs, and a pairing taken from one
    would name a reader as the writer. An entry naming two scripts cannot say which of them
    wrote the file and is skipped.
    """
    log = DOCS / "research-log.md"
    if not log.exists():
        return []
    pairs: list[tuple[str, str, int]] = []
    stems = {name.removeprefix("scripts/").removesuffix(".py"): name for name in scripts}
    for entry in re.split(r"^### ", log.read_text(), flags=re.M)[1:]:
        opening = entry.split("\n\n", 2)[:2]
        head = "\n\n".join(opening)
        named = {
            stems[stem]
            for stem in re.findall(r"`(?:scripts/)?(\w+)(?:\.py)?`", head)
            if stem in stems
        }
        if len(named) != 1:
            continue
        writer = named.pop()
        for artifact in re.findall(rf"{RESULTS}/([\w.\-]+)\.\w+", head):
            pairs.append((_stem_to_glob(artifact), writer, FROM_LOG))
    return pairs


def _summary(script: str) -> str:
    """The first line of the writing script's module docstring."""
    path = ROOT / script
    if not path.exists():
        return "no docstring: the script is gone"
    if path.suffix == ".py":
        doc = ast.get_docstring(ast.parse(path.read_text())) or ""
        return doc.strip().splitlines()[0] if doc.strip() else "no module docstring"
    # A job script's first comment paragraph after the #SBATCH block.
    for line in path.read_text().splitlines():
        if line.startswith("# ") and "SBATCH" not in line:
            return line[2:].strip()
    return "no leading comment"


def tracked_results() -> list[str]:
    """Files under datasets/results that are committed or about to be (untracked and not
    ignored), so `make docs-index` lists a new artifact before it is staged, not only after."""
    out = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard", RESULTS],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return sorted(path.rsplit("/", 1)[-1] for path in out if "/" not in path[len(RESULTS) + 1 :])


def attribute() -> tuple[dict[str, list[str]], list[str]]:
    """Every committed artifact under its writing script, and the ones nothing claims."""
    declared = declared_outputs()
    by_writer: dict[str, list[str]] = {}
    orphans: list[str] = []
    for name in tracked_results():
        # A declaration naming this artifact's whole stem beats every prefix, whatever its
        # source: a job script's `rq1-$MODE$RESULT_SUFFIX.json` reduces to `rq1-*`, which
        # also matches post-processing output it did not write, and a name that concatenates the
        # variable's value and the run tag cannot be split back into them.
        # Below that, code outranks prose, and a longer prefix outranks a shorter one.
        stem = name.rsplit(".", 1)[0]
        hits = [
            (glob == _stem_to_glob(stem), tier, spec, writer)
            for glob, writer, tier, spec in declared
            if fnmatch.fnmatch(name, glob)
        ]
        if not hits:
            orphans.append(name)
            continue
        by_writer.setdefault(max(hits)[3], []).append(name)
    return by_writer, orphans


def render_index() -> str:
    """docs/artifacts.md, as the scripts and the committed artifacts describe it."""
    by_writer, orphans = attribute()
    total = sum(len(names) for names in by_writer.values())
    lines = [
        "# Artifact index",
        "",
        "Every measurement this study rests on is a committed file under",
        "`datasets/results/`, and every one of them was written by a script in this",
        f"repository. This page is generated from those scripts: {total} artifacts under",
        f"{len(by_writer)} writers, grouped by the script that wrote them, each described by",
        "that script's own summary line. Run `make docs-index` to rebuild it, and the test",
        "suite fails if it is stale.",
        "",
        "A run that varies a knob names its output after the knob, so the variants of one",
        "measurement sit together: a cluster suffix keeps an off-TIGRIS run from overwriting",
        "a GH200 result, and `RUN_TAG`, `SEEDS`, `TRAIN_SIZE` and `CLIENT_SIZE` name a run",
        "that is a different study rather than a repeat of the same one.",
        "",
    ]
    for writer in sorted(by_writer):
        names = sorted(by_writer[writer])
        lines += [
            f"## `{writer}`",
            "",
            _summary(writer),
            "",
            "| artifact |",
            "|---|",
        ]
        # One per row: a run-tagged name is long and never breaks, so two to a row
        # would scroll the table sideways.
        lines += [f"| `{name}` |" for name in names]
        lines.append("")
    if orphans:
        lines += [
            "## Written by no script this page can find",
            "",
            "These are committed artifacts that no `claim_result`, no `--out` example and no",
            "script name accounts for. Each is a measurement whose producer has to be read out",
            "of the research log rather than out of the code.",
            "",
        ]
        lines += [f"- `{name}`" for name in orphans]
        lines.append("")
    return "\n".join(lines)


# Entry point.


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit non-zero on any defect")
    parser.add_argument("--index", action="store_true", help="rewrite docs/artifacts.md")
    parser.add_argument("--scan", action="store_true", help="list figures no claim asserts")
    args = parser.parse_args()

    if args.scan:
        for line in unclaimed():
            print(f"  UNCLAIMED {line}")
        return

    if args.index:
        INDEX_PAGE.write_text(render_index())
        print(f"wrote {INDEX_PAGE.relative_to(ROOT)}")
        return

    if args.check and tree_is_dirty():
        print("datasets/ has uncommitted work; these numbers describe no commit", file=sys.stderr)
        sys.exit(2)

    verified, drifted, unbacked = check_claims()
    stale_index = INDEX_PAGE.exists() and INDEX_PAGE.read_text() != render_index()
    for line in drifted:
        print(f"  DRIFT    {line}", file=sys.stderr)
    for line in unbacked:
        print(f"  UNBACKED {line}", file=sys.stderr)
    if stale_index:
        print(f"  STALE    {INDEX_PAGE.relative_to(ROOT)}; run `make docs-index`", file=sys.stderr)
    print(f"\n{len(verified)} verified, {len(drifted)} drifted, {len(unbacked)} unbacked")
    # Unbacked fails the gate but not the report: a number nothing resolves is the state
    # this harvest exists to make visible, and under --check it is a defect like any other.
    sys.exit(1 if drifted or stale_index or (args.check and unbacked) else 0)


if __name__ == "__main__":
    main()
