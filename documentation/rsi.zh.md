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

## 原创范式：物理归因谱学自进化（SpecRSI · 流程与模型协同）

不同于只在外部改写脚本/工作流的黑箱搜索（如药物发现中的 MoLRSI），MindSpec 充分利用分子谱学独有的**白盒物理归因**与**正逆向物理对称性**，实现 **四大原创突破**：

1. **先找病因（白盒残差归因）**：在适应集上自动诊断模型算偏的物理根因（例如 `¹⁹F` 预测残差与对位 Hammett 共轭指数呈 `|r|=0.94` 强相关），不再靠标量总分盲目试错；
2. **规则与模型一起改（流程+权重协同进化）**：外层按归因补上物理修正/闭环重排（经适应集 LOOCV 选优，零留出泄露），内层在昇腾 910B2 NPU 上同步执行残差加权 L2 防遗忘微调；
3. **正反互验（正逆向闭环自博弈）**：利用正向模拟与逆向检索的物理互逆性，**无需任何梯度微调或分子式作弊**，仅靠正向 `¹³C` 峰匹配重排即可将未见药物 Top-1 从 `37.5%` 翻倍至 `75.0%`；
4. **跨核记住经验（跨核物理记忆）**：沉淀可跨原子核迁移的化学物理失败模式与优胜改法（`¹⁹F → ³¹P → ¹¹B → ²⁹Si → ¹H+¹³C`），而非工程报错日志。

### 华为昇腾 910B2（`npu:0`）5 大任务三方消融实证

可复现脚本：`scripts/run_spec_rsi_ablation_ascend.py` · 实测产物：`website/assets/rsi-experiment.json`（总耗时 **`16.02 s`**，严格无留出泄露）：

| 谱学任务 | 白盒物理归因与改法 | 基线 Baseline | 仅调权重 RSI | **SpecRSI（流程+模型协同）** | NPU 耗时 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **¹⁹F 氟谱正向** | `CONJUGATED_ELECTRONIC_DRIFT` (`\|r\|=0.94`)<br>冻结主干 + 长程共轭电子残差头 | `3.915 ppm` | `3.717 ppm` (`-5.1%`) | **`2.277 ppm` (`-41.8%` · 8.2× 增益)**<br>Reward `0.7980` → **`0.8536`** | `3.56 s` |
| **³¹P 磷谱正向** | `HIGH_LEVERAGE_SUBCLASS_ERROR`<br>残差加权 NPU 微调 × 物理电子残差头 | `1.690 ppm` | `0.593 ppm` (`-64.9%`) | **`0.493 ppm` (`-70.8%`)**<br>Reward `0.9073` → **`0.9703`** | `3.50 s` |
| **¹¹B 硼谱正向** | `HETEROATOM_OXIDATION_BIAS`<br>残差加权 NPU 微调 × 物理电子残差头 | `0.734 ppm` | `0.188 ppm` (`-74.4%`) | **`0.250 ppm` (`-65.9%`)**<br>Reward `0.9372` → **`0.9771`** | `3.05 s` |
| **²⁹Si 硅谱正向** | `HIGH_LEVERAGE_SUBCLASS_ERROR`<br>残差加权 NPU 微调 × 物理电子残差头 | `3.422 ppm` | `1.164 ppm` (`-66.0%`) | **`1.378 ppm` (`-59.7%`)**<br>Reward `0.7785` → **`0.8954`** | `4.07 s` |
| **¹H+¹³C 检索解谱** | `CROSS_MODAL_ISOMER_COLLISION`<br>InfoNCE 微调 × 正向 ¹³C 闭环重排 | MRR `0.5501`<br>Top-1 `37.5%` | MRR `0.9375`<br>Top-1 `87.5%` | **零样本闭环重排**：MRR **`0.8333`** (`75.0%`)<br>**协同进化**：MRR **`0.9375`** (`+70.4%`, Top-3 `100%`) | `1.84 s` |
| **¹H+¹³C 复杂异构体攻坚**<br>*(32 分子难库 · 严格零泄露)* | `EXACT_ISOMER_COLLISION`<br>昇腾 InfoNCE × 对称等价 ¹³C+¹H 闭环重排 | MRR `0.2707`<br>Top-1 `12.5%` | MRR `0.5833`<br>Top-1 `25.0%` | **零样本闭环**：MRR **`0.5996`** (`50.0%`)<br>**流程+模型协同**：MRR **`0.7500`** (**`+177.1%`**, Top-3 `100%`) | `1.85 s` |

