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
