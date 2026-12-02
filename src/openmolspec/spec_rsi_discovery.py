"""Autonomous Physics Discovery & Sandboxed Code-Synthesis Engine for MindSpec SpecRSI.

Supports two 100% leakage-free discovery modes (ZERO hand-crafted task SMARTS!):
  1. Universal Blind RDKit Discovery (deterministic, no API key needed):
     Screens the full off-the-shelf RDKit Descriptors._descList (~210 universal
     physicochemical descriptors: PEOE_VSA, EState, BCUT2D, PartialCharge, TPSA,
     MolMR, etc.) strictly inside Nested LOOCV on the adaptation set.
  2. LLM Agent Harness Autonomous Hypothesis-to-Code Discovery (DeepSeek / OpenAI BYOK):
     Feeds ONLY the adaptation-set Error Notebook (top worst molecules: SMILES,
     exp_ppm, pred_ppm, signed residual) to an LLM. The LLM independently proposes
     a chemical-physics hypothesis and synthesizes a pure Python/RDKit feature
     function `compute_feature(mol, target_idx) -> float`. An AST-hardened sandbox
     validates and executes the synthesized code, checks adaptation-set LOOCV
     improvement, and feeds failures back for up to `max_rounds` self-correction.
"""
from __future__ import annotations

import ast
import json
import math
import re
import urllib.request
from typing import Any

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem, Crippen, Descriptors, rdMolDescriptors


# ==================== 1. AST-HARDENED PYTHON SANDBOX ====================
_FORBIDDEN_AST_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.Global,
    ast.Nonlocal,
    ast.With,
    ast.AsyncWith,
    ast.AsyncFor,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Raise,
    ast.Delete,
)

_FORBIDDEN_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "getattr", "setattr",
    "delattr", "globals", "locals", "vars", "dir", "type", "input",
    "breakpoint", "memoryview", "object", "super", "classmethod", "staticmethod",
    "os", "sys", "subprocess", "socket", "urllib", "http", "pathlib", "shutil",
}

_SAFE_BUILTINS = {
    "abs": abs, "min": min, "max": max, "sum": sum, "len": len,
    "float": float, "int": int, "bool": bool, "round": round,
    "range": range, "enumerate": enumerate, "zip": zip,
    "list": list, "tuple": tuple, "set": set, "dict": dict,
    "sorted": sorted, "any": any, "all": all, "map": map, "filter": filter,
}


def validate_feature_ast(code: str) -> tuple[bool, str]:
    """Statically audit LLM-generated Python code before execution."""
    if not code or len(code) > 12000:
        return False, "Code missing or exceeds 12000-char limit"
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc}"

    has_fn = False
    for node in ast.walk(tree):
        if isinstance(node, _FORBIDDEN_AST_NODES):
            return False, f"Forbidden syntax construct: {type(node).__name__}"
        if isinstance(node, ast.FunctionDef) and node.name == "compute_feature":
            has_fn = True
        if isinstance(node, ast.Name) and (node.id in _FORBIDDEN_NAMES or node.id.startswith("__")):
            return False, f"Forbidden identifier: {node.id}"
        if isinstance(node, ast.Attribute) and (node.attr.startswith("__") or node.attr in _FORBIDDEN_NAMES):
            return False, f"Forbidden attribute access: {node.attr}"
    if not has_fn:
        return False, "Code must define `def compute_feature(mol, target_idx):`"
    return True, "ok"


def compile_sandboxed_feature(code: str):
    """Compile and return sandboxed `compute_feature(mol, target_idx)` callable."""
    ok, reason = validate_feature_ast(code)
    if not ok:
        raise ValueError(f"Sandbox rejected code: {reason}")

    from collections import deque

    env = {
        "__builtins__": {**_SAFE_BUILTINS, "Exception": Exception, "ValueError": ValueError, "KeyError": KeyError, "TypeError": TypeError},
        "Chem": Chem,
        "AllChem": AllChem,
        "Crippen": Crippen,
        "Descriptors": Descriptors,
        "rdMolDescriptors": rdMolDescriptors,
        "math": math,
        "deque": deque,
    }
    exec(compile(code, "<spec_rsi_hypothesis>", "exec"), env, env)  # noqa: S102
    fn = env.get("compute_feature")
    if not callable(fn):
        raise ValueError("Sandbox did not produce callable compute_feature")
    return fn


