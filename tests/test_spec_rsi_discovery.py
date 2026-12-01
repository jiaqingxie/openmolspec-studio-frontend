"""Unit & integration tests for MindSpec Autonomous Physics Discovery & AST Sandbox."""
from __future__ import annotations

import json
import numpy as np
import pytest

from openmolspec.spec_rsi_discovery import (
    blind_universal_discovery,
    compile_sandboxed_feature,
    evaluate_synthesized_feature,
    predict_ridge,
    run_llm_autonomous_discovery,
    validate_feature_ast,
)


def test_ast_sandbox_blocks_malicious_code():
    bad_snippets = [
        "import os\ndef compute_feature(mol, target_idx):\n    return 1.0",
        "def compute_feature(mol, target_idx):\n    return float(open('/etc/passwd').read())",
        "def compute_feature(mol, target_idx):\n    return eval('1+1')",
        "def compute_feature(mol, target_idx):\n    return ().__class__.__base__.__subclasses__()",
        "def compute_feature(mol, target_idx):\n    return getattr(mol, '__dict__')",
        "def other_name(mol, target_idx):\n    return 1.0",
        "def compute_feature(mol, target_idx):\n    broken syntax(((",
    ]
    for snippet in bad_snippets:
        ok, reason = validate_feature_ast(snippet)
        assert not ok, f"Sandbox failed to block: {snippet}"
        with pytest.raises(ValueError):
            compile_sandboxed_feature(snippet)


def test_ast_sandbox_runs_safe_rdkit_feature():
    safe_code = """
def compute_feature(mol, target_idx):
    a = mol.GetAtomWithIdx(target_idx)
    q = float(a.GetProp("_GasteigerCharge")) if a.HasProp("_GasteigerCharge") else 0.0
    return q + float(Descriptors.MinEStateIndex(mol)) * 0.1
"""
    fn = compile_sandboxed_feature(safe_code)
    vals, err = evaluate_synthesized_feature(
        fn,
        ["Fc1ccccc1", "O=[N+]([O-])c1ccc(F)cc1", "Nc1ccc(F)cc1"],
        "19F",
    )
    assert err is None
    assert vals is not None and vals.shape == (3,)
    assert np.all(np.isfinite(vals))


