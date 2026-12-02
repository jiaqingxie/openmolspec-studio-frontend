# Recursive Self-Improvement (RSI) in MindSpec

MindSpec (**书生·析微**) includes a **physical closed-loop Recursive Self-Improvement (RSI)** subsystem that turns molecular spectroscopy into a verifiable self-improving flywheel. Rather than relying on unconstrained language-model self-critique, every candidate structure or assignment is scored against exact chemical laws and MindSpec's forward spectroscopy predictors.

---

## Architecture Overview

```text
User Query / Experimental Spectrum
            │
            ▼
  MindSpec Agent Harness (MCP + LLM / Direct Harness)
            │  Proposes candidate SMILES + tool_trace
            ▼
  Physical Closed-Loop Verifier  [nmr.verify.closed_loop]
   ├─ R1 · Formula & Structural Validity (RDKit valence, canonicalization, IHD)
   ├─ R2 · ¹H Integral & Proton Conservation (exact H count & integration balance)
   └─ R3 · Forward-Simulation Round-Trip MAE (¹H / ¹³C shift alignment)
            │
            ├─ Reward < 0.78 ──► Structured Spectral Diagnostics ──► Agent Self-Correction
            └─ Reward ≥ 0.78 ──► Verified Trajectory Store (.runtime/rsi-trajectories.jsonl)
                                         │
                                         ▼
                     Rejection-Sampled SFT + DPO Preference Pairs
                                         │
                                         ▼
             Ascend 910B2 NPU (2× HCCL DDP) Incremental Fine-Tuning
                                         │
                                         ▼
                       Benchmark Gate ──► Hot Warm-Worker Reload
```

---

## Verifiable Reward Formulation

For any candidate SMILES and optional experimental constraints (`target_1h`, `target_13c`, `target_formula`, `target_protons`), `openmolspec.rsi.verify_closed_loop` computes a bounded composite reward $R \in [0, 1]$:

$$
R = w_1 R_1(\text{formula}) + w_2 R_2(\text{integral}) + w_3 R_3(\text{spectral})
$$

- **$R_1$ — Structural & Formula Exactness (`w₁ = 0.25`)**: Enforces RDKit sanitization, canonical SMILES, exact molecular formula match, and degree of unsaturation (IHD). If a target formula is supplied and mismatches, the total reward is capped at `0.35`.
- **$R_2$ — ¹H Proton Count & Integral Conservation (`w₂ = 0.25`)**: Compares candidate total protons against measured ¹H NMR integration (`exp(-|ΔH| / max(1, 0.25·H_target))`).
- **$R_3$ — Forward-Prediction Round-Trip Consistency (`w₃ = 0.50`)**: Simulates ¹H / ¹³C NMR shifts through MindSpec's warm predictors and computes optimal 1-to-1 peak matching MAE (`exp(-MAE_1H / 0.65)` and `exp(-MAE_13C / 6.0)`) weighted by peak-count agreement.
- **Pass Criterion**: `reward >= 0.78` and valid formula/structure (`passed = true`).

Every call returns human- and agent-readable `diagnostics` (e.g., exact MAE, proton mismatch, largest chemical-shift residual) so an LLM agent can immediately diagnose and refine its hypothesis on the next turn.

---

## Usage

### 1. Python SDK

```python
from openmolspec.rsi import verify_closed_loop

report = verify_closed_loop(
    "CC(=O)Oc1ccccc1C(=O)O",
    target_1h=[2.30, 7.17, 7.26, 7.33, 7.97, 12.83],
    target_formula="C9H8O4",
    target_protons=8,
    solvent="CDCl3",
)
print(report["reward"], report["passed"], report["diagnostics"])
```

### 2. MCP Tool (`spectra_verify_closed_loop`) & Online HTTP API

- **MCP Tool**: `spectra_verify_closed_loop(smiles, target_1h=..., target_13c=..., target_formula=..., target_protons=..., solvent=...)`
- **Online API Task**: `POST /api/runs` with `{"kind": "tool", "task": "nmr.verify.closed_loop", "inputs": {...}}`
- **Live Telemetry**: `GET /api/rsi/status` returns live verification count, pass rate, mean reward, and recent verified runs.

### 3. CLI Verification & Dataset Export for Ascend 910B2 NPU

