# MindSpec（书生·析微）递归自进化闭环（RSI）

MindSpec（**书生·析微**）内置了基于物理与波谱约束的 **递归自进化（Recursive Self-Improvement, RSI）闭环系统**。不同于缺乏外部约束的纯语言模型自反思，MindSpec 将每一次候选分子提出与谱峰指认都锚定在 **可验证的化学物理规律** 与 **正向波谱模拟误差** 上，形成高质量、零幻觉的持续进化飞轮。

---

## 系统闭环架构

```text
用户需求 / 实验实测波谱（¹H / ¹³C / 积分 / 分子式）
                      │
                      ▼
       MindSpec Agent Harness（MCP 工具 + 智能体策略）
                      │  提出候选分子 SMILES 与调用轨迹
                      ▼
     物理闭环验证器 Verifier [nmr.verify.closed_loop]
      ├─ R1 · 结构与分子式守恒（RDKit 价态校验、规范化、不饱和度 IHD）
      ├─ R2 · ¹H 质子总数与积分守恒（核对实测积分与结构质子数）
      └─ R3 · 正向波谱模拟闭环一致性（¹H / ¹³C 最优峰匹配 MAE）
                      │
                      ├─ Reward < 0.78 ──► 输出残差诊断 ──► Agent 下一轮自动修正
                      └─ Reward ≥ 0.78 ──► 写入高置信轨迹库 (.runtime/rsi-trajectories.jsonl)
                                                   │
                                                   ▼
                               自动导出 SFT 精选集 + DPO 偏好对
                                                   │
                                                   ▼
                     华为昇腾 910B2（双卡 HCCL DDP）增量微调（轻量核心模型）
                                                   │
                                                   ▼
                                离线基准门禁通过 ──► 热更新线上推理池
```

---

## 可验证奖励函数设计

对于任意候选 SMILES 与目标实验约束（`target_1h`、`target_13c`、`target_formula`、`target_protons`），`openmolspec.rsi.verify_closed_loop` 输出归一化标量奖励 $R \in [0, 1]$：

$$
R = w_1 R_1(\text{分子式}) + w_2 R_2(\text{氢谱积分}) + w_3 R_3(\text{正向模拟一致性})
$$

- **$R_1$ — 结构与分子式守恒（权重 `0.25`）**：执行 RDKit 化合价与规范 SMILES 检查，并核对分子式与不饱和度（IHD）；若给定目标分子式不匹配，总分上限锁定为 `0.35`。
- **$R_2$ — ¹H 氢谱积分守恒（权重 `0.25`）**：基于拓扑精确计算候选分子总质子数，与实验总积分比对（`exp(-|ΔH| / max(1, 0.25·H_target))`）。
- **$R_3$ — 正向预测闭环误差（权重 `0.50`）**：调用 MindSpec 常驻正向 ¹H / ¹³C 预测器模拟谱图，计算与实验峰的最优一一匹配 MAE（¹H 尺度 `0.65 ppm`，¹³C 尺度 `6.0 ppm`）及峰数量一致性。
- **通过阈值**：`reward >= 0.78` 且结构/分子式校验通过（`passed = true`）。

同时输出结构化诊断信息 `diagnostics`（如最大残差峰位、质子数差值、各分项得分），供智能体立刻进行有针对性的结构修改。

---

## 快速使用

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

### 2. MCP 工具与线上 HTTP 接口

- **MCP 工具**：`spectra_verify_closed_loop`（供外部 Agent 或 MindSpec 对话窗直接调用）
- **在线任务接口**：`POST /api/runs`，传入 `{"kind": "tool", "task": "nmr.verify.closed_loop", "inputs": {...}}`
- **实时遥测状态**：`GET /api/rsi/status`，返回闭环校验次数、通过数、平均奖励与最近轨迹。

### 3. 命令行校验与昇腾训练数据导出

```bash
# 单条闭环验证并记录到轨迹库
python scripts/run_rsi_loop.py --mode verify \
  --smiles "CC(=O)Oc1ccccc1C(=O)O" \
  --target-1h "2.30, 7.17, 7.26, 7.33, 7.97, 12.83" \
  --target-formula C9H8O4 \
  --target-protons 8

# 导出高分 SFT 样本（sft_verified.jsonl）、DPO 偏好对（dpo_pairs.jsonl）及昇腾训练清单
python scripts/run_rsi_loop.py --mode export \
  --log .runtime/rsi-trajectories.jsonl \
  --output .runtime/rsi-export
```

