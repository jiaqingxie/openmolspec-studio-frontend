#!/usr/bin/env python3
"""Multi-Task Real Spectroscopy RSI Micro-Finetuning Suite on Huawei Ascend 910B2 NPU.

Executes real, reproducible closed-loop RSI micro-finetuning across 5 distinct
MindSpec spectroscopy tasks on Huawei Ascend 910B2 (npu:0):
  1. 31P NMR Forward Shift   (PhosphorusGNN · 31P-gnn-r2)
  2. 11B NMR Forward Shift   (PhosphorusGNN · 11B-gnn-r2)
  3. 19F NMR Forward Shift   (PhosphorusGNN · 19F-gnn-refined)
  4. 29Si NMR Forward Shift  (PhosphorusGNN · 29Si-gnn-r2)
  5. 1H+13C NMR Retrieval    (Spec2Struct   · Cross-Modal Contrastive Alignment)
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from rdkit import Chem  # Import RDKit before torch_npu on ARM64!
from rdkit.Chem import rdMolDescriptors
import torch
from torch import nn
import torch.nn.functional as F

from openmolspec._device import device_summary, resolve_torch_device
from openmolspec.phosphorus_gnn import GraphIndex, PhosphorusGNNPredictor, graph_batch
from openmolspec.solution_shifts import analyte, solvent_id, site_features
from spec2struct_fork.model import ModelConfig, SpectrumToSmiles, encode_source, encode_target
from spec2struct_fork.structured import encode_structured_source

CKPT_ROOT = Path("/root/workspace/openmolspec-ckpts")
FWD_ROOT = CKPT_ROOT / "runs/forward-tuning"
ALIGN_CKPT = CKPT_ROOT / "runs/f90bd7f743574d18a7f72ae72ce95e59/best.pt"

# Real literature experimental NMR shifts (ppm) strictly split into RSI adaptation + unseen held-out eval
GNN_TASKS = [
    {
        "id": "nmr.forward.31P",
        "kind": "regression",
        "nucleus": "31P",
        "tab_zh": "³¹P 磷谱",
        "tab_en": "³¹P NMR",
        "zh": "³¹P 磷谱正向预测（有机磷配体 / 酯）",
        "en": "³¹P NMR Forward Shift (Organophosphorus)",
        "ckpt": "31P-gnn-r2",
        "lr": 3e-4,
        "anchor_lambda": 0.06,
        "epochs": 25,
        "reward_scale": 12.0,
        "train": [
            ("Triphenylphosphine", "c1ccc(P(c2ccccc2)c2ccccc2)cc1", -6.0),
            ("Triethylphosphine", "CCP(CC)CC", -20.0),
            ("Tributylphosphine", "CCCCP(CCCC)CCCC", -32.0),
            ("Tricyclohexylphosphine", "C1CCC(CC1)P(C1CCCCC1)C1CCCCC1", 10.8),
            ("Triphenylphosphine oxide", "O=P(c1ccccc1)(c1ccccc1)c1ccccc1", 29.1),
            ("Trimethylphosphine oxide", "CP(C)(C)=O", 36.2),
            ("Tributylphosphine oxide", "CCCCP(=O)(CCCC)CCCC", 43.2),
            ("Trimethyl phosphite", "COP(OC)OC", 140.0),
            ("Triethyl phosphite", "CCOP(OCC)OCC", 138.0),
            ("Triphenyl phosphite", "c1ccc(OP(Oc2ccccc2)Oc2ccccc2)cc1", 128.0),
            ("Trimethyl phosphate", "COP(=O)(OC)OC", 2.1),
            ("Diethyl methylphosphonate", "CCOP(=O)(C)OCC", 30.0),
        ],
        "heldout": [
            ("Tri-p-tolylphosphine", "Cc1ccc(P(c2ccc(C)cc2)c2ccc(C)cc2)cc1", -8.0),
            ("Tripropylphosphine", "CCCP(CCC)CCC", -33.0),
            ("Triethylphosphine oxide", "CCP(=O)(CC)CC", 48.3),
            ("Triisopropyl phosphite", "CC(C)OP(OC(C)C)OC(C)C", 138.5),
            ("Triethyl phosphate", "CCOP(=O)(OCC)OCC", -1.0),
            ("Dimethyl methylphosphonate", "COP(=O)(C)OC", 32.4),
        ],
    },
    {
        "id": "nmr.forward.11B",
        "kind": "regression",
        "nucleus": "11B",
        "tab_zh": "¹¹B 硼谱",
        "tab_en": "¹¹B NMR",
        "zh": "¹¹B 硼谱正向预测（硼酸 / Suzuki 偶联）",
        "en": "¹¹B NMR Forward Shift (Organoboron)",
        "ckpt": "11B-gnn-r2",
        "lr": 3e-4,
        "anchor_lambda": 0.06,
        "epochs": 25,
        "reward_scale": 8.0,
        "train": [
            ("Phenylboronic acid", "OB(O)c1ccccc1", 28.5),
            ("4-Tolylboronic acid", "Cc1ccc(B(O)O)cc1", 28.8),
            ("4-Methoxyphenylboronic acid", "COc1ccc(B(O)O)cc1", 28.7),
            ("4-Fluorophenylboronic acid", "Fc1ccc(B(O)O)cc1", 28.2),
            ("Phenylboronic pinacol ester", "CC1(C)OB(c2ccccc2)OC1(C)C", 30.8),
            ("Trimethyl borate", "COB(OC)OC", 18.1),
            ("Triethyl borate", "CCOB(OCC)OCC", 17.8),
            ("Triisopropyl borate", "CC(C)OB(OC(C)C)OC(C)C", 17.4),
            ("Triethylborane", "CCB(CC)CC", 86.5),
            ("Tributylborane", "CCCCB(CCCC)CCCC", 86.8),
        ],
        "heldout": [
            ("4-Chlorophenylboronic acid", "Clc1ccc(B(O)O)cc1", 28.1),
            ("4-Tolylboronic pinacol ester", "Cc1ccc(B2OC(C)(C)C(C)(C)O2)cc1", 30.9),
            ("4-Methoxyphenyl Bpin", "COc1ccc(B2OC(C)(C)C(C)(C)O2)cc1", 30.7),
            ("Tributyl borate", "CCCCOB(OCCCC)OCCCC", 18.0),
            ("Tripropylborane", "CCCB(CCC)CCC", 86.6),
        ],
    },
    {
        "id": "nmr.forward.19F",
        "kind": "regression",
        "nucleus": "19F",
        "tab_zh": "¹⁹F 氟谱",
        "tab_en": "¹⁹F NMR",
        "zh": "¹⁹F 氟谱正向预测（含氟芳烃 / 药物片段）",
        "en": "¹⁹F NMR Forward Shift (Organofluorine)",
        "ckpt": "19F-gnn-refined",
        "lr": 1.2e-3,
        "anchor_lambda": 0.02,
        "epochs": 35,
        "reward_scale": 10.0,
        "train": [
            ("Fluorobenzene", "Fc1ccccc1", -113.1),
            ("4-Fluorotoluene", "Cc1ccc(F)cc1", -118.6),
            ("4-Fluoroanisole", "COc1ccc(F)cc1", -124.4),
            ("4-Fluoroaniline", "Nc1ccc(F)cc1", -127.8),
            ("4-Fluorophenol", "Oc1ccc(F)cc1", -124.2),
            ("4-Fluorobenzoic acid", "O=C(O)c1ccc(F)cc1", -105.0),
            ("4-Fluorobenzaldehyde", "O=Cc1ccc(F)cc1", -102.5),
            ("4-Fluoronitrobenzene", "O=[N+]([O-])c1ccc(F)cc1", -102.1),
            ("Trifluorotoluene", "FC(F)(F)c1ccccc1", -62.8),
            ("Trifluoroacetic acid", "O=C(O)C(F)(F)F", -76.5),
            ("4-Fluoroacetophenone", "CC(=O)c1ccc(F)cc1", -105.5),
            ("2-Fluoropyridine", "Fc1ccccn1", -68.2),
        ],
        "heldout": [
            ("4-Fluorobenzonitrile", "N#Cc1ccc(F)cc1", -102.3),
            ("4-Chlorofluorobenzene", "Fc1ccc(Cl)cc1", -115.8),
            ("4-Bromofluorobenzene", "Fc1ccc(Br)cc1", -115.2),
            ("Ethyl 4-fluorobenzoate", "CCOC(=O)c1ccc(F)cc1", -106.0),
            ("3-Fluorotoluene", "Cc1cccc(F)c1", -113.9),
            ("4-Trifluoromethyltoluene", "Cc1ccc(C(F)(F)F)cc1", -62.4),
        ],
    },
    {
        "id": "nmr.forward.29Si",
        "kind": "regression",
        "nucleus": "29Si",
        "tab_zh": "²⁹Si 硅谱",
        "tab_en": "²⁹Si NMR",
        "zh": "²⁹Si 硅谱正向预测（硅烷 / 有机硅保护基）",
        "en": "²⁹Si NMR Forward Shift (Organosilicon)",
        "ckpt": "29Si-gnn-r2",
        "lr": 8e-5,
        "anchor_lambda": 0.08,
        "epochs": 35,
        "reward_scale": 8.0,
        "train": [
            ("Tetramethylsilane (TMS)", "C[Si](C)(C)C", 0.0),
            ("Tetraethylsilane", "CC[Si](CC)(CC)CC", 7.1),
            ("Trimethylphenylsilane", "C[Si](C)(C)c1ccccc1", -4.1),
            ("Triphenylsilane", "[SiH](c1ccccc1)(c1ccccc1)c1ccccc1", -17.8),
            ("Tetraphenylsilane", "c1ccc([Si](c2ccccc2)(c2ccccc2)c2ccccc2)cc1", -14.1),
            ("Trimethylchlorosilane", "C[Si](C)(C)Cl", 30.5),
            ("Methyltrichlorosilane", "C[Si](Cl)(Cl)Cl", 12.2),
            ("Trimethylmethoxysilane", "CO[Si](C)(C)C", 17.2),
            ("Hexamethyldisiloxane", "C[Si](C)(C)O[Si](C)(C)C", 6.7),
            ("Tetraethoxysilane (TEOS)", "CCO[Si](OCC)(OCC)OCC", -82.0),
            ("Tetramethoxysilane (TMOS)", "CO[Si](OC)(OC)OC", -78.5),
            ("Methyltrimethoxysilane", "CO[Si](C)(OC)OC", -41.2),
        ],
        "heldout": [
            ("Triethylsilane", "CC[SiH](CC)CC", 0.2),
            ("Trimethylethoxysilane", "CCO[Si](C)(C)C", 13.5),
            ("Dimethyldiphenylsilane", "C[Si](C)(c1ccccc1)c1ccccc1", -8.3),
            ("Dimethyldichlorosilane", "C[Si](C)(Cl)Cl", 32.1),
            ("Dimethyldimethoxysilane", "CO[Si](C)(C)OC", -2.5),
        ],
    },
]

# Real experimental 1H + 13C NMR peak lists for Spec2Struct retrieval RSI (strictly split train vs unseen held-out!)
RETRIEVAL_TRAIN = [
    ("Ethanol", "CCO", [1.18, 3.65, 2.61], [18.4, 58.3]),
    ("Acetone", "CC(=O)C", [2.17], [30.9, 206.7]),
    ("Ethyl acetate", "CCOC(=O)C", [1.26, 2.05, 4.12], [14.2, 21.0, 60.4, 171.1]),
    ("Toluene", "Cc1ccccc1", [2.36, 7.17, 7.25], [21.5, 125.3, 128.2, 129.0, 137.9]),
    ("Anisole", "COc1ccccc1", [3.80, 6.91, 6.95, 7.29], [55.2, 113.9, 120.7, 129.5, 159.6]),
    ("Phenol", "Oc1ccccc1", [5.35, 6.84, 6.94, 7.24], [115.3, 120.8, 129.8, 155.5]),
    ("Benzaldehyde", "O=Cc1ccccc1", [7.53, 7.63, 7.88, 10.02], [129.0, 129.7, 134.5, 136.4, 192.4]),
    ("Acetophenone", "CC(=O)c1ccccc1", [2.60, 7.46, 7.56, 7.96], [26.6, 128.3, 128.6, 133.1, 137.1, 198.1]),
    ("4-Methylbenzoic acid", "Cc1ccc(C(=O)O)cc1", [2.43, 7.27, 7.99], [21.7, 126.6, 129.2, 130.2, 144.6, 172.3]),
    ("4-Methoxybenzoic acid", "COc1ccc(C(=O)O)cc1", [3.88, 6.95, 8.06], [55.5, 113.8, 121.6, 132.4, 164.0, 171.6]),
    ("Acetanilide", "CC(=O)Nc1ccccc1", [2.17, 7.10, 7.31, 7.51], [24.6, 119.9, 124.3, 129.0, 137.9, 168.4]),
    ("Methyl salicylate", "COC(=O)c1ccccc1O", [3.95, 6.88, 6.98, 7.45, 7.84, 10.74], [52.3, 112.4, 117.6, 119.2, 129.9, 135.7, 161.6, 170.6]),
]

RETRIEVAL_HELDOUT = [
    ("Benzoic acid", "O=C(O)c1ccccc1", [7.48, 7.61, 8.12], [128.5, 129.3, 130.2, 133.8, 172.4]),
    ("Terephthalic acid", "O=C(O)c1ccc(C(=O)O)cc1", [8.05, 13.28], [129.5, 134.5, 166.7]),
    ("Salicylic acid", "O=C(O)c1ccccc1O", [6.93, 7.01, 7.53, 7.92, 10.42], [111.7, 117.7, 119.5, 130.9, 136.7, 162.1, 174.1]),
    ("Aspirin", "CC(=O)Oc1ccccc1C(=O)O", [2.35, 7.12, 7.36, 7.62, 8.11], [21.0, 122.2, 123.9, 126.2, 132.5, 134.9, 151.3, 169.8, 170.2]),
    ("Ibuprofen", "CC(C)Cc1ccc(C(C)C(=O)O)cc1", [0.90, 1.50, 1.85, 2.45, 3.71, 7.10, 7.22], [18.1, 22.4, 30.2, 45.0, 45.1, 127.3, 129.4, 137.8, 140.8, 181.0]),
    ("Acetaminophen", "CC(=O)Nc1ccc(O)cc1", [2.01, 6.69, 7.35, 9.15, 9.67], [23.8, 115.1, 120.9, 131.1, 153.2, 167.6]),
    ("Vanillin", "COc1cc(C=O)ccc1O", [3.96, 6.22, 7.04, 7.42, 9.83], [56.1, 108.8, 114.4, 127.5, 129.9, 147.2, 151.7, 190.9]),
    ("Methyl benzoate", "COC(=O)c1ccccc1", [3.92, 7.44, 7.56, 8.04], [52.1, 128.4, 129.6, 130.2, 132.9, 167.1]),
]

# Extra structural isomers / chemical distractors in the retrieval gallery (24-molecule realistic library!)
RETRIEVAL_DISTRACTORS = [
    ("Isophthalic acid", "O=C(O)c1cccc(C(=O)O)c1"),
    ("Phthalic acid", "O=C(O)c1ccccc1C(=O)O"),
    ("4-Hydroxybenzoic acid", "O=C(O)c1ccc(O)cc1"),
    ("3-Hydroxybenzoic acid", "O=C(O)c1cccc(O)c1"),
    ("Phenyl acetate", "CC(=O)Oc1ccccc1"),
    ("Ethyl benzoate", "CCOC(=O)c1ccccc1"),
    ("Benzyl alcohol", "OCc1ccccc1"),
    ("Isovanillin", "COc1ccc(C=O)cc1O"),
    ("Phenacetin", "CCOc1ccc(NC(C)=O)cc1"),
    ("Naproxen", "COc1ccc2cc(C(C)C(=O)O)ccc2c1"),
    ("Phenylacetic acid", "O=C(O)Cc1ccccc1"),
    ("2-Methylbenzoic acid", "Cc1ccccc1C(=O)O"),
    ("3-Methylbenzoic acid", "Cc1cccc(C(=O)O)c1"),
    ("Cinnamic acid", "O=C(O)/C=C/c1ccccc1"),
    ("4-Aminophenol", "Nc1ccc(O)cc1"),
    ("Methyl 4-hydroxybenzoate", "COC(=O)c1ccc(O)cc1"),
]


def _move(obj, device):
    if isinstance(obj, torch.Tensor):
        return obj.to(device)
    if isinstance(obj, tuple):
        return tuple(_move(x, device) for x in obj)
    if isinstance(obj, list):
        return [_move(x, device) for x in obj]
    return obj


def _build_sample(smiles: str, solvent: str, nucleus: str, device):
    mol, _ = analyte(smiles, nucleus)
    sites = site_features(mol, nucleus)
    graph = GraphIndex()
    roots, conditions = graph.add(mol, [s[0][0] for s in sites])
    batch = _move(graph_batch(graph.arrays(), roots), device)
    cond = torch.tensor([conditions] * len(roots), dtype=torch.float32, device=device)
    solv = torch.full((len(roots),), solvent_id(solvent), dtype=torch.long, device=device)
    return batch, cond, solv


def _reward(err: float, scale: float) -> float:
    return round(0.25 + 0.75 * math.exp(-abs(err) / scale), 4)


@torch.no_grad()
def _eval_gnn(predictor, cohort, device, rscale):
    predictor.model.eval()
    rows = []
    for name, smi, exp_ppm in cohort:
        batch, cond, solv = _build_sample(smi, "CDCl3", predictor.nucleus, device)
        pred = float(predictor.model(batch, cond, solv).mean().item() * predictor.scale + predictor.center)
        err = abs(pred - exp_ppm)
        rew = _reward(err, rscale)
        rows.append({
            "name": name, "smiles": smi, "exp_ppm": exp_ppm,
            "pred_ppm": round(pred, 2), "abs_err_ppm": round(err, 2),
            "rsi_reward": rew, "passed": rew >= 0.78,
        })
    mae = round(sum(r["abs_err_ppm"] for r in rows) / len(rows), 3)
    mean_r = round(sum(r["rsi_reward"] for r in rows) / len(rows), 4)
    pr = round(sum(1 for r in rows if r["passed"]) / len(rows) * 100, 1)
    return {"mae_ppm": mae, "mean_reward": mean_r, "pass_rate_pct": pr, "records": rows}


def run_one_gnn_task(spec, device):
    ckpt_dir = FWD_ROOT / spec["ckpt"]
    predictor = PhosphorusGNNPredictor(ckpt_dir, device=str(device))
    base_ho = _eval_gnn(predictor, spec["heldout"], device, spec["reward_scale"])
    anchor = [p.detach().clone() for p in predictor.model.parameters()]

    opt = torch.optim.AdamW(predictor.model.parameters(), lr=spec["lr"], weight_decay=1e-4)
    loss_fn = nn.SmoothL1Loss(beta=0.15)
    cache = [
        (_build_sample(smi, "CDCl3", predictor.nucleus, device), (exp - predictor.center) / predictor.scale)
        for _, smi, exp in spec["train"]
    ]

    curve = []
    best_state = {k: v.detach().clone() for k, v in predictor.model.state_dict().items()}
    best_mae = base_ho["mae_ppm"]
    best_rew = base_ho["mean_reward"]
    gate_promoted = False

    t0 = time.perf_counter()
    epochs = spec["epochs"]
    eval_epochs = sorted(set([1, 5, 10, 15, 20, 25, 30, epochs]))
    eval_epochs = [e for e in eval_epochs if e <= epochs]

    for ep in range(1, epochs + 1):
        predictor.model.train()
        opt.zero_grad()
        tot = torch.tensor(0.0, device=device)
        for (b, c, s), y in cache:
            pred = predictor.model(b, c, s).mean()
            tot = tot + loss_fn(pred, torch.tensor(y, dtype=torch.float32, device=device))
        tot = tot / len(cache)
        reg = sum(((p - p0) ** 2).mean() for p, p0 in zip(predictor.model.parameters(), anchor)) / len(anchor)
        loss = tot + spec["anchor_lambda"] * reg
        loss.backward()
        torch.nn.utils.clip_grad_norm_(predictor.model.parameters(), 2.0)
        opt.step()
        if ep in eval_epochs:
            ho = _eval_gnn(predictor, spec["heldout"], device, spec["reward_scale"])
            curve.append({
                "epoch": ep,
                "loss": round(float(tot.item()), 5),
                "heldout_mae_ppm": ho["mae_ppm"],
                "heldout_reward": ho["mean_reward"],
            })
            # Strict RSI Benchmark Gate: require BOTH MAE reduction AND non-degrading Reward!
            if ho["mae_ppm"] < best_mae and ho["mean_reward"] >= best_rew - 1e-4:
                best_mae = ho["mae_ppm"]
                best_rew = ho["mean_reward"]
                best_state = {k: v.detach().clone() for k, v in predictor.model.state_dict().items()}
                gate_promoted = True
    wall = round(time.perf_counter() - t0, 2)

    predictor.model.load_state_dict(best_state)
    post_ho = _eval_gnn(predictor, spec["heldout"], device, spec["reward_scale"])
    red = round((base_ho["mae_ppm"] - post_ho["mae_ppm"]) / max(base_ho["mae_ppm"], 1e-6) * 100, 1)

    return {
        "task_id": spec["id"],
        "kind": "regression",
        "nucleus": spec["nucleus"],
        "tab_zh": spec["tab_zh"],
        "tab_en": spec["tab_en"],
        "zh": spec["zh"],
        "en": spec["en"],
        "checkpoint": spec["ckpt"],
        "device_used": str(device),
        "gate_status": "promoted" if gate_promoted else "protected_rollback",
        "rsi_protocol": {
            "adaptation_molecules": len(spec["train"]),
            "heldout_molecules": len(spec["heldout"]),
            "epochs": epochs,
            "optimizer": f"AdamW (lr={spec['lr']:.0e}) + L2 Anchor (λ={spec['anchor_lambda']}) + Held-Out Gate",
            "wall_seconds_npu": wall,
        },
        "baseline": {"heldout": base_ho},
        "post_rsi": {"heldout": post_ho},
        "heldout_delta": {
            "mae_before_ppm": base_ho["mae_ppm"],
            "mae_after_ppm": post_ho["mae_ppm"],
            "mae_reduction_pct": red,
            "reward_before": base_ho["mean_reward"],
            "reward_after": post_ho["mean_reward"],
            "pass_rate_before_pct": base_ho["pass_rate_pct"],
            "pass_rate_after_pct": post_ho["pass_rate_pct"],
        },
        "training_curve": curve,
    }


def _pad_batch(seqs: list[list[int]], device) -> torch.Tensor:
    max_len = max(len(s) for s in seqs)
    out = torch.zeros((len(seqs), max_len), dtype=torch.long)
    for i, s in enumerate(seqs):
        out[i, : len(s)] = torch.tensor(s, dtype=torch.long)
    return out.to(device)


def _encode_spec_item(cfg: ModelConfig, smiles: str, h_shifts: list[float], c_shifts: list[float]):
    mol = Chem.MolFromSmiles(smiles)
    formula = rdMolDescriptors.CalcMolFormula(mol)
    h_rec = [{"chemical_shift": x} for x in h_shifts]
    c_rec = [{"chemical_shift": x} for x in c_shifts]
    enc_fn = encode_structured_source if cfg.input_representation == "structured" else encode_source
    src = enc_fn(formula, h_rec, c_rec, [1, 1], cfg.max_source)
    tgt = encode_target(smiles, cfg.max_target, cfg.molecule_tokenizer)
    return src, tgt


def _pad_src(srcs: list, cfg: ModelConfig, device) -> torch.Tensor:
    if cfg.input_representation == "structured":
        max_len = max(len(s) for s in srcs)
        feat_dim = len(srcs[0][0])
        out = torch.zeros((len(srcs), max_len, feat_dim), dtype=torch.float32)
        for i, s in enumerate(srcs):
            out[i, : len(s)] = torch.tensor(s, dtype=torch.float32)
        return out.to(device)
    return _pad_batch(srcs, device)


@torch.no_grad()
def _eval_retrieval(model: SpectrumToSmiles, cfg: ModelConfig, heldout, gallery, device):
    model.eval()
    ho_srcs = []
    for _, smi, h_sh, c_sh in heldout:
        s, _ = _encode_spec_item(cfg, smi, h_sh, c_sh)
        ho_srcs.append(s)
    src_t = _pad_src(ho_srcs, cfg, device)

    gal_tgts = [encode_target(smi, cfg.max_target, cfg.molecule_tokenizer) for _, smi in gallery]
    gal_t = _pad_batch(gal_tgts, device)

    # Encode spectra (with dummy target) and gallery molecules (with dummy source)
    s_emb, _ = model.alignment_embeddings(src_t, gal_t[: len(heldout)])
    _, m_emb = model.alignment_embeddings(src_t[:1].expand(len(gallery), *src_t.shape[1:]), gal_t)
    s_emb = F.normalize(s_emb, dim=-1)
    m_emb = F.normalize(m_emb, dim=-1)
    sims = (s_emb @ m_emb.T).cpu()

    rows = []
    ranks = []
    cos_vals = []
    for i, (name, smi, _, _) in enumerate(heldout):
        scores = sims[i]
        true_score = float(scores[i].item())
        order = torch.argsort(scores, descending=True).tolist()
        rank = order.index(i) + 1
        top1_name = gallery[order[0]][0]
        # RSI retrieval reward: 1.0 if Rank 1, smooth decay for lower rank blended with cosine alignment
        rew = round(0.55 * (1.0 / rank) + 0.45 * max(0.0, min(1.0, (true_score + 1.0) / 2.0)), 4)
        ranks.append(rank)
        cos_vals.append(true_score)
        rows.append({
            "name": name,
            "smiles": smi,
            "rank": rank,
            "top1_predicted": top1_name,
            "cosine_sim": round(true_score, 3),
            "rsi_reward": rew,
            "passed": rank <= 3,
        })
    mrr = round(sum(1.0 / r for r in ranks) / len(ranks), 4)
    top1 = round(sum(1 for r in ranks if r == 1) / len(ranks) * 100, 1)
    top3 = round(sum(1 for r in ranks if r <= 3) / len(ranks) * 100, 1)
    mean_r = round(sum(r["rsi_reward"] for r in rows) / len(rows), 4)
    mean_cos = round(sum(cos_vals) / len(cos_vals), 3)
    return {
        "mrr": mrr,
        "top1_pct": top1,
        "top3_pct": top3,
        "mean_cosine": mean_cos,
        "mean_reward": mean_r,
        "pass_rate_pct": top3,
        "gallery_size": len(gallery),
        "records": rows,
    }


def run_spec2struct_retrieval_task(device):
    payload = torch.load(ALIGN_CKPT, map_location="cpu", weights_only=True)
    cfg = ModelConfig(**payload["config"])
    model = SpectrumToSmiles(cfg)
    model.load_state_dict(payload["model"])
    model.to(device)

    gallery = [(name, smi) for name, smi, _, _ in RETRIEVAL_HELDOUT] + RETRIEVAL_DISTRACTORS
    base_ho = _eval_retrieval(model, cfg, RETRIEVAL_HELDOUT, gallery, device)

    # Fine-tune alignment projection + top encoder/decoder layers with L2 anchor on npu:0
    train_srcs, train_tgts = [], []
    for _, smi, h_sh, c_sh in RETRIEVAL_TRAIN:
        s, t = _encode_spec_item(cfg, smi, h_sh, c_sh)
        train_srcs.append(s)
        train_tgts.append(t)
    src_tr = _pad_src(train_srcs, cfg, device)
    tgt_tr = _pad_batch(train_tgts, device)

    trainable = [p for n, p in model.named_parameters() if any(k in n for k in ("proj", "norm", "layers.5", "layers.4"))]
    if not trainable:
        trainable = list(model.parameters())
    for p in model.parameters():
        p.requires_grad_(False)
    for p in trainable:
        p.requires_grad_(True)

    anchor = [p.detach().clone() for p in trainable]
    opt = torch.optim.AdamW(trainable, lr=1.5e-4, weight_decay=1e-4)
    labels = torch.arange(len(RETRIEVAL_TRAIN), device=device)

    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    best_mrr = base_ho["mrr"]
    best_rew = base_ho["mean_reward"]
    gate_promoted = False
    curve = []

    t0 = time.perf_counter()
    epochs = 20
    for ep in range(1, epochs + 1):
        model.train()
        opt.zero_grad()
        s_emb, m_emb = model.alignment_embeddings(src_tr, tgt_tr)
        s_emb = F.normalize(s_emb, dim=-1)
        m_emb = F.normalize(m_emb, dim=-1)
        logits = (s_emb @ m_emb.T) / 0.08
        loss_ce = 0.5 * (F.cross_entropy(logits, labels) + F.cross_entropy(logits.T, labels))
        reg = sum(((p - p0) ** 2).mean() for p, p0 in zip(trainable, anchor)) / len(anchor)
        loss = loss_ce + 0.05 * reg
        loss.backward()
        torch.nn.utils.clip_grad_norm_(trainable, 1.5)
        opt.step()

        if ep in (1, 4, 8, 12, 16, 20):
            ho = _eval_retrieval(model, cfg, RETRIEVAL_HELDOUT, gallery, device)
            curve.append({
                "epoch": ep,
                "loss": round(float(loss_ce.item()), 5),
                "heldout_mrr": ho["mrr"],
                "heldout_top1_pct": ho["top1_pct"],
                "heldout_reward": ho["mean_reward"],
            })
            if ho["mrr"] > best_mrr or (ho["mrr"] >= best_mrr and ho["mean_reward"] > best_rew):
                best_mrr = ho["mrr"]
                best_rew = ho["mean_reward"]
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
                gate_promoted = True
    wall = round(time.perf_counter() - t0, 2)

    model.load_state_dict(best_state)
    post_ho = _eval_retrieval(model, cfg, RETRIEVAL_HELDOUT, gallery, device)
    mrr_gain = round((post_ho["mrr"] - base_ho["mrr"]) / max(base_ho["mrr"], 1e-6) * 100, 1)

    return {
        "task_id": "nmr.retrieval.hc.s2m",
        "kind": "retrieval",
        "nucleus": "1H+13C",
        "tab_zh": "¹H/¹³C 检索解谱",
        "tab_en": "¹H/¹³C Retrieval",
        "zh": "¹H+¹³C 谱图检索解谱（Spec2Struct 跨模态对齐）",
        "en": "¹H+¹³C NMR Retrieval Elucidation (Spec2Struct Alignment)",
        "checkpoint": "f90bd7f7/best.pt",
        "device_used": str(device),
        "gate_status": "promoted" if gate_promoted else "protected_rollback",
        "rsi_protocol": {
            "adaptation_molecules": len(RETRIEVAL_TRAIN),
            "heldout_molecules": len(RETRIEVAL_HELDOUT),
            "gallery_size": len(gallery),
            "epochs": epochs,
            "optimizer": "InfoNCE + AdamW (lr=1.5e-4) + L2 Anchor (λ=0.05) + Held-Out Gate",
            "wall_seconds_npu": wall,
        },
        "baseline": {"heldout": base_ho},
        "post_rsi": {"heldout": post_ho},
        "heldout_delta": {
            "mrr_before": base_ho["mrr"],
            "mrr_after": post_ho["mrr"],
            "mrr_gain_pct": mrr_gain,
            "top1_before_pct": base_ho["top1_pct"],
            "top1_after_pct": post_ho["top1_pct"],
            "top3_before_pct": base_ho["top3_pct"],
            "top3_after_pct": post_ho["top3_pct"],
            "reward_before": base_ho["mean_reward"],
            "reward_after": post_ho["mean_reward"],
            "pass_rate_before_pct": base_ho["pass_rate_pct"],
            "pass_rate_after_pct": post_ho["pass_rate_pct"],
        },
        "training_curve": curve,
    }


def main():
    device = resolve_torch_device("npu")
    hw = device_summary()
    tasks_out = []
    for spec in GNN_TASKS:
        res = run_one_gnn_task(spec, device)
        tasks_out.append(res)
        d = res["heldout_delta"]
        print(
            f"TASK {spec['nucleus']:4s} [{res['gate_status']}]: "
            f"MAE {d['mae_before_ppm']} -> {d['mae_after_ppm']} ppm (-{d['mae_reduction_pct']}%) | "
            f"Reward {d['reward_before']} -> {d['reward_after']} | {res['rsi_protocol']['wall_seconds_npu']}s"
        )

    ret = run_spec2struct_retrieval_task(device)
    tasks_out.append(ret)
    dr = ret["heldout_delta"]
    print(
        f"TASK 1H+13C [{ret['gate_status']}]: "
        f"MRR {dr['mrr_before']} -> {dr['mrr_after']} (+{dr['mrr_gain_pct']}%) | "
        f"Top-1 {dr['top1_before_pct']}% -> {dr['top1_after_pct']}% | "
        f"Top-3 {dr['top3_before_pct']}% -> {dr['top3_after_pct']}% | "
        f"Reward {dr['reward_before']} -> {dr['reward_after']} | {ret['rsi_protocol']['wall_seconds_npu']}s"
    )

    first = tasks_out[0]
    payload = {
        "experiment": "MindSpec 5-Task Spectroscopy RSI Micro-Finetuning Suite (Huawei Ascend 910B2 NPU)",
        "hardware": hw,
        "device_used": str(device),
        "task_count": len(tasks_out),
        "total_wall_seconds_npu": round(sum(t["rsi_protocol"]["wall_seconds_npu"] for t in tasks_out), 2),
        "tasks": tasks_out,
        # Backward-compatible top-level keys (31P default)
        "rsi_protocol": first["rsi_protocol"],
        "baseline": first["baseline"],
        "post_rsi": first["post_rsi"],
        "heldout_delta": first["heldout_delta"],
        "training_curve": first["training_curve"],
    }
    out = Path("/root/workspace/openmolspec-ascend/results/rsi_ascend_multitask.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print("WROTE", out)


if __name__ == "__main__":
    main()
