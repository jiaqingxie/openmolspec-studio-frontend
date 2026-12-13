"use client";
import { useState } from "react";
import { modalityLabels } from "@/lib/science";
import type { Modality, SpectrumMetadata } from "@/lib/types";
import { Dialog } from "./dialog";

export function SpectrumUpload({
  file,
  modality = "ir",
  onClose,
  onSubmit,
}: {
  file: File;
  modality?: Modality;
  onClose: () => void;
  onSubmit: (metadata: SpectrumMetadata) => void;
}) {
  const isNmr =
    modality === "nmr_1h" || modality === "nmr_13c" || modality === "hsqc";
  const [axisUnit, setAxisUnit] = useState<SpectrumMetadata["axis_unit"]>(
    isNmr ? "ppm" : "cm^-1",
  );
  const [axisMode, setAxisMode] =
    useState<SpectrumMetadata["axis_mode"]>("explicit");
  const [domain, setDomain] =
    useState<SpectrumMetadata["domain"]>("experimental");
  const [intensityUnit, setIntensityUnit] = useState("");
  return (
    <Dialog
      title={`导入${modalityLabels[modality] ?? "光谱"}`}
      subtitle={file.name}
      onClose={onClose}
    >
      <form
        className="spectrum-upload-form"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit({
            axis_unit: isNmr
              ? "ppm"
              : axisMode === "model_grid"
                ? "cm^-1"
                : axisUnit,
            axis_mode: isNmr ? "explicit" : axisMode,
            domain,
            intensity_unit: intensityUnit.trim() || (isNmr ? "相对强度" : "a.u."),
          });
        }}
      >
        {!isNmr && (
          <>
            <label>
              横轴格式
              <select
                value={axisMode}
                onChange={(event) =>
                  setAxisMode(
                    event.target.value as SpectrumMetadata["axis_mode"],
                  )
                }
              >
                <option value="explicit">两列 · 波数与强度</option>
                <option value="model_grid">一列 · 已对齐 1024 点模型网格</option>
              </select>
            </label>
            <p>模型输入需覆盖 400–4000 cm⁻¹。红外透过率请在强度单位填写 %T，提交时将换算为吸光度。</p>
            {axisMode === "model_grid" ? (
              <p>模型网格为 400–4000 cm⁻¹，共 1024 个采样点。</p>
            ) : (
              <label>
                横轴单位
                <select
                  value={axisUnit}
                  onChange={(event) =>
                    setAxisUnit(
                      event.target.value as SpectrumMetadata["axis_unit"],
                    )
                  }
                >
                  <option value="cm^-1">cm⁻¹</option>
                  <option value="nm">nm</option>
                  <option value="unknown">未知</option>
                </select>
              </label>
            )}
          </>
        )}
        {isNmr && (
          <p>
            每张峰表最多 256 行。
            {modality === "hsqc"
              ? "每行填写一组 ¹³C ppm 与 ¹H ppm（逗号或空格分隔）。"
              : "支持单列化学位移 (ppm) 或两列 (ppm, 强度) CSV / TXT 峰表。"}
          </p>
        )}
        <label>
          强度单位（可选）
          <input
            value={intensityUnit}
            maxLength={80}
            placeholder={isNmr ? "例如 质子积分 / 相对强度" : "例如 a.u. 或 %T"}
            onChange={(event) => setIntensityUnit(event.target.value)}
          />
        </label>
        <label>
          数据来源
          <select
            value={domain}
            onChange={(event) =>
              setDomain(event.target.value as SpectrumMetadata["domain"])
            }
          >
            <option value="experimental">实验测量</option>
            <option value="theoretical">理论计算</option>
            <option value="unknown">未知</option>
          </select>
        </label>
        <div className="input-actions">
          <button type="button" className="button" onClick={onClose}>
            取消
          </button>
          <button type="submit" className="button button-primary">
            导入并添加到对话
          </button>
        </div>
      </form>
    </Dialog>
  );
}