### 昇腾 910B2 轻量化算力对接
在华为昇腾集群（`ailab-d`，2× Ascend 910B2 64 GB HBM）上，MindSpec 仅需同步约 **301 MB** 的核心谱学轻量模型权重（`PeakSpectrumPredictor`、`SolutionShiftPredictor`、`TransPeakNet`、`Spec2Struct`，无需同步体积庞大的 `SpecMol` / `SpectraLLM`），即可基于 `torch_npu` 与 `HCCL` 双卡分布式完成 RSI 闭环评估与增量微调。

---

## 原创范式：物理归因驱动的双轴谱学自进化（Physics-Attributed Bi-Level SpecRSI）

不同于仅在外部改写脚本/工作流的黑箱搜索（如药物发现中的 MoLRSI），MindSpec 充分利用分子谱学独有的**白盒物理归因**与**正逆向物理对称性**，提出 **四大原创支柱**：

1. **白盒残差归因（White-Box Spectral Residual Attribution）**：在适应集上自动诊断模型失败的物理根因（例如 `¹⁹F` 预测残差与对位 Hammett 共轭指数呈 `|r|=0.94` 强相关），不再靠标量总分盲目试错；
2. **双轴协同自进化（Bi-Level Workflow × Weight Co-Evolution）**：外轴按归因定向触发物理改写算子（经适应集 LOOCV 选优，零留出集泄露），内轴在昇腾 910B2 NPU 上执行残差加权 L2 防遗忘锚定微调；
3. **正逆向物理闭环自博弈（Forward–Inverse Cycle-Consistency Self-Play）**：利用正向模拟与逆向检索的物理互逆性，**无需任何梯度微调或分子式作弊**，仅靠正向 `¹³C` 峰匹配重排即可将未见药物 Top-1 从 `37.5%` 翻倍至 `75.0%`；
4. **跨核物理记忆（Cross-Nucleus Physics Memory）**：沉淀可跨原子核迁移的化学物理失败模式与优胜算子（`¹⁹F → ³¹P → ¹¹B → ²⁹Si → ¹H+¹³C`），而非工程报错日志。

### 华为昇腾 910B2（`npu:0`）5 大任务三方消融实证

可复现脚本：`scripts/run_spec_rsi_ablation_ascend.py` · 实测产物：`website/assets/rsi-experiment.json`（总耗时 **`16.02 s`**，严格无留出泄露）：

| 谱学任务 | 白盒物理归因与选定双轴算子 | 基线 Baseline | 单轴权重 RSI | **双轴物理归因 SpecRSI（本文）** | NPU 耗时 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **¹⁹F 氟谱正向** | `CONJUGATED_ELECTRONIC_DRIFT` (`\|r\|=0.94`)<br>冻结主干 + 长程共轭电子残差头 | `3.915 ppm` | `3.717 ppm` (`-5.1%`) | **`2.277 ppm` (`-41.8%` · 8.2× 增益)**<br>Reward `0.7980` → **`0.8536`** | `3.56 s` |
| **³¹P 磷谱正向** | `HIGH_LEVERAGE_SUBCLASS_ERROR`<br>残差加权 NPU 微调 × 物理电子残差头 | `1.690 ppm` | `0.593 ppm` (`-64.9%`) | **`0.493 ppm` (`-70.8%`)**<br>Reward `0.9073` → **`0.9703`** | `3.50 s` |
| **¹¹B 硼谱正向** | `HETEROATOM_OXIDATION_BIAS`<br>残差加权 NPU 微调 × 物理电子残差头 | `0.734 ppm` | `0.188 ppm` (`-74.4%`) | **`0.250 ppm` (`-65.9%`)**<br>Reward `0.9372` → **`0.9771`** | `3.05 s` |
| **²⁹Si 硅谱正向** | `HIGH_LEVERAGE_SUBCLASS_ERROR`<br>残差加权 NPU 微调 × 物理电子残差头 | `3.422 ppm` | `1.164 ppm` (`-66.0%`) | **`1.378 ppm` (`-59.7%`)**<br>Reward `0.7785` → **`0.8954`** | `4.07 s` |
| **¹H+¹³C 检索解谱** | `CROSS_MODAL_ISOMER_COLLISION`<br>InfoNCE 微调 × 正向 ¹³C 闭环重排 | MRR `0.5501`<br>Top-1 `37.5%` | MRR `0.9375`<br>Top-1 `87.5%` | **零样本闭环重排**：MRR **`0.8333`** (`75.0%`)<br>**双轴协同**：MRR **`0.9375`** (`+70.4%`, Top-3 `100%`) | `1.84 s` |
