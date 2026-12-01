"""MindSpec Recursive Self-Improvement (RSI) closed-loop verifier & trajectory engine.

Provides verifiable physical/spectral reward signals (R1 formula/validity,
R2 1H integral & proton conservation, R3 forward-simulation round-trip shift
consistency) that power:
  1. Online Agent self-correction (hypothesize -> simulate -> verify -> refine)
  2. Rejection-sampled SFT and DPO/GRPO preference dataset export
  3. Incremental LoRA / Spec2Struct self-improvement on Huawei Ascend 910B2 NPUs
"""

from __future__ import annotations

import json
import math
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from rdkit import Chem
from rdkit.Chem import Descriptors, rdMolDescriptors


def _parse_shift_list(raw: Any) -> list[float]:
    if raw is None:
        return []
    if isinstance(raw, (int, float)):
        return [float(raw)]
    if isinstance(raw, str):
        out: list[float] = []
        cleaned = raw.replace("，", ",").replace("；", ",").replace(";", ",")
        for tok in cleaned.replace("\n", ",").split(","):
            tok = tok.strip().replace("ppm", "").replace("δ", "").strip()
            if not tok:
                continue
            try:
                out.append(float(tok.split()[0]))
            except ValueError:
                continue
        return out
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, (int, float)):
                out.append(float(item))
            elif isinstance(item, dict):
                val = item.get("shift_ppm", item.get("ppm", item.get("shift", item.get("delta"))))
                if val is not None:
                    try:
                        out.append(float(val))
                    except (TypeError, ValueError):
                        pass
            elif isinstance(item, str):
                out.extend(_parse_shift_list(item))
        return out
    return []


def _optimal_1d_mae(pred: list[float], target: list[float]) -> tuple[float, float, list[dict[str, float]]]:
    """Compute optimal order-preserving 1D peak matching MAE and max residual.

    For 1D sorted chemical shifts, monotone matching minimizes L1 transport
    distance when cardinalities match; when counts differ, each peak in the
    smaller set is matched to its nearest unmatched peak in the larger set.
    """
    if not pred or not target:
        return 0.0, 0.0, []
    a = sorted(float(x) for x in pred)
    b = sorted(float(x) for x in target)
    pairs: list[dict[str, float]] = []
    if len(a) == len(b):
        diffs = [abs(x - y) for x, y in zip(a, b)]
        for x, y, d in zip(a, b, diffs):
            pairs.append({"pred_ppm": round(x, 3), "target_ppm": round(y, 3), "abs_err_ppm": round(d, 3)})
        return sum(diffs) / len(diffs), max(diffs), pairs

    # Greedy nearest-neighbor matching from smaller to larger sorted set
    swapped = False
    small, large = a, b
    if len(a) > len(b):
        small, large = b, a
        swapped = True
    used = [False] * len(large)
    diffs = []
    for x in small:
        best_j = -1
        best_d = float("inf")
        for j, y in enumerate(large):
            if used[j]:
                continue
            d = abs(x - y)
            if d < best_d:
                best_d = d
                best_j = j
        if best_j >= 0:
            used[best_j] = True
            y = large[best_j]
            diffs.append(best_d)
            p_val, t_val = (y, x) if swapped else (x, y)
            pairs.append({"pred_ppm": round(p_val, 3), "target_ppm": round(t_val, 3), "abs_err_ppm": round(best_d, 3)})
    mae = sum(diffs) / len(diffs) if diffs else 0.0
    max_err = max(diffs) if diffs else 0.0
    return mae, max_err, pairs


def _degree_of_unsaturation(mol: Chem.Mol) -> float:
    atoms = {a.GetSymbol(): 0 for a in mol.GetAtoms()}
    for a in mol.GetAtoms():
        sym = a.GetSymbol()
        atoms[sym] = atoms.get(sym, 0) + 1
    c = atoms.get("C", 0) + atoms.get("Si", 0)
    h = sum(a.GetTotalNumHs() for a in mol.GetAtoms()) + atoms.get("H", 0)
    n = atoms.get("N", 0) + atoms.get("P", 0)
    hal = sum(atoms.get(x, 0) for x in ("F", "Cl", "Br", "I"))
    return round(c - (h + hal) / 2.0 + n / 2.0 + 1.0, 2)


