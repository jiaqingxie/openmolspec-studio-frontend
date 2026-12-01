"""Tests for MindSpec RSI closed-loop verifier and trajectory store."""
from __future__ import annotations

import json
from pathlib import Path

from openmolspec.rsi import RSITrajectoryStore, verify_closed_loop


def _mock_predictor(task: str, smiles: str, solvent: str | None = None) -> dict:
    if smiles == "CCO":
        return {"records": [{"prediction_ppm": [1.11, 3.08, 3.27], "total_protons": 6, "integrals": [3, 1, 2]}]}
    return {"records": [{"prediction_ppm": [2.30, 7.17, 7.26, 7.33, 7.97, 12.83], "total_protons": 8, "integrals": [3, 1, 1, 1, 1, 1]}]}


def test_verify_closed_loop_pass():
    res = verify_closed_loop(
        "CC(=O)Oc1ccccc1C(=O)O",
        target_1h=[2.30, 7.17, 7.26, 7.33, 7.97, 12.83],
        target_formula="C9H8O4",
        target_protons=8,
        predictor=_mock_predictor,
    )
    assert res["valid_structure"] is True
    assert res["formula"] == "C9H8O4"
    assert res["total_protons"] == 8
    assert res["passed"] is True
    assert res["reward"] >= 0.99


def test_verify_closed_loop_mismatch_penalized():
    res = verify_closed_loop(
        "CCO",
        target_1h=[2.30, 7.17, 7.26, 7.33, 7.97, 12.83],
        target_formula="C9H8O4",
        target_protons=8,
        predictor=_mock_predictor,
    )
    assert res["valid_structure"] is True
    assert res["passed"] is False
    assert res["reward"] <= 0.35


def test_rsi_trajectory_export(tmp_path: Path):
    log = tmp_path / "rsi.jsonl"
    store = RSITrajectoryStore(log_path=log)
    store.record({"target_key": "C9H8O4", "valid_structure": True, "canonical_smiles": "CC(=O)Oc1ccccc1C(=O)O", "formula": "C9H8O4", "reward": 0.96, "passed": True, "diagnostics": ["ok"]})
    store.record({"target_key": "C9H8O4", "valid_structure": True, "canonical_smiles": "CCO", "formula": "C2H6O", "reward": 0.25, "passed": False, "diagnostics": ["mismatch"]})
    manifest = store.export_training_sets(tmp_path / "out")
    assert manifest["sft_count"] == 1
    assert manifest["dpo_pair_count"] == 1
    assert json.loads((tmp_path / "out/dpo_pairs.jsonl").read_text(encoding="utf-8").strip())["chosen"]["reward"] == 0.96