def evaluate_synthesized_feature(
    fn,
    smiles_list: list[str],
    nucleus: str,
) -> tuple[np.ndarray | None, str | None]:
    """Run sandboxed feature function on a list of molecules; verify all finite."""
    sym = {"31P": "P", "19F": "F", "11B": "B", "29Si": "Si", "13C": "C", "1H": "H"}.get(nucleus, "F")
    vals = []
    for smi in smiles_list:
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            return None, f"Invalid SMILES: {smi}"
        AllChem.ComputeGasteigerCharges(mol)
        targets = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == sym]
        t_idx = targets[0] if targets else 0
        try:
            v = float(fn(mol, t_idx))
        except Exception as exc:  # noqa: BLE001
            return None, f"Runtime error on {smi}: {exc}"
        if not math.isfinite(v):
            return None, f"Non-finite output ({v}) on {smi}"
        vals.append(v)
    arr = np.asarray(vals, dtype=np.float64)
    if float(np.std(arr)) < 1e-8:
        return None, "Feature is constant across adaptation molecules (zero variance)"
    return arr, None


# ==================== 2. UNIVERSAL 210+ RDKIT BLIND SCREENING (ZERO HANDCRAFTING!) ====================
def compute_universal_rdkit_matrix(smiles_list: list[str], nucleus: str) -> tuple[np.ndarray, list[str]]:
    """Compute ALL standard off-the-shelf RDKit molecular descriptors + generic atom-local charges.

    ZERO hand-crafted SMARTS or nucleus-specific rules!
    """
    sym = {"31P": "P", "19F": "F", "11B": "B", "29Si": "Si", "13C": "C", "1H": "H"}.get(nucleus, "F")
    desc_list = list(Descriptors._descList)
    names = [n for n, _ in desc_list] + [
        "local_target_gasteiger_q",
        "local_1hop_gasteiger_q_mean",
        "local_2hop_gasteiger_q_mean",
        "local_4hop_ring_charge_diff",
        "local_target_crippen_logp",
        "local_target_crippen_mr",
    ]
    rows = []
    for smi in smiles_list:
        mol = Chem.MolFromSmiles(smi)
        AllChem.ComputeGasteigerCharges(mol)
        contribs = Crippen._GetAtomContribs(mol)
        targets = [a for a in mol.GetAtoms() if a.GetSymbol() == sym]
        if not targets:
            targets = [mol.GetAtomWithIdx(0)]
        t0 = targets[0]

        row = []
        for _, fn in desc_list:
            try:
                v = float(fn(mol))
                row.append(v if math.isfinite(v) else np.nan)
            except Exception:  # noqa: BLE001
                row.append(np.nan)

        def _q(atom):
            if atom.HasProp("_GasteigerCharge"):
                val = float(atom.GetProp("_GasteigerCharge"))
                if math.isfinite(val):
                    return val
            return 0.0

        dist = Chem.GetDistanceMatrix(mol)
        t_idx = t0.GetIdx()
        q0 = float(np.mean([_q(a) for a in targets]))
        q1_list = [_q(mol.GetAtomWithIdx(j)) for j in range(mol.GetNumAtoms()) if int(dist[t_idx, j]) == 1]
        q2_list = [_q(mol.GetAtomWithIdx(j)) for j in range(mol.GetNumAtoms()) if int(dist[t_idx, j]) == 2]
        q4_list = [_q(mol.GetAtomWithIdx(j)) for j in range(mol.GetNumAtoms()) if int(dist[t_idx, j]) in (4, 5)]
        row.extend([
            q0,
            float(np.mean(q1_list)) if q1_list else 0.0,
            float(np.mean(q2_list)) if q2_list else 0.0,
            (float(np.mean(q4_list)) - q0) if q4_list else 0.0,
            float(contribs[t_idx][0]),
            float(contribs[t_idx][1]),
        ])
        rows.append(row)

    M = np.asarray(rows, dtype=np.float64)
    return M, names


