#!/usr/bin/env python3
"""MindSpec RSI (Recursive Self-Improvement) closed-loop CLI runner.

Examples
--------
Verify a candidate against experimental 1H NMR shifts:
    python scripts/run_rsi_loop.py --mode verify \
        --smiles "CC(=O)Oc1ccccc1C(=O)O" \
        --target-1h "2.30, 7.17, 7.26, 7.33, 7.97, 12.83" \
        --target-protons 8

Export verified SFT & DPO preference datasets from online logs:
    python scripts/run_rsi_loop.py --mode export \
        --log .runtime/rsi-trajectories.jsonl \
        --output .runtime/rsi-export
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from openmolspec.rsi import RSITrajectoryStore, verify_closed_loop


def main() -> int:
    parser = argparse.ArgumentParser(description="MindSpec RSI closed-loop verifier and dataset exporter")
    parser.add_argument("--mode", choices=["verify", "export", "summary"], default="verify")
    parser.add_argument("--smiles", default="")
    parser.add_argument("--target-1h", default=None)
    parser.add_argument("--target-13c", default=None)
    parser.add_argument("--target-formula", default=None)
    parser.add_argument("--target-protons", type=float, default=None)
    parser.add_argument("--solvent", default=None)
    parser.add_argument("--db", default=str(ROOT / ".runtime/online-runs.sqlite"))
    parser.add_argument("--log", default=str(ROOT / ".runtime/rsi-trajectories.jsonl"))
    parser.add_argument("--output", default=str(ROOT / ".runtime/rsi-export"))
    parser.add_argument("--min-reward", type=float, default=0.78)
    args = parser.parse_args()

    store = RSITrajectoryStore(db_path=args.db, log_path=args.log)

    if args.mode == "verify":
        if not args.smiles:
            parser.error("--smiles is required in --mode verify")
        result = verify_closed_loop(
            args.smiles,
            target_1h=args.target_1h,
            target_13c=args.target_13c,
            target_formula=args.target_formula,
            target_protons=args.target_protons,
            solvent=args.solvent,
        )
        store.record(
            {
                "source": "cli",
                "target_key": args.target_formula or args.smiles,
                "target_1h": args.target_1h,
                "target_13c": args.target_13c,
                **{k: v for k, v in result.items() if k not in ("predicted_1h", "predicted_13c")},
            }
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["passed"] else 1

    if args.mode == "export":
        manifest = store.export_training_sets(args.output, min_reward=args.min_reward)
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
        return 0

    print(json.dumps(store.summary(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