```bash
# Run a closed-loop verification and append to .runtime/rsi-trajectories.jsonl
python scripts/run_rsi_loop.py --mode verify \
  --smiles "CC(=O)Oc1ccccc1C(=O)O" \
  --target-1h "2.30, 7.17, 7.26, 7.33, 7.97, 12.83" \
  --target-formula C9H8O4 \
  --target-protons 8

# Export Rejection-Sampled SFT (sft_verified.jsonl), DPO pairs (dpo_pairs.jsonl),
# and Ascend 910B2 HCCL training manifest
python scripts/run_rsi_loop.py --mode export \
  --log .runtime/rsi-trajectories.jsonl \
  --output .runtime/rsi-export
```

On Huawei Ascend 910B2 (`ailab-d`, 2× NPU), MindSpec's lightweight core checkpoints (`PeakSpectrumPredictor`, `SolutionShiftPredictor`, `TransPeakNet`, `Spec2Struct` — ~301 MB total, excluding large LLMs such as SpecMol/SpectraLLM) run natively via `torch_npu` + `HCCL` DDP (`scripts/env_ascend.sh`).

---

## Original Paradigm: Physics-Attributed Bi-Level SpecRSI

Rather than copying black-box workflow MCTS from drug discovery (e.g., MoLRSI), MindSpec leverages the unique **white-box chemical-physics attribution** and **forward–inverse symmetry** of molecular spectroscopy across four original pillars:

1. **White-Box Spectral Residual Attribution**: Diagnoses exact physical failure modes strictly on the adaptation set (e.g., `|r|=0.94` correlation between `¹⁹F` residuals and para-Hammett conjugated resonance), eliminating blind scalar trial-and-error.
2. **Bi-Level Workflow × Weight Co-Evolution**: Outer axis selects attribution-targeted physical operators via adaptation-set LOOCV (zero held-out leakage); inner axis runs residual-weighted L2-anchored micro-finetuning on Ascend 910B2 NPUs.
3. **Forward–Inverse Cycle-Consistency Self-Play**: Exploits the exact physical duality between inverse retrieval (`Spec2Struct`) and forward simulation (`13C-assigned`), doubling unseen drug Top-1 accuracy from `37.5% → 75.0%` **zero-shot (no training labels, no formula shortcut)**.
4. **Cross-Nucleus Physics Memory**: Stores transferable chemical-physics priors (`¹⁹F → ³¹P → ¹¹B → ²⁹Si → ¹H+¹³C`) rather than black-box engineering logs.

### 3-Way Ablation on Huawei Ascend 910B2 (`npu:0`)

Reproducible script: `scripts/run_spec_rsi_ablation_ascend.py` · Artifact: `website/assets/rsi-experiment.json` (`16.02 s` total, zero held-out leakage):

| Task | White-Box Attribution & Selected Operator | Baseline | Weight-Only RSI | **Bi-Level SpecRSI (Ours)** | NPU Time |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **¹⁹F NMR Forward** | `CONJUGATED_ELECTRONIC_DRIFT` (`\|r\|=0.94`)<br>Freeze Backbone + Long-Range Electronic Residual | `3.915 ppm` | `3.717 ppm` (`-5.1%`) | **`2.277 ppm` (`-41.8%` · 8.2× gain)**<br>Reward `0.7980` → **`0.8536`** | `3.56 s` |
| **³¹P NMR Forward** | `HIGH_LEVERAGE_SUBCLASS_ERROR`<br>Residual-Weighted NPU × Physics Residual Head | `1.690 ppm` | `0.593 ppm` (`-64.9%`) | **`0.493 ppm` (`-70.8%`)**<br>Reward `0.9073` → **`0.9703`** | `3.50 s` |
| **¹¹B NMR Forward** | `HETEROATOM_OXIDATION_BIAS`<br>Residual-Weighted NPU × Physics Residual Head | `0.734 ppm` | `0.188 ppm` (`-74.4%`) | **`0.250 ppm` (`-65.9%`)**<br>Reward `0.9372` → **`0.9771`** | `3.05 s` |
| **²⁹Si NMR Forward** | `HIGH_LEVERAGE_SUBCLASS_ERROR`<br>Residual-Weighted NPU × Physics Residual Head | `3.422 ppm` | `1.164 ppm` (`-66.0%`) | **`1.378 ppm` (`-59.7%`)**<br>Reward `0.7785` → **`0.8954`** | `4.07 s` |
| **¹H+¹³C Retrieval** | `CROSS_MODAL_ISOMER_COLLISION`<br>InfoNCE NPU × Forward ¹³C Cycle Re-Rank | MRR `0.5501`<br>Top-1 `37.5%` | MRR `0.9375`<br>Top-1 `87.5%` | **Zero-Shot Cycle**: MRR **`0.8333`** (`75.0%`)<br>**Bi-Level**: MRR **`0.9375`** (`+70.4%`, Top-3 `100%`) | `1.84 s` |
| **¹H+¹³C Hard Isomers**<br>*(32-mol gallery · zero-leakage)* | `EXACT_ISOMER_COLLISION`<br>Ascend InfoNCE × Symmetry-Aware ¹³C+¹H Cycle | MRR `0.2707`<br>Top-1 `12.5%` | MRR `0.5833`<br>Top-1 `25.0%` | **Zero-Shot Cycle**: MRR **`0.5996`** (`50.0%`)<br>**Co-Evolution**: MRR **`0.7500`** (**`+177.1%`**, Top-3 `100%`) | `1.85 s` |