def _find_peak_model_root(nucleus: str) -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[3] / "runs/peak-models-selected" / nucleus,
        here.parents[2] / "runs/peak-models-selected" / nucleus,
        Path("/root/workspace/openmolspec-ckpts/peak-models-selected") / nucleus,
        Path("/mnt/shared-storage-user/xiejiaqing/OpenMolSpec/runs/peak-models-selected") / nucleus,
    ]
    for path in candidates:
        if (path / "model.json").is_file():
            return path
    return None


def _default_forward_predict(task: str, smiles: str, solvent: str | None = None) -> dict[str, Any]:
    """Run MindSpec forward NMR predictor locally without spinning up a server."""
    from .assigned_shifts import PeakSpectrumPredictor

    nucleus = "1H" if "1H" in task else "13C"
    root = _find_peak_model_root(nucleus)
    if root is None:
        raise FileNotFoundError(f"Could not locate {nucleus} peak model directory (model.json)")
    predictor = PeakSpectrumPredictor(str(root))
    record = predictor.predict(smiles, solvent)
    return {"task": task, "model": "peak_spectrum", "records": [record], "unit": "ppm"}


@dataclass
class RSIVerificationResult:
    valid_structure: bool
    canonical_smiles: str
    formula: str
    molecular_weight: float
    total_protons: int
    unsaturation_ihd: float
    reward: float
    passed: bool
    sub_rewards: dict[str, float] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    diagnostics: list[str] = field(default_factory=list)
    predicted_1h: dict[str, Any] | None = None
    predicted_13c: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def verify_closed_loop(
    candidate_smiles: str,
    *,
    target_1h: Any = None,
    target_13c: Any = None,
    target_formula: str | None = None,
    target_protons: int | float | None = None,
    solvent: str | None = None,
    predictor: Callable[[str, str, str | None], dict[str, Any]] | None = None,
    pass_threshold: float = 0.78,
) -> dict[str, Any]:
    """Verify a candidate molecule against physical & spectral evidence.

    Parameters
    ----------
    candidate_smiles:
        Candidate SMILES string proposed by a user or Agent.
    target_1h / target_13c:
        Target experimental or reference chemical shifts (list of floats, dicts,
        or comma/prose string).
    target_formula:
        Optional expected molecular formula (e.g. ``C9H8O4``).
    target_protons:
        Optional expected total proton count from 1H NMR integration.
    solvent:
        Optional NMR solvent (e.g. ``CDCl3``).
    predictor:
        Optional callable ``(task, smiles, solvent) -> dict`` (such as the warm
        worker pool) to avoid reloading model weights.
    """
    raw_smiles = str(candidate_smiles or "").strip()
    mol = Chem.MolFromSmiles(raw_smiles) if raw_smiles else None
    if mol is None:
        return RSIVerificationResult(
            valid_structure=False,
            canonical_smiles="",
            formula="",
            molecular_weight=0.0,
            total_protons=0,
            unsaturation_ihd=0.0,
            reward=0.0,
            passed=False,
            sub_rewards={"R1_formula": 0.0, "R2_integral": 0.0, "R3_spectral": 0.0},
            metrics={},
            diagnostics=[f"Invalid SMILES: '{raw_smiles}' failed RDKit valence/sanitization check."],
        ).to_dict()

    canonical = Chem.MolToSmiles(mol, canonical=True)
    formula = rdMolDescriptors.CalcMolFormula(mol)
    mw = round(float(Descriptors.MolWt(mol)), 3)
    mol_h = Chem.AddHs(mol)
    total_h = sum(1 for a in mol_h.GetAtoms() if a.GetAtomicNum() == 1)
    ihd = _degree_of_unsaturation(mol)

    diagnostics: list[str] = []
    sub_rewards: dict[str, float] = {}
    metrics: dict[str, Any] = {
        "formula": formula,
        "molecular_weight": mw,
        "total_protons": total_h,
        "unsaturation_ihd": ihd,
    }
    weights: list[tuple[str, float, float]] = []

    # R1: Structural validity & formula conservation
    r1 = 1.0
    if target_formula:
        norm_target = str(target_formula).strip().replace(" ", "")
        if norm_target.lower() == formula.lower():
            r1 = 1.0
            diagnostics.append(f"R1 Formula match: {formula} == {norm_target}.")
        else:
            r1 = 0.0
            diagnostics.append(f"R1 Formula mismatch: candidate {formula} != target {norm_target}.")
    else:
        diagnostics.append(f"R1 Valid RDKit structure: {formula} (MW {mw}, IHD {ihd}).")
    sub_rewards["R1_formula"] = round(r1, 4)
    weights.append(("R1_formula", 0.25 if (target_1h or target_13c) else 0.5, r1))

    # R2: Proton count & integral conservation
    inferred_target_h = target_protons
    if inferred_target_h is None and isinstance(target_1h, list):
        ints = [
            float(p.get("integral"))
            for p in target_1h
            if isinstance(p, dict) and p.get("integral") is not None
        ]
        if ints:
            inferred_target_h = sum(ints)

    if inferred_target_h is not None:
        exp_h = float(inferred_target_h)
        diff_h = abs(total_h - exp_h)
        r2 = math.exp(-diff_h / max(1.0, 0.25 * max(exp_h, 1.0)))
        metrics["target_protons"] = exp_h
        metrics["proton_count_error"] = round(diff_h, 2)
        if diff_h < 1e-6:
            diagnostics.append(f"R2 Integral conservation exact: {total_h}H == {int(exp_h)}H.")
        else:
            diagnostics.append(
                f"R2 Proton integral mismatch: candidate has {total_h}H vs target {exp_h:g}H (Δ={diff_h:g}H)."
            )
        sub_rewards["R2_integral"] = round(r2, 4)
        weights.append(("R2_integral", 0.25, r2))
    else:
        sub_rewards["R2_integral"] = 1.0
        diagnostics.append(f"R2 Candidate proton count: {total_h}H (no target integral constraint supplied).")
        weights.append(("R2_integral", 0.15, 1.0))

    # R3: Forward-simulation round-trip spectral consistency
    t1h = _parse_shift_list(target_1h)
    t13c = _parse_shift_list(target_13c)
    pred_fn = predictor or _default_forward_predict
    pred_1h_payload = None
    pred_13c_payload = None
    r3_parts: list[float] = []

    if t1h:
        pred_1h_payload = pred_fn("nmr.forward.1H", canonical, solvent)
        rec = (pred_1h_payload.get("records") or [{}])[0]
        p1h = _parse_shift_list(rec.get("prediction_ppm") or rec.get("peaks") or rec.get("sites"))
        mae_1h, max_1h, pairs_1h = _optimal_1d_mae(p1h, t1h)
        count_ratio = min(len(p1h), len(t1h)) / max(len(p1h), len(t1h), 1)
        s_1h = math.exp(-mae_1h / 0.65) * (0.75 + 0.25 * count_ratio)
        r3_parts.append(s_1h)
        metrics["1H_mae_ppm"] = round(mae_1h, 4)
        metrics["1H_max_err_ppm"] = round(max_1h, 4)
        metrics["1H_pred_peaks"] = len(p1h)
        metrics["1H_target_peaks"] = len(t1h)
        metrics["1H_alignment"] = pairs_1h
        worst = max(pairs_1h, key=lambda x: x["abs_err_ppm"]) if pairs_1h else None
        msg = f"R3 ¹H round-trip MAE = {mae_1h:.3f} ppm ({len(p1h)} pred vs {len(t1h)} target peaks)"
        if worst and worst["abs_err_ppm"] > 0.35:
            msg += f"; largest residual at δ {worst['pred_ppm']} vs {worst['target_ppm']} ppm"
        diagnostics.append(msg + ".")

    if t13c:
        pred_13c_payload = pred_fn("nmr.forward.13C", canonical, solvent)
        rec = (pred_13c_payload.get("records") or [{}])[0]
        p13c = _parse_shift_list(rec.get("prediction_ppm") or rec.get("peaks") or rec.get("sites"))
        mae_13c, max_13c, pairs_13c = _optimal_1d_mae(p13c, t13c)
        count_ratio = min(len(p13c), len(t13c)) / max(len(p13c), len(t13c), 1)
        s_13c = math.exp(-mae_13c / 6.0) * (0.75 + 0.25 * count_ratio)
        r3_parts.append(s_13c)
        metrics["13C_mae_ppm"] = round(mae_13c, 4)
        metrics["13C_max_err_ppm"] = round(max_13c, 4)
        metrics["13C_pred_peaks"] = len(p13c)
        metrics["13C_target_peaks"] = len(t13c)
        metrics["13C_alignment"] = pairs_13c
        diagnostics.append(f"R3 ¹³C round-trip MAE = {mae_13c:.2f} ppm ({len(p13c)} pred vs {len(t13c)} target peaks).")

    if r3_parts:
        r3 = sum(r3_parts) / len(r3_parts)
        sub_rewards["R3_spectral"] = round(r3, 4)
        weights.append(("R3_spectral", 0.50, r3))
    else:
        # Run 1H forward simulation as baseline sanity spectrum even without target shifts
        try:
            pred_1h_payload = pred_fn("nmr.forward.1H", canonical, solvent)
            rec = (pred_1h_payload.get("records") or [{}])[0]
            metrics["1H_pred_peaks"] = len(rec.get("peaks") or [])
            metrics["1H_integrals"] = rec.get("integrals") or []
            sub_rewards["R3_spectral"] = 1.0
            diagnostics.append(
                f"R3 Baseline ¹H simulation succeeded ({metrics['1H_pred_peaks']} signals, {rec.get('total_protons', total_h)}H)."
            )
            weights.append(("R3_spectral", 0.35, 1.0))
        except Exception as exc:
            sub_rewards["R3_spectral"] = 0.0
            diagnostics.append(f"R3 Forward simulation error: {exc}")
            weights.append(("R3_spectral", 0.35, 0.0))

    total_w = sum(w for _, w, _ in weights) or 1.0
    reward = sum(w * v for _, w, v in weights) / total_w
    if target_formula and r1 == 0.0:
        reward = min(reward, 0.35)
    reward = round(max(0.0, min(1.0, reward)), 4)
    passed = bool(reward >= pass_threshold and (not target_formula or r1 > 0.5))

    return RSIVerificationResult(
        valid_structure=True,
        canonical_smiles=canonical,
        formula=formula,
        molecular_weight=mw,
        total_protons=total_h,
        unsaturation_ihd=ihd,
        reward=reward,
        passed=passed,
        sub_rewards=sub_rewards,
        metrics=metrics,
        diagnostics=diagnostics,
        predicted_1h=pred_1h_payload,
        predicted_13c=pred_13c_payload,
    ).to_dict()