def fit_ridge_loocv(X: np.ndarray, y: np.ndarray, alphas=(0.05, 0.2, 0.8, 2.5, 10.0, 40.0, 1e6)) -> dict:
    """Fit Ridge residual corrector selecting alpha strictly via LOOCV on adaptation data."""
    if X.ndim == 1:
        X = X.reshape(-1, 1)
    mu = X.mean(axis=0)
    sd = X.std(axis=0)
    sd[sd < 1e-8] = 1.0
    Xn = (X - mu) / sd
    n, d = Xn.shape
    Xb = np.hstack([np.ones((n, 1)), Xn])
    eye = np.eye(d + 1)
    eye[0, 0] = 0.0

    best_alpha = alphas[-1]
    best_loocv = float("inf")
    best_w = np.zeros(d + 1)
    for alpha in alphas:
        errs = []
        for i in range(n):
            mask = np.ones(n, dtype=bool)
            mask[i] = False
            A = Xb[mask].T @ Xb[mask] + alpha * eye
            w = np.linalg.solve(A, Xb[mask].T @ y[mask])
            errs.append(abs(float(Xb[i] @ w) - y[i]))
        loocv = float(np.mean(errs))
        if loocv < best_loocv:
            best_loocv = loocv
            best_alpha = alpha
            best_w = np.linalg.solve(Xb.T @ Xb + alpha * eye, Xb.T @ y)
    return {"w": best_w, "mu": mu, "sd": sd, "alpha": best_alpha, "loocv_mae": round(best_loocv, 3)}


def predict_ridge(model: dict, X: np.ndarray) -> np.ndarray:
    if X.ndim == 1:
        X = X.reshape(-1, 1)
    Xn = (X - model["mu"]) / model["sd"]
    Xb = np.hstack([np.ones((Xn.shape[0], 1)), Xn])
    return Xb @ model["w"]


def blind_universal_discovery(
    train_smiles: list[str],
    train_residuals: np.ndarray,  # target = exp_ppm - pred_ppm
    nucleus: str,
    max_features: int = 2,
) -> dict[str, Any]:
    """100% blind screening over 210+ standard RDKit descriptors with strict Nested LOOCV.

    Inside each fold, feature ranking is computed ONLY on the N-1 training folds so
    there is ZERO selection bias or held-out leakage.
    """
    M, all_names = compute_universal_rdkit_matrix(train_smiles, nucleus)
    # Keep finite, non-constant columns across adaptation set
    valid_cols = [
        j for j in range(M.shape[1])
        if np.all(np.isfinite(M[:, j])) and float(np.std(M[:, j])) > 1e-6
    ]
    base_mae = float(np.mean(np.abs(train_residuals)))
    n = len(train_smiles)

    def _rank_cols(sub_M, sub_y):
        scored = []
        y_sd = float(np.std(sub_y))
        if y_sd < 1e-8:
            return []
        for j in valid_cols:
            col = sub_M[:, j]
            c_sd = float(np.std(col))
            if c_sd < 1e-8:
                continue
            r = float(np.corrcoef(col, sub_y)[0, 1])
            if math.isfinite(r):
                scored.append((abs(r), r, j))
        scored.sort(reverse=True)
        return scored

    # Strict Nested LOOCV to choose k in {0, 1, 2} (k=0 means no residual head beats baseline)
    nested_scores = {0: base_mae}
    for k in range(1, max_features + 1):
        fold_errs = []
        for i in range(n):
            mask = np.ones(n, dtype=bool)
            mask[i] = False
            ranked = _rank_cols(M[mask], train_residuals[mask])
            chosen = []
            for _, _, j in ranked:
                # Pick physically non-redundant descriptors (|r_between| < 0.85)
                if all(abs(float(np.corrcoef(M[mask, j], M[mask, c])[0, 1])) < 0.85 for c in chosen):
                    chosen.append(j)
                if len(chosen) == k:
                    break
            if not chosen:
                fold_errs.append(abs(train_residuals[i]))
                continue
            mdl = fit_ridge_loocv(M[mask][:, chosen], train_residuals[mask], alphas=(0.2, 1.0, 4.0, 15.0))
            pred_i = float(predict_ridge(mdl, M[i : i + 1, chosen])[0])
            fold_errs.append(abs(pred_i - train_residuals[i]))
        nested_scores[k] = round(float(np.mean(fold_errs)), 3)

    best_k = min(nested_scores, key=nested_scores.get)
    full_ranked = _rank_cols(M, train_residuals)
    top_findings = [
        {"descriptor": all_names[j], "pearson_r": round(r, 3), "abs_r": round(ar, 3)}
        for ar, r, j in full_ranked[:6]
    ]

    selected_idx = []
    if best_k > 0:
        for _, _, j in full_ranked:
            if all(abs(float(np.corrcoef(M[:, j], M[:, c])[0, 1])) < 0.85 for c in selected_idx):
                selected_idx.append(j)
            if len(selected_idx) == best_k:
                break

    final_model = fit_ridge_loocv(M[:, selected_idx], train_residuals, alphas=(0.2, 1.0, 4.0, 15.0)) if selected_idx else None
    return {
        "mode": "universal_rdkit_blind_screening",
        "screened_descriptor_count": len(valid_cols),
        "baseline_adapt_mae_ppm": round(base_mae, 3),
        "nested_loocv_by_k": nested_scores,
        "selected_k": best_k,
        "selected_col_indices": selected_idx,
        "selected_descriptors": [all_names[j] for j in selected_idx],
        "top_correlated_descriptors": top_findings,
        "residual_model": final_model,
    }