### Hard Complex Natural Product & Exact-Formula Isomer Breakthrough (32-Mol Gallery · Ascend 910B2)

In `scripts/run_hard_hc_specrsi_ascend.py`, 8 poly-functional natural products & multi-ring drugs (MW 194–368 Da) are evaluated inside a **32-molecule gallery packed with exact-formula positional isomers** (Quercetin vs Morin `C15H10O7`, Scopoletin vs Isoscopoletin `C10H8O4`, Naproxen vs 1-naphthyl isomer `C14H14O3`, Diclofenac vs 2,4-/3,5-dichloro isomers `C14H11Cl2NO2`, Indomethacin vs 3-Cl/2-Cl isomers `C19H16ClNO4`, Resveratrol vs 2,4',5-trihydroxystilbene `C14H12O3`, Caffeine vs 1,3,9-trimethylxanthine `C8H10N4O2`, Curcumin keto-enol `C21H20O6`) under a **strict zero-leakage protocol** (fixed 12 epochs, adapt-calibrated cycle weight, RDKit `CanonicalRankAtoms` symmetry averaging, zero formula shortcuts):

| Complex Drug / Natural Product | Baseline Spec2Struct | Workflow-Only (Zero-Shot Cycle) | Model-Only (Ascend InfoNCE) | **SpecRSI (Co-Evolution)** | Cycle MAE |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Indomethacin** (`C19H16ClNO4`, 358 Da) | `#29 / 32` | `#29 / 32` | `#2 / 32` | **`#1 / 32` (+28 ranks!)** | `¹³C 1.64 / ¹H 0.11 ppm` |
| **Naproxen** (`C14H14O3`, 230 Da) | `#9 / 32` | `#2 / 32` | `#2 / 32` | **`#1 / 32` (beats exact isomer!)** | `¹³C 1.00 / ¹H 0.06 ppm` |
| **Quercetin** (`C15H10O7`, 302 Da) | `#16 / 32` | `#16 / 32` | `#3 / 32` | **`#2 / 32` (+14 ranks!)** | `¹³C 1.19 / ¹H 0.31 ppm` |
| **Diclofenac** (`C14H11Cl2NO2`, 296 Da) | `#11 / 32` | `#5 / 32` | `#2 / 32` | **`#2 / 32` (+9 ranks!)** | `¹³C 1.19 / ¹H 0.22 ppm` |
| **Scopoletin** (`C10H8O4`) | `#6 / 32` | **`#1 / 32`** | `#2 / 32` | **`#2 / 32`** | `¹³C 1.15 / ¹H 0.07 ppm` |
| **Caffeine** (`C8H10N4O2`) | `#2 / 32` | **`#1 / 32`** | **`#1 / 32`** | **`#1 / 32`** | `¹³C 1.19 / ¹H 0.38 ppm` |

> **Key Takeaway**: For both **Indomethacin** (`#29 → #1`) and **Naproxen** (`#9 → #1`), **neither** Workflow-Only (`#29`, `#2`) **nor** Model-Only (`#2`, `#2`) alone achieves Top-1; **only** SpecRSI Workflow × Model Co-Evolution cracks the exact-formula positional isomers and lifts overall MRR to **`0.7500`** (**`+177.1%`** over Baseline `0.2707`).