class RSITrajectoryStore:
    """Collects verified MindSpec trajectories and exports SFT/DPO datasets."""

    def __init__(self, db_path: str | Path | None = None, log_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else None
        self.log_path = Path(log_path) if log_path else None

    def record(self, entry: dict[str, Any]) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"recorded_at": time.time(), **entry}
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def load_logged(self) -> list[dict[str, Any]]:
        if not self.log_path or not self.log_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows

    def load_online_runs(self, limit: int = 500) -> list[dict[str, Any]]:
        if not self.db_path or not self.db_path.exists():
            return []
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
            if "result" in cols and "created" in cols:
                rows = conn.execute(
                    "SELECT id, status, created, result, error FROM runs ORDER BY created DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                out = []
                for r in rows:
                    try:
                        res = json.loads(r["result"]) if r["result"] else None
                    except Exception:
                        res = None
                    task = res.get("task") if isinstance(res, dict) else None
                    kind = "agent" if isinstance(res, dict) and "answer" in res else "tool"
                    out.append(
                        {
                            "id": r["id"],
                            "kind": kind,
                            "task": task,
                            "status": r["status"],
                            "created_at": r["created"],
                            "result": res,
                        }
                    )
                return out
            return []
        finally:
            conn.close()

    def summary(self) -> dict[str, Any]:
        logged = self.load_logged()
        runs = self.load_online_runs(limit=500)
        rewards = [float(x["reward"]) for x in logged if isinstance(x.get("reward"), (int, float))]
        passed = sum(1 for x in logged if x.get("passed"))
        completed_runs = sum(1 for r in runs if r.get("status") == "completed")
        agent_runs = sum(1 for r in runs if r.get("kind") == "agent" and r.get("status") == "completed")
        verify_runs = sum(1 for r in runs if r.get("task") == "nmr.verify.closed_loop" and r.get("status") == "completed")
        return {
            "enabled": True,
            "verifier_version": "mindspec-rsi-v1",
            "reward_formula": "R = 0.25·R1(formula/validity) + 0.25·R2(1H integral) + 0.50·R3(forward-sim MAE)",
            "pass_threshold": 0.78,
            "online_runs_completed": completed_runs,
            "agent_trajectories_completed": agent_runs,
            "closed_loop_verifications": max(len(logged), verify_runs),
            "verified_passed": passed,
            "mean_reward": round(sum(rewards) / len(rewards), 4) if rewards else None,
            "ascend_npu_target": "2x Huawei Ascend 910B2 (HCCL DDP · Spec2Struct + GNN fine-tuning)",
            "recent_verifications": logged[-5:][::-1],
        }

    def export_training_sets(self, output_dir: str | Path, min_reward: float = 0.78) -> dict[str, Any]:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        logged = self.load_logged()

        sft_rows = []
        by_prompt: dict[str, list[dict[str, Any]]] = {}
        for item in logged:
            reward = float(item.get("reward") or 0.0)
            key = str(item.get("target_key") or item.get("prompt") or item.get("canonical_smiles") or "")
            by_prompt.setdefault(key, []).append(item)
            if reward >= min_reward and item.get("valid_structure"):
                sft_rows.append(
                    {
                        "smiles": item.get("canonical_smiles"),
                        "formula": item.get("formula"),
                        "reward": reward,
                        "sub_rewards": item.get("sub_rewards"),
                        "diagnostics": item.get("diagnostics"),
                        "target_1h": item.get("target_1h"),
                        "target_13c": item.get("target_13c"),
                    }
                )

        dpo_pairs = []
        for key, items in by_prompt.items():
            if len(items) < 2:
                continue
            ranked = sorted(items, key=lambda x: float(x.get("reward") or 0.0), reverse=True)
            best, worst = ranked[0], ranked[-1]
            if float(best.get("reward") or 0.0) - float(worst.get("reward") or 0.0) >= 0.15:
                dpo_pairs.append(
                    {
                        "target_key": key,
                        "chosen": {
                            "smiles": best.get("canonical_smiles"),
                            "reward": best.get("reward"),
                            "diagnostics": best.get("diagnostics"),
                        },
                        "rejected": {
                            "smiles": worst.get("canonical_smiles"),
                            "reward": worst.get("reward"),
                            "diagnostics": worst.get("diagnostics"),
                        },
                    }
                )

        sft_path = out_dir / "sft_verified.jsonl"
        dpo_path = out_dir / "dpo_pairs.jsonl"
        manifest_path = out_dir / "ascend_training_manifest.json"

        with sft_path.open("w", encoding="utf-8") as fh:
            for row in sft_rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        with dpo_path.open("w", encoding="utf-8") as fh:
            for pair in dpo_pairs:
                fh.write(json.dumps(pair, ensure_ascii=False) + "\n")

        manifest = {
            "generated_at": time.time(),
            "verifier_version": "mindspec-rsi-v1",
            "min_reward": min_reward,
            "sft_count": len(sft_rows),
            "dpo_pair_count": len(dpo_pairs),
            "files": {
                "sft_verified": str(sft_path),
                "dpo_pairs": str(dpo_path),
            },
            "ascend_ddp_command": (
                "source /root/workspace/openmolspec-ascend/scripts/env_ascend.sh && "
                "torchrun --nproc_per_node=2 /root/workspace/openmolspec-ascend/scripts/run_rsi_loop.py "
                "--mode evaluate --input " + str(sft_path)
            ),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        return manifest