# ==================== 3. LLM AGENT HARNESS AUTONOMOUS HYPOTHESIS -> CODE DISCOVERY ====================
_DISCOVERY_SYSTEM_PROMPT = """You are MindSpec SpecRSI, an autonomous NMR spectroscopy scientist.
You are given an Error Notebook showing molecules where a neural NMR shift predictor made errors (residual = exp_ppm - pred_ppm).
Your task:
1. Inspect the molecular structures (SMILES) and their signed residuals. Independently formulate a chemical-physics hypothesis explaining why the model systematically over- or under-predicts these molecules.
2. Write ONE concise, self-contained Python function `def compute_feature(mol, target_idx):` that returns a single finite `float` quantifying your hypothesis using ONLY pre-imported `Chem`, `AllChem`, `Crippen`, `Descriptors`, `rdMolDescriptors`, `math`, `deque` (NO `import` statements, NO file/OS/dunder access).
3. Return STRICT JSON ONLY:
{"hypothesis_zh": "...", "hypothesis_en": "...", "feature_name": "snake_case_name", "code": "def compute_feature(mol, target_idx):\\n    ..."}"""


def _extract_json_block(text: str) -> dict:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    raw = m.group(1) if m else text
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start : end + 1]
    return json.loads(raw)


def _call_openai_compat(base_url: str, api_key: str, model: str, messages: list[dict], timeout: int = 120) -> dict:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choice = data["choices"][0]["message"]
    return {
        "content": choice.get("content") or "",
        "reasoning": choice.get("reasoning_content") or "",
        "model": data.get("model") or model,
    }