### 复杂天然产物与多环药物同分异构体攻坚实证（32 分子库 · 昇腾 910B2）

在 `scripts/run_hard_hc_specrsi_ascend.py` 中，我们将 8 个真实高难度多官能团天然产物与多环药物（MW 194–368 Da）置入包含严格同分子式位置异构体（如 **槲皮素 vs 桑色素** `C15H10O7`、**东莨菪内酯 vs 异东莨菪内酯** `C10H8O4`、**萘普生 vs 1-萘基异构体** `C14H14O3`、**双氯芬酸 vs 2,4-/3,5-二氯异构体** `C14H11Cl2NO2`、**吲哚美辛 vs 3-Cl/2-Cl 异构体** `C19H16ClNO4`、**白藜芦醇 vs 2,4',5-三羟基芪** `C14H12O3`、**咖啡因 vs 1,3,9-三甲基黄嘌呤** `C8H10N4O2`、**姜黄素酮-烯醇互变异构体** `C21H20O6`）的 **32 分子难库**中，采用**严格零泄露协议**（固定 12 epoch、闭环权重严格在独立 12 分子适应集校准、使用 RDKit `CanonicalRankAtoms` 合并化学等价碳/氢、零分子式作弊）：

| 复杂药物 / 天然产物 | 基线 Spec2Struct | 仅调流程 (零样本闭环) | 仅调权重 (昇腾 InfoNCE) | **SpecRSI (流程+模型协同)** | 正向闭环 MAE |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **吲哚美辛 Indomethacin** (`C19H16ClNO4`, 358 Da) | `#29 / 32` | `#29 / 32` | `#2 / 32` | **`#1 / 32`（跃升 +28 位）** | `¹³C 1.64 / ¹H 0.11 ppm` |
| **萘普生 Naproxen** (`C14H14O3`, 230 Da) | `#9 / 32` | `#2 / 32` | `#2 / 32` | **`#1 / 32`（击败同分异构体）** | `¹³C 1.00 / ¹H 0.06 ppm` |
| **槲皮素 Quercetin** (`C15H10O7`, 302 Da) | `#16 / 32` | `#16 / 32` | `#3 / 32` | **`#2 / 32`（跃升 +14 位）** | `¹³C 1.19 / ¹H 0.31 ppm` |
| **双氯芬酸 Diclofenac** (`C14H11Cl2NO2`, 296 Da) | `#11 / 32` | `#5 / 32` | `#2 / 32` | **`#2 / 32`（跃升 +9 位）** | `¹³C 1.19 / ¹H 0.22 ppm` |
| **东莨菪内酯 Scopoletin** (`C10H8O4`) | `#6 / 32` | **`#1 / 32`** | `#2 / 32` | **`#2 / 32`** | `¹³C 1.15 / ¹H 0.07 ppm` |
| **咖啡因 Caffeine** (`C8H10N4O2`) | `#2 / 32` | **`#1 / 32`** | **`#1 / 32`** | **`#1 / 32`** | `¹³C 1.19 / ¹H 0.38 ppm` |

> **关键发现**：在 **吲哚美辛**（`#29 → #1`）与 **萘普生**（`#9 → #1`）两个典型复杂药物案例中，**仅调流程**无法救回跌出 Top-12 的候选，**仅调权重**也会在同分异构体微差上卡在 `#2`；只有 **SpecRSI 流程+模型协同** 同时拿下 `#1`，整体 MRR 达到 **`0.7500`**（显著高于仅调流程 `0.5996` 与仅调权重 `0.5833`，相对基线 `0.2707` 提升 **`+177.1%`**）！
