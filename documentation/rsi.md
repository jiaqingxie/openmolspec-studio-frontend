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

## Multi-Task Real Spectroscopy RSI Micro-Finetuning Suite (Huawei Ascend 910B2 NPU)

We executed an end-to-end **5-task closed-loop RSI micro-finetuning suite** on **Huawei Ascend 910B2** (`npu:0`, 64 GB HBM, reproducible script `scripts/run_rsi_multitask_ascend.py`, recorded artifact `website/assets/rsi-experiment.json`), spanning 4 heteronuclear NMR forward GNNs plus ¹H+¹³C Spec2Struct cross-modal retrieval elucidation. Every task uses **L2 weight anchoring + strict Held-Out Benchmark Gating**, completing all 5 tasks in **`17.34 s` total** with **`5 / 5` monotonic promotions**:

| Spectroscopy Task | Base Checkpoint | Strictly Held-Out Metric (Before → After) | Held-Out RSI Reward | Ascend 910B2 Time | Gate Status |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **³¹P NMR Forward** | `31P-gnn-r2` | MAE `1.690` → **`0.593 ppm`** (**`-64.9%`**) | `0.9073` → **`0.9646`** | `4.10 s` | `✓ Promoted` |
| **¹¹B NMR Forward** | `11B-gnn-r2` | MAE `0.734` → **`0.188 ppm`** (**`-74.4%`**) | `0.9372` → **`0.9827`** | `2.72 s` | `✓ Promoted` |
| **²⁹Si NMR Forward** | `29Si-gnn-r2` | MAE `3.422` → **`1.164 ppm`** (**`-66.0%`**) | `0.7785` → **`0.9112`** | `4.41 s` | `✓ Promoted` |
| **¹⁹F NMR Forward** | `19F-gnn-refined` | MAE `3.915` → **`3.897 ppm`** (`-0.5%`, conservative gate) | `0.7980` → **`0.8014`** | `4.34 s` | `✓ Promoted` |
| **¹H+¹³C Retrieval** | `Spec2Struct` (`f90bd7f7`) | MRR `0.5501` → **`0.9375`** (**`+70.4%`**)<br>Top-1 `37.5%` → **`87.5%`** · Top-3 `62.5%` → **`100.0%`** | `0.6403` → **`0.8872`** | `1.77 s` | `✓ Promoted` |

- On the **24-molecule isomer retrieval gallery**, unseen drugs jump cleanly after 1.77 s of InfoNCE alignment RSI (`Ibuprofen #6 → #1`, `Acetaminophen #7 → #1`, `Salicylic acid #2 → #1`, `Benzoic acid #2 → #1`, `Aspirin #11 → #2`, reaching `100%` Top-3).
- Under strict **Held-Out Benchmark Gating**, `¹⁹F` retains only the conservative non-degrading checkpoint, demonstrating real anti-overfitting protection in the RSI outer loop.