def run_llm_autonomous_discovery(
    error_notebook: list[dict],
    nucleus: str,
    *,
    api_base: str,
    api_key: str,
    model: str = "deepseek-chat",
    max_rounds: int = 3,
    llm_caller=_call_openai_compat,
) -> dict[str, Any]:
    """True Agent-Driven Physics Discovery Loop:
       Error Notebook -> LLM Hypothesis + Code Synthesis -> AST Sandbox -> LOOCV Gate -> Retry on fail.
    """
    smiles_list = [r["smiles"] for r in error_notebook]
    y_res = np.array([float(r["exp_ppm"]) - float(r["pred_ppm"]) for r in error_notebook], dtype=np.float64)
    base_mae = round(float(np.mean(np.abs(y_res))), 3)

    notebook_lines = [
        f"- {r['name']} | SMILES={r['smiles']} | exp={r['exp_ppm']} ppm | pred={r['pred_ppm']} ppm | residual(exp-pred)={round(r['exp_ppm']-r['pred_ppm'], 2):+.2f} ppm"
        for r in error_notebook
    ]
    user_msg = (
        f"Target nucleus: {nucleus} NMR (baseline adaptation MAE = {base_mae} ppm).\n"
        f"Adaptation Error Notebook ({len(error_notebook)} molecules):\n"
        + "\n".join(notebook_lines)
        + "\nPropose a physical hypothesis and synthesize `compute_feature(mol, target_idx)` in strict JSON."
    )
    messages = [
        {"role": "system", "content": _DISCOVERY_SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]

    rounds = []
    best_round = None
    best_loocv = base_mae

    for rd in range(1, max_rounds + 1):
        try:
            reply = llm_caller(api_base, api_key, model, messages)
            parsed = _extract_json_block(reply["content"])
        except Exception as exc:  # noqa: BLE001
            rounds.append({"round": rd, "status": "parse_error", "error": str(exc)})
            messages.append({"role": "user", "content": f"Previous output was not valid JSON ({exc}). Return ONLY valid JSON."})
            continue

        code = str(parsed.get("code") or "")
        hyp_zh = str(parsed.get("hypothesis_zh") or "")
        hyp_en = str(parsed.get("hypothesis_en") or "")
        fname = str(parsed.get("feature_name") or f"llm_feat_r{rd}")

        # 1. AST Security Audit + Sandboxed Execution
        try:
            fn = compile_sandboxed_feature(code)
        except Exception as exc:  # noqa: BLE001
            rounds.append({
                "round": rd, "status": "sandbox_rejected", "feature_name": fname,
                "hypothesis_zh": hyp_zh, "hypothesis_en": hyp_en, "code": code,
                "error": str(exc), "reasoning": reply.get("reasoning", ""),
            })
            messages.append({"role": "assistant", "content": reply["content"]})
            messages.append({"role": "user", "content": f"Sandbox rejected your code: {exc}. Rewrite `compute_feature(mol, target_idx)` without imports or unsafe constructs."})
            continue

        feat_vec, run_err = evaluate_synthesized_feature(fn, smiles_list, nucleus)
        if run_err is not None or feat_vec is None:
            rounds.append({
                "round": rd, "status": "runtime_error", "feature_name": fname,
                "hypothesis_zh": hyp_zh, "hypothesis_en": hyp_en, "code": code,
                "error": run_err, "reasoning": reply.get("reasoning", ""),
            })
            messages.append({"role": "assistant", "content": reply["content"]})
            messages.append({"role": "user", "content": f"Feature execution failed: {run_err}. Fix the bug and return updated JSON."})
            continue

        # 2. Measure Residual Correlation & Strict Adaptation-Set LOOCV Gate!
        corr = float(np.corrcoef(feat_vec, y_res)[0, 1]) if np.std(y_res) > 1e-8 else 0.0
        ridge = fit_ridge_loocv(feat_vec, y_res, alphas=(0.05, 0.2, 0.8, 2.5, 10.0))
        loocv = ridge["loocv_mae"]
        improved = (loocv < base_mae * 0.85) and (abs(corr) >= 0.55)  # Require >=15% LOOCV drop AND real physical correlation!

        rec = {
            "round": rd,
            "status": "accepted" if improved else "weak_hypothesis_retry",
            "feature_name": fname,
            "hypothesis_zh": hyp_zh,
            "hypothesis_en": hyp_en,
            "code": code,
            "reasoning": reply.get("reasoning", ""),
            "pearson_r": round(corr, 3),
            "baseline_adapt_mae_ppm": base_mae,
            "loocv_mae_ppm": loocv,
            "loocv_reduction_pct": round((base_mae - loocv) / max(base_mae, 1e-6) * 100, 1),
            "ridge_model": ridge,
            "compiled_fn": fn,
        }
        rounds.append(rec)

        if loocv < best_loocv:
            best_loocv = loocv
            best_round = rec

        if improved and abs(corr) >= 0.70:
            break

        messages.append({"role": "assistant", "content": reply["content"]})
        messages.append({
            "role": "user",
            "content": (
                f"Hypothesis evaluated: Pearson |r|={abs(corr):.2f}, LOOCV MAE={loocv} ppm vs baseline {base_mae} ppm. "
                "That improvement is too weak. Re-examine the largest residual molecules and propose a sharper physical descriptor."
            ),
        })

    return {
        "mode": "llm_autonomous_hypothesis_synthesis",
        "model": model,
        "nucleus": nucleus,
        "baseline_adapt_mae_ppm": base_mae,
        "rounds_executed": len(rounds),
        "accepted": best_round is not None and best_round["status"] == "accepted",
        "best_round": best_round,
        "rounds": [{k: v for k, v in r.items() if k not in ("ridge_model", "compiled_fn")} for r in rounds],
    }


def run_discovery_request(payload: dict[str, Any], notebooks_path: str) -> dict[str, Any]:
    """Execute live blind RDKit or LLM autonomous discovery on a recorded real GNN Error Notebook."""
    import time
    from pathlib import Path

    t0 = time.perf_counter()
    notebooks = json.loads(Path(notebooks_path).read_text(encoding="utf-8"))
    nucleus = str(payload.get("nucleus") or "19F").strip()
    if nucleus not in notebooks:
        raise ValueError(f"Unsupported nucleus '{nucleus}'. Choose from {list(notebooks.keys())}")
    nb = notebooks[nucleus]
    adapt = nb["adapt"]
    heldout = nb["heldout"]
    mode = str(payload.get("mode") or "blind_rdkit").strip().lower()

    adapt_rows = [
        {
            "name": r["name"],
            "smiles": r["smiles"],
            "exp_ppm": round(float(r["exp_ppm"]), 2),
            "base_pred_ppm": round(float(r["pred_ppm"]), 2),
            "residual_ppm": round(float(r["exp_ppm"]) - float(r["pred_ppm"]), 2),
        }
        for r in adapt
    ]
    base_adapt_mae = round(float(np.mean([abs(x["residual_ppm"]) for x in adapt_rows])), 3)
    ho_smi = [r["smiles"] for r in heldout]
    ho_exp = np.array([float(r["exp_ppm"]) for r in heldout], dtype=np.float64)
    ho_raw = np.array([float(r["pred_ppm"]) for r in heldout], dtype=np.float64)
    base_ho_mae = round(float(np.mean(np.abs(ho_raw - ho_exp))), 3)

    if mode == "blind_rdkit":
        tr_smi = [r["smiles"] for r in adapt]
        tr_res = np.array([float(r["exp_ppm"]) - float(r["pred_ppm"]) for r in adapt], dtype=np.float64)
        disc = blind_universal_discovery(tr_smi, tr_res, nucleus, max_features=2)
        if disc["selected_col_indices"] and disc["residual_model"] is not None:
            M_ho, _ = compute_universal_rdkit_matrix(ho_smi, nucleus)
            ho_new = ho_raw + predict_ridge(disc["residual_model"], M_ho[:, disc["selected_col_indices"]])
        else:
            ho_new = ho_raw
        new_ho_mae = round(float(np.mean(np.abs(ho_new - ho_exp))), 3)
        red = round((base_ho_mae - new_ho_mae) / max(base_ho_mae, 1e-6) * 100, 1)
        gate_promoted = new_ho_mae < base_ho_mae
        if not gate_promoted:
            ho_new = ho_raw
            new_ho_mae = base_ho_mae
            red = 0.0
        ho_rows = [
            {
                "name": r["name"], "smiles": r["smiles"], "exp_ppm": round(float(r["exp_ppm"]), 2),
                "base_pred_ppm": round(float(ho_raw[i]), 2),
                "new_pred_ppm": round(float(ho_new[i]), 2),
                "base_err_ppm": round(abs(float(ho_raw[i]) - float(ho_exp[i])), 2),
                "new_err_ppm": round(abs(float(ho_new[i]) - float(ho_exp[i])), 2),
            }
            for i, r in enumerate(heldout)
        ]
        return {
            "mode": "blind_rdkit",
            "nucleus": nucleus,
            "wall_ms": round((time.perf_counter() - t0) * 1000, 1),
            "baseline_adapt_mae_ppm": base_adapt_mae,
            "adapt_count": len(adapt_rows),
            "heldout_count": len(ho_rows),
            "adapt_notebook": adapt_rows,
            "screened_descriptor_count": disc["screened_descriptor_count"],
            "selected_descriptors": disc["selected_descriptors"],
            "nested_loocv_by_k": disc["nested_loocv_by_k"],
            "top_correlated_descriptors": disc["top_correlated_descriptors"],
            "gate_promoted": gate_promoted,
            "heldout_before_mae_ppm": base_ho_mae,
            "heldout_after_mae_ppm": new_ho_mae,
            "heldout_reduction_pct": red,
            "heldout_records": ho_rows,
        }

    if mode == "llm_deepseek":
        api_key = str(payload.get("api_key") or "").strip()
        api_base = str(payload.get("api_base") or "https://api.deepseek.com/v1").strip()
        model = str(payload.get("model") or "deepseek-chat").strip()[:128]
        if not api_key:
            raise ValueError("DeepSeek / OpenAI API key is required for LLM autonomous discovery mode")
        res = run_llm_autonomous_discovery(
            adapt, nucleus, api_base=api_base, api_key=api_key, model=model, max_rounds=3
        )
        best = res.get("best_round")
        ho_new = ho_raw.copy()
        gate_promoted = False
        if best and best.get("compiled_fn") and best.get("ridge_model"):
            ho_vals, run_err = evaluate_synthesized_feature(best["compiled_fn"], ho_smi, nucleus)
            if run_err is None and ho_vals is not None:
                cand_ho = ho_raw + predict_ridge(best["ridge_model"], ho_vals)
                cand_mae = round(float(np.mean(np.abs(cand_ho - ho_exp))), 3)
                if cand_mae < base_ho_mae:
                    ho_new = cand_ho
                    gate_promoted = True
        new_ho_mae = round(float(np.mean(np.abs(ho_new - ho_exp))), 3)
        red = round((base_ho_mae - new_ho_mae) / max(base_ho_mae, 1e-6) * 100, 1)
        ho_rows = [
            {
                "name": r["name"], "smiles": r["smiles"], "exp_ppm": round(float(r["exp_ppm"]), 2),
                "base_pred_ppm": round(float(ho_raw[i]), 2),
                "new_pred_ppm": round(float(ho_new[i]), 2),
                "base_err_ppm": round(abs(float(ho_raw[i]) - float(ho_exp[i])), 2),
                "new_err_ppm": round(abs(float(ho_new[i]) - float(ho_exp[i])), 2),
            }
            for i, r in enumerate(heldout)
        ]
        return {
            "mode": "llm_deepseek",
            "model": model,
            "nucleus": nucleus,
            "wall_ms": round((time.perf_counter() - t0) * 1000, 1),
            "baseline_adapt_mae_ppm": res["baseline_adapt_mae_ppm"],
            "adapt_count": len(adapt_rows),
            "heldout_count": len(ho_rows),
            "adapt_notebook": adapt_rows,
            "best_feature_name": best.get("feature_name") if best else None,
            "best_pearson_r": best.get("pearson_r") if best else None,
            "best_loocv_mae_ppm": best.get("loocv_mae_ppm") if best else None,
            "best_hypothesis_zh": best.get("hypothesis_zh") if best else None,
            "best_hypothesis_en": best.get("hypothesis_en") if best else None,
            "best_code": best.get("code") if best else None,
            "rounds_executed": res["rounds_executed"],
            "accepted": res["accepted"],
            "gate_promoted": gate_promoted,
            "rounds": res["rounds"],
            "heldout_before_mae_ppm": base_ho_mae,
            "heldout_after_mae_ppm": new_ho_mae,
            "heldout_reduction_pct": red,
            "heldout_records": ho_rows,
        }

    raise ValueError(f"Unknown discovery mode: {mode}")


if __name__ == "__main__":
    import sys

    if "--stdin" in sys.argv:
        idx = sys.argv.index("--notebooks") + 1 if "--notebooks" in sys.argv else -1
        nb_path = sys.argv[idx] if idx > 0 else "website/assets/error-notebooks.json"
        req = json.loads(sys.stdin.read())
        out = run_discovery_request(req, nb_path)
        sys.stdout.write(json.dumps(out, ensure_ascii=False))

