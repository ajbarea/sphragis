"""Guards in `scripts/rq1_pilot.py` that its CPU tests cannot reach, since it imports torch."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_foreign_arms_are_added_only_to_a_stored_run() -> None:
    """Without --reuse-from the halves would be trained again over the adapters H1 read."""
    pilot = (ROOT / "scripts" / "rq1_pilot.py").read_text()
    guard = pilot.index('raise SystemExit("foreign arms are added to a stored run')
    assert pilot.rfind("if not args.reuse_from:", 0, guard) > pilot.index("if args.foreign_pool:")
    assert guard < pilot.index("matched_foreign_arms(")
    job = (ROOT / "scripts" / "foreign_arms.sbatch").read_text()
    assert '--reuse-from "$STORED"' in job and "--foreign-pool" in job


def test_foreign_arms_train_only_on_the_registered_source_and_pool() -> None:
    """Both checks run before any arm is drawn from the pool."""
    pilot = (ROOT / "scripts" / "rq1_pilot.py").read_text()
    draw = pilot.index("matched_foreign_arms(\n")
    assert pilot.index("registered_pool(args.foreign_source, exploratory=args.exploratory)") < draw
    assert pilot.index("if pool_digest(pool) != registered:") < draw
    job = (ROOT / "scripts" / "foreign_arms.sbatch").read_text()
    assert "1) EXPLORATORY_ARGS=(--exploratory) ;;" in job and '"${EXPLORATORY_ARGS[@]}"' in job


def test_every_script_that_trains_on_a_corpus_file_reads_it_through_the_training_reader() -> None:
    """These train on a whole file, or on what a random holdout leaves of it, so a test-window
    example in one would be trained on; `training_file_rows` refuses it."""
    trainers = {
        "calibration",
        "client_updates",
        "dual_adapter_updates",
        "fdlora_schedule",
        "pilot",
        "preflight_pilot",
        "rq1_pilot",
    }
    sources = {path.stem: path.read_text() for path in (ROOT / "scripts").glob("*.py")}
    assert {name for name, text in sources.items() if "training_file_rows(" in text} == trainers
    readers = {name for name, text in sources.items() if "derived_file_rows(" in text}
    assert readers == {"contamination_battery", "contamination_blind", "prompt_format_probe"}


def test_a_runs_battery_names_the_rank_the_gates_read_a_withdrawal_at() -> None:
    """A battery with no rank withdraws nothing (`decomposition._withdrawals`)."""
    pilot = ast.parse((ROOT / "scripts" / "rq1_pilot.py").read_text())
    batteries = [
        value
        for node in ast.walk(pilot)
        if isinstance(node, ast.Dict)
        for key, value in zip(node.keys, node.values, strict=True)
        if isinstance(key, ast.Constant) and key.value == "outcome_neutral"
    ]
    # The run's own, and the one it writes when the leakage check halts it before training.
    assert len(batteries) == 2
    for battery in batteries:
        assert isinstance(battery, ast.Dict)
        named = {
            k.value: ast.unparse(v)
            for k, v in zip(battery.keys, battery.values, strict=True)
            if isinstance(k, ast.Constant)
        }
        assert named["lora_rank"] == "args.lora_rank"
