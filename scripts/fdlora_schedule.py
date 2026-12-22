"""FDLoRA (Lu et al., arXiv:2406.07925): a global module seeded from the average of the
personalized ones and periodically overwriting them, the sibling of `dual_adapter_updates.py`
in the adapter-instance cut. Registered reading of Algorithm 1 is in `docs/research-log.md`,
2026-09-21 ("Registered before computing: how we read FDLoRA's algorithm, and the step it does
not account for").

Stage 1 (Algorithm 1, lines 1-6): every client trains its own personalized module from the shared
initialization, independently. Stage 2 (lines 7-19): the personalized modules of every client,
across every source, average once into the global module's round-0 seed -- the one round the
paper's own prose never mentions leaves the client -- and each client then runs `--inner-steps`
(K) of InnerOpt on its own copy of the global module every round, with the personalized module
overwritten by that copy on a sync round (`sphragis.experiment.fdlora.should_sync`,
H = `--sync-period`). The average is over all N clients the paper's Algorithm 1 describes, not
per source: `sources` in this repository name separate simulated federations for the attack
scripts that read this output, but the one cross-client mixing event this reading finds is the
paper's own, over everyone the server sees.

What is saved per client: the global module (what the server receives every round, saved once
after the last), the personalized module beside it under `-local` -- the half the design
withholds, mirroring `dual_adapter_updates.py` -- and the round-0 personalized module under
`-p0`, the transmission this reading finds and the paper does not name. `-local` is read as of
the client's most recent sync (or its Stage 1 value, if `--sync-period` never fired): under the
registered reading it therefore equals a past transmission rather than a tensor that never left
the client, and which one is recorded in the output's `local_equals`. When the final round is
itself a sync round, `-local` equals the transmitted global by construction, which is a
legitimate reading only at the deliberate `--sync-period 1` (synchronous) endpoint, so any other
configuration where `rounds` is a multiple of `sync_period` is refused unless `--allow-final-sync`
says the collision is intended.

This script does not simulate the server's own per-round outer aggregation of the global module
(Algorithm 1, lines 17-18: Nesterov momentum over every client's change, applied once a round).
After the round-0 average, each client instead continues training its own copy of the global
module independently for the rest of Stage 2, the same simplification `dual_adapter_updates.py`
already makes for FedDPA. This is an upper bound confounded by training length rather than a safe
approximation: the saved global module carries roughly `rounds * inner_steps` continuous epochs
against the paper's own per-client contribution of about `inner_steps` epochs from the shared
seed, so a difference in measured leakage against FedDPA may reflect this length gap rather than
the schedule, and the comparison is not compute-matched until the real outer step is implemented.

Run: uv run --no-sync python scripts/fdlora_schedule.py \
       --sources-file scripts/clients-cpp-rebuilt.txt \
       --corpus-root ~/ajsoftworks/sphragis-data/corpus/clients3 \
       --client-size 128 --rounds 6 --inner-steps 3 --sync-period 5 \
       --adapters ~/ajsoftworks/sphragis-data/adapters/sphragis-adapters-fdlora \
       --out ~/ajsoftworks/sphragis-data/results/client-updates-fdlora.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from peft import get_peft_model_state_dict, set_peft_model_state_dict

from sphragis.corpus.load import training_file_rows
from sphragis.experiment.clients import partition
from sphragis.experiment.dual_adapter import (
    GLOBAL,
    LOCAL,
    check_label_collisions,
    client_label,
    save_adapter,
    sources,
)
from sphragis.experiment.fdlora import (
    local_provenance,
    round0_seed,
    should_sync,
    validate_schedule,
    with_inner_steps,
)
from sphragis.experiment.model import (
    LORA,
    MODEL_ID,
    TRAINING,
    _require_tokenizer,
    attach_adapter,
    run_provenance,
    train_adapter,
)
from sphragis.experiment.runner import build_prompt
from sphragis.experiment.training import build_supervised

parser = argparse.ArgumentParser()
parser.add_argument("--source", action="append", default=[], metavar="ORG:CONTENT/PROJECT=PATH")
parser.add_argument("--sources-file", type=Path)
parser.add_argument("--corpus-root", type=Path, default=Path())
parser.add_argument("--client-size", type=int, default=64)
parser.add_argument("--clients", type=int, default=8, help="at most this many per source")
parser.add_argument("--max-per-change", type=int)
parser.add_argument("--seed", type=int, default=1, help="the shared initialization")
parser.add_argument("--packing-seed", type=int)
parser.add_argument(
    "--legacy-corpus",
    action="store_true",
    help="read corpus files not cut under the current label rules, to reproduce an earlier "
    "result; recorded in the output",
)
parser.add_argument("--rounds", type=int, default=6, help="T: the outer communication rounds")
parser.add_argument(
    "--inner-steps",
    type=int,
    default=3,
    help="K: InnerOpt passes the global module takes a round (paper default 3)",
)
parser.add_argument(
    "--sync-period",
    type=int,
    default=5,
    help="H: the personalized module is overwritten every this many rounds",
)
parser.add_argument(
    "--allow-final-sync",
    action="store_true",
    help="permit rounds % sync_period == 0, where the saved -local equals the transmitted "
    "global by construction; intended only for the synchronous sync-period=1 endpoint",
)
parser.add_argument("--adapters", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--model-id", default=MODEL_ID)
parser.add_argument("--device", default="cuda:0", help="cpu exercises the schedule without a GPU")
parser.add_argument("--dry-run", action="store_true", help="partition only, no model")


def _clone(state: dict) -> dict:
    return {k: v.detach().clone() for k, v in state.items()}


def main() -> None:
    args = parser.parse_args()
    validate_schedule(
        args.rounds, args.inner_steps, args.sync_period, allow_final_sync=args.allow_final_sync
    )
    tok = _require_tokenizer(args.model_id)

    plan: dict[str, list[list[dict]]] = {}
    items: dict[str, dict] = {}
    for spec in sources(args):
        name, _, path = spec.partition("=")
        rows = training_file_rows(args.corpus_root / path, legacy=args.legacy_corpus)
        usable = []
        for row in rows:
            try:
                items[row["id"]] = build_supervised(
                    tok, row, prompt_builder=build_prompt, max_length=TRAINING["max_seq_length"]
                )
            except ValueError:
                continue
            usable.append(row)
        plan[name] = partition(
            usable,
            size=args.client_size,
            seed=args.seed if args.packing_seed is None else args.packing_seed,
            limit=args.clients,
            max_per_change=args.max_per_change,
        )
        print(f"{name}: {len(rows)} examples -> {len(plan[name])} clients", flush=True)
    if any(not clients for clients in plan.values()):
        raise SystemExit("a source yields no full client at this size")
    check_label_collisions(plan)
    if args.dry_run:
        print("DRY RUN: partition only, no model loaded")
        return

    # One flat list of every client across every source. Algorithm 1's round-0 average (line 7)
    # is over all N clients the server sees, not per source: `sources` here name separate
    # simulated federations for the attack scripts that read this output, and the schedule must
    # not silently re-scope the one cross-client mixing event this reading exists to measure.
    clients_flat: list[tuple[str, str, list[dict]]] = [
        (source, client_label(source, index), client)
        for source, clients in plan.items()
        for index, client in enumerate(clients)
    ]

    model, _ = attach_adapter(args.model_id, args.seed, device=args.device)
    model.add_adapter(GLOBAL, LORA)
    model.add_adapter(LOCAL, LORA)
    # Every client's Stage 1 starts from this same draw. GLOBAL has no initial of its own to
    # preserve: Stage 1 never trains it (no gradient reaches an inactive adapter, so the
    # optimiser step is a no-op on it regardless), and Stage 2 overwrites it with theta_s0 before
    # any client's first round.
    initial_local = _clone(get_peft_model_state_dict(model, adapter_name=LOCAL))

    # Stage 1 (Algorithm 1, lines 1-6): every client's own personalized module, independently,
    # from the shared initialization.
    personalized: dict[str, dict] = {}
    stage1_losses: dict[str, list[float]] = {}
    for _source, label, client in clients_flat:
        set_peft_model_state_dict(model, initial_local, adapter_name=LOCAL)
        model.set_adapter(LOCAL)
        batch = [items[r["id"]] for r in client]
        report = train_adapter(model, batch, pad_token_id=tok.pad_token_id, seed=args.seed)
        if report.skipped_steps or report.skipped_micro_batches:
            raise SystemExit(f"{label}: stage 1 skipped a step")
        personalized[label] = _clone(get_peft_model_state_dict(model, adapter_name=LOCAL))
        stage1_losses[label] = report.losses

    # Algorithm 1, line 7: theta_s(0) <- average of every client's personalized module, over all
    # N clients regardless of source. Our reading: this is the one round that leaves every
    # client, uncounted by the paper's own "remains uninvolved in the federated learning
    # process".
    theta_s0 = round0_seed(personalized)
    for _source, label, _client in clients_flat:
        set_peft_model_state_dict(model, personalized[label], adapter_name=LOCAL)
        save_adapter(model, LOCAL, args.adapters / f"{label}-p0")

    # Stage 2 (Algorithm 1, lines 8-19): each client's own copy of the global module, K inner
    # steps a round, synced into the personalized module on a sync round.
    reports: dict[str, dict] = {}
    for source, label, client in clients_flat:
        set_peft_model_state_dict(model, theta_s0, adapter_name=GLOBAL)
        set_peft_model_state_dict(model, personalized[label], adapter_name=LOCAL)
        model.set_adapter(GLOBAL)
        batch = [items[r["id"]] for r in client]
        losses: list[float] = []
        for round_index in range(args.rounds):
            report = train_adapter(
                model,
                batch,
                pad_token_id=tok.pad_token_id,
                seed=args.seed,
                budget=with_inner_steps(TRAINING, args.inner_steps),
            )
            if report.skipped_steps or report.skipped_micro_batches:
                raise SystemExit(f"{label}: round {round_index} skipped a step")
            losses.extend(report.losses)
            if should_sync(round_index, args.sync_period):
                # Algorithm 1, line 14: theta_p(i) <- theta_s(i)(t).
                set_peft_model_state_dict(
                    model,
                    get_peft_model_state_dict(model, adapter_name=GLOBAL),
                    adapter_name=LOCAL,
                )

        save_adapter(model, GLOBAL, args.adapters / label)
        save_adapter(model, LOCAL, args.adapters / f"{label}-local")
        reports[label] = {
            "source": source,
            "examples": len(batch),
            "changes": len({r["change_id"] for r in client}),
            "ids": [r["id"] for r in client],
            "stage1_first_loss": stage1_losses[label][0],
            "stage1_last_loss": stage1_losses[label][-1],
            "global_first_loss": losses[0],
            "global_last_loss": losses[-1],
        }
        print(
            f"{label}: stage1 {stage1_losses[label][0]:.3f} -> {stage1_losses[label][-1]:.3f}, "
            f"global {losses[0]:.3f} -> {losses[-1]:.3f}",
            flush=True,
        )

    args.out.write_text(
        json.dumps(
            {
                "model_id": args.model_id,
                "rounds": args.rounds,
                "inner_steps": args.inner_steps,
                "sync_period": args.sync_period,
                "allow_final_sync": args.allow_final_sync,
                "transmitted": GLOBAL,
                "withheld": LOCAL,
                "local_equals": local_provenance(args.rounds, args.sync_period),
                "withheld_round0": "p0",
                "corpus_root": str(args.corpus_root),
                "legacy_corpus": args.legacy_corpus,
                "sources": sorted(sources(args)),
                "client_size": args.client_size,
                "max_per_change": args.max_per_change or max(1, args.client_size // 4),
                "seed": args.seed,
                "packing_seed": args.seed if args.packing_seed is None else args.packing_seed,
                "device": args.device,
                "clients": reports,
                "provenance": run_provenance(),
            },
            indent=2,
        )
    )
    print(f"wrote {args.out}")
    print("FDLORA_SCHEDULE_OK")


if __name__ == "__main__":
    main()