def test_llm_autonomous_discovery_retry_loop_and_heldout_generalization():
    """Simulates a real 3-round DeepSeek self-correction loop:
       Round 1: unsafe import -> rejected by AST sandbox
       Round 2: weak feature (heavy atom count) -> rejected by LOOCV gate
       Round 3: real RDKit electronic shielding feature -> accepted & improves unseen held-out MAE!
    """
    error_notebook = [
        {"name": "Fluorobenzene", "smiles": "Fc1ccccc1", "exp_ppm": -113.1, "pred_ppm": -113.7},
        {"name": "4-Fluoroaniline", "smiles": "Nc1ccc(F)cc1", "exp_ppm": -127.8, "pred_ppm": -113.7},
        {"name": "4-Fluorophenol", "smiles": "Oc1ccc(F)cc1", "exp_ppm": -124.2, "pred_ppm": -113.7},
        {"name": "4-Fluoroanisole", "smiles": "COc1ccc(F)cc1", "exp_ppm": -124.4, "pred_ppm": -113.7},
        {"name": "4-Fluorotoluene", "smiles": "Cc1ccc(F)cc1", "exp_ppm": -118.6, "pred_ppm": -113.7},
        {"name": "4-Fluorobenzoic acid", "smiles": "O=C(O)c1ccc(F)cc1", "exp_ppm": -105.0, "pred_ppm": -113.7},
        {"name": "4-Fluorobenzaldehyde", "smiles": "O=Cc1ccc(F)cc1", "exp_ppm": -102.5, "pred_ppm": -113.7},
        {"name": "4-Fluoronitrobenzene", "smiles": "O=[N+]([O-])c1ccc(F)cc1", "exp_ppm": -102.1, "pred_ppm": -113.7},
        {"name": "4-Fluoroacetophenone", "smiles": "CC(=O)c1ccc(F)cc1", "exp_ppm": -105.5, "pred_ppm": -113.7},
    ]

    # Scripted 3-round LLM response sequence testing security rejection -> weak retry -> real discovery
    responses = [
        {
            "content": json.dumps({
                "hypothesis_zh": "尝试导入系统模块",
                "hypothesis_en": "Attempt forbidden import",
                "feature_name": "unsafe_attempt",
                "code": "import os\ndef compute_feature(mol, target_idx):\n    return 1.0",
            }),
            "reasoning": "Testing sandbox guard.",
        },
        {
            "content": json.dumps({
                "hypothesis_zh": "猜测与原子数奇偶性有关",
                "hypothesis_en": "Weak guess: atom count parity",
                "feature_name": "atom_parity_weak",
                "code": "def compute_feature(mol, target_idx):\n    return float(mol.GetNumAtoms() % 2)",
            }),
            "reasoning": "Trying weak structural guess first.",
        },
        {
            "content": json.dumps({
                "hypothesis_zh": "发现规律：对位强吸电子基(-NO2/-CHO/-COOH)使19F去屏蔽(正残差)，给电子基(-NH2/-OH/-OMe)使19F屏蔽(负残差)，用远端原子最大正Gasteiger电荷差表征远程电子拉扯。",
                "hypothesis_en": "Discovered para-electronic deshielding: distal EWG increases positive partial charge and deshields 19F.",
                "feature_name": "distal_electronic_pull",
                "code": (
                    "def compute_feature(mol, target_idx):\n"
                    "    dist = Chem.GetDistanceMatrix(mol)\n"
                    "    t = mol.GetAtomWithIdx(target_idx)\n"
                    "    q0 = float(t.GetProp('_GasteigerCharge')) if t.HasProp('_GasteigerCharge') else 0.0\n"
                    "    vals = []\n"
                    "    for a in mol.GetAtoms():\n"
                    "        d = int(dist[target_idx, a.GetIdx()])\n"
                    "        if d in (4, 5) and a.HasProp('_GasteigerCharge'):\n"
                    "            q = float(a.GetProp('_GasteigerCharge'))\n"
                    "            if math.isfinite(q):\n"
                    "                vals.append(q)\n"
                    "    return (sum(vals) / len(vals) - q0) if vals else 0.0\n"
                ),
            }),
            "reasoning": "Re-examining 4-Fluoroaniline (-14.1 ppm) vs 4-Fluoronitrobenzene (+11.6 ppm) reveals 4+ bond distal charge pull.",
        },
    ]
    call_idx = {"n": 0}

    def fake_caller(api_base, api_key, model, messages):
        out = responses[call_idx["n"]]
        call_idx["n"] += 1
        return out

    result = run_llm_autonomous_discovery(
        error_notebook,
        "19F",
        api_base="https://api.deepseek.com/v1",
        api_key="sk-test-mock",
        model="deepseek-reasoner",
        max_rounds=3,
        llm_caller=fake_caller,
    )

    assert result["rounds_executed"] == 3
    assert result["rounds"][0]["status"] == "sandbox_rejected"
    assert result["rounds"][1]["status"] == "weak_hypothesis_retry"
    assert result["rounds"][2]["status"] == "accepted"
    assert result["accepted"] is True
    assert abs(result["rounds"][2]["pearson_r"]) >= 0.70

    # Verify generalization on strictly UNSEEN held-out para-fluorobenzenes!
    fn = result["best_round"]["compiled_fn"]
    ridge = result["best_round"]["ridge_model"]
    heldout = [
        ("4-Fluorobenzonitrile", "N#Cc1ccc(F)cc1", -102.3, -113.73),
        ("Ethyl 4-fluorobenzoate", "CCOC(=O)c1ccc(F)cc1", -106.0, -113.82),
    ]
    ho_vals, err = evaluate_synthesized_feature(fn, [x[1] for x in heldout], "19F")
    assert err is None
    preds = np.array([x[3] for x in heldout]) + predict_ridge(ridge, ho_vals)
    base_mae = float(np.mean([abs(x[2] - x[3]) for x in heldout]))
    new_mae = float(np.mean([abs(x[2] - p) for x, p in zip(heldout, preds)]))
    assert new_mae < base_mae * 0.65, f"Expected strong held-out drop (>35%): {base_mae} -> {new_mae}"


def test_universal_rdkit_blind_screening_finds_electronic_descriptor():
    smiles = [
        "Fc1ccccc1", "Cc1ccc(F)cc1", "COc1ccc(F)cc1", "Nc1ccc(F)cc1",
        "Oc1ccc(F)cc1", "O=C(O)c1ccc(F)cc1", "O=Cc1ccc(F)cc1",
        "O=[N+]([O-])c1ccc(F)cc1", "FC(F)(F)c1ccccc1", "O=C(O)C(F)(F)F",
        "CC(=O)c1ccc(F)cc1", "Fc1ccccn1",
    ]
    residuals = np.array([0.6, -4.9, -10.7, -14.1, -10.5, 8.7, 11.2, 11.6, 0.2, 0.4, 8.2, 1.5])
    disc = blind_universal_discovery(smiles, residuals, "19F", max_features=2)
    assert disc["screened_descriptor_count"] >= 100
    assert disc["selected_k"] >= 1
    assert disc["nested_loocv_by_k"][disc["selected_k"]] < disc["baseline_adapt_mae_ppm"] * 0.80
