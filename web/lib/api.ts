import { BASE_PATH } from "./base-path.ts";
import type {
  Attachment,
  Modality,
  Molecule,
  ProviderSettings,
  ServiceStatus,
  Spectrum,
  SpectrumInputs,
} from "./types.ts";

export const TOKENPLAN_BASE = "https://discovery-api.intern-ai.org.cn/v1";
export const TOKENPLAN_MODEL = "Sage-A1.5";
const MODEL_KEY = "mindspec_selected_model_v1";
const PROVIDER_KEY = "mindspec_agent_provider_v1";
const MOLECULE_STORE_KEY = "mindspec_molecules_v1";
const SPECTRUM_STORE_KEY = "mindspec_spectra_v1";

const memoryMolecules = new Map<string, Molecule>();
const memorySpectra = new Map<string, Spectrum>();

let cachedServiceConfig: { api_base?: string } | null = null;

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(message: string, code: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作失败，请稍后重试";
}

export function selectedModel() {
  try {
    return localStorage.getItem(MODEL_KEY)?.trim() || TOKENPLAN_MODEL;
  } catch {
    return TOKENPLAN_MODEL;
  }
}

export function selectModel(id: string) {
  localStorage.setItem(MODEL_KEY, id);
  window.dispatchEvent(new Event("mindspec-provider-updated"));
}

export function loadProviderSettings(): ProviderSettings {
  if (typeof window === "undefined") {
    return { base_url: TOKENPLAN_BASE, model: TOKENPLAN_MODEL, api_key: "" };
  }
  try {
    const raw = JSON.parse(sessionStorage.getItem(PROVIDER_KEY) || "{}");
    return {
      base_url: String(raw.base_url || TOKENPLAN_BASE),
      model: String(raw.model || TOKENPLAN_MODEL),
      api_key: String(raw.api_key || ""),
      api_base_override: raw.api_base_override ? String(raw.api_base_override) : "",
    };
  } catch {
    return { base_url: TOKENPLAN_BASE, model: TOKENPLAN_MODEL, api_key: "" };
  }
}

export function saveProviderSettings(settings: ProviderSettings): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(PROVIDER_KEY, JSON.stringify(settings));
    window.dispatchEvent(new Event("mindspec-provider-updated"));
  } catch {
    throw new Error("浏览器未允许保存会话设置，请检查存储权限。");
  }
}

export async function resolveApiBase(force = false): Promise<string> {
  if (typeof window === "undefined") return "";
  const settings = loadProviderSettings();
  if (settings.api_base_override?.trim()) {
    return settings.api_base_override.trim().replace(/\/+$/, "");
  }
  const isLocal = ["127.0.0.1", "localhost"].includes(window.location.hostname);
  if (isLocal && !force) {
    // Allow local dev against chemagent SSH tunnel on 8721; fallback to service-config.json
    try {
      const probe = await fetch("http://127.0.0.1:8721/api/status", {
        signal: AbortSignal.timeout(1200),
      });
      if (probe.ok) return "http://127.0.0.1:8721";
    } catch {
      /* fallback to configured public tunnel */
    }
  }
  if (!cachedServiceConfig || force) {
    const candidates = [
      BASE_PATH ? `${BASE_PATH.replace(/\/app$/, "")}/assets/service-config.json` : "",
      "../assets/service-config.json",
      `${BASE_PATH}/service-config.json`,
      "/assets/service-config.json",
    ].filter(Boolean);
    for (const url of candidates) {
      try {
        const resp = await fetch(`${url}?v=${Date.now()}`, {
          cache: "no-store", signal: AbortSignal.timeout(8000),
        });
        if (resp.ok) {
          const config = await resp.json();
          const address = new URL(config.api_base);
          if (address.protocol !== "https:" || address.username || address.password || address.search || address.hash) continue;
          cachedServiceConfig = { api_base: address.href };
          break;
        }
      } catch {
        /* try next path */
      }
    }
  }
  const configured = cachedServiceConfig?.api_base || "";
  return configured.replace(/\/+$/, "");
}

async function fetchJson<T>(
  path: string,
  init?: RequestInit,
  timeoutMs = 25000,
  endpoint?: string,
): Promise<T> {
  const base = endpoint ?? await resolveApiBase();
  init?.signal?.throwIfAborted();
  if (!base) {
    throw new ApiError(
      "MindSpec 计算服务地址尚未配置，可在左下角「服务与 API 设置」中填入后端地址。",
      "service_unconfigured",
      503,
    );
  }
  const controller = new AbortController();
  const externalSignal = init?.signal;
  const onAbort = () => controller.abort();
  externalSignal?.addEventListener("abort", onAbort, { once: true });
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${base}${path}`, {
      cache: "no-store",
      ...init,
      signal: controller.signal,
    });
    let body: Record<string, unknown> | null = null;
    try {
      body = (await response.json()) as Record<string, unknown>;
    } catch {
      if (response.ok) throw new ApiError("服务端返回了无效 JSON", "bad_json", response.status);
    }
    if (!response.ok) {
      const errField = body?.error;
      const errObjMsg =
        errField &&
        typeof errField === "object" &&
        "message" in errField &&
        typeof (errField as { message?: unknown }).message === "string"
          ? (errField as { message: string }).message
          : "";
      const msg: string =
        (typeof errField === "string" ? errField : "") ||
        errObjMsg ||
        (typeof body?.detail === "string" ? body.detail : "") ||
        `请求失败 (${response.status})`;
      throw new ApiError(msg, "http_error", response.status);
    }
    return body as T;
  } finally {
    clearTimeout(timer);
    externalSignal?.removeEventListener("abort", onAbort);
  }
}

function readLocalMap<T>(key: string): Record<string, T> {
  if (typeof window === "undefined") return {};
  try {
    return JSON.parse(localStorage.getItem(key) || "{}");
  } catch {
    return {};
  }
}

function writeLocalEntry<T>(key: string, id: string, value: T, maxItems = 24): void {
  if (typeof window === "undefined") return;
  try {
    const current = readLocalMap<T>(key);
    current[id] = value;
    const keys = Object.keys(current);
    if (keys.length > maxItems) {
      for (const old of keys.slice(0, keys.length - maxItems)) {
        delete current[old];
      }
    }
    localStorage.setItem(key, JSON.stringify(current));
  } catch {
    /* ignore storage quota overflow; memory map still holds it */
  }
}

export function saveMoleculeLocally(molecule: Molecule): Molecule {
  memoryMolecules.set(molecule.id, molecule);
  writeLocalEntry(MOLECULE_STORE_KEY, molecule.id, molecule, 20);
  return molecule;
}

export function getMoleculeLocally(id: string): Molecule | null {
  const mem = memoryMolecules.get(id);
  if (mem) return mem;
  const stored = readLocalMap<Molecule>(MOLECULE_STORE_KEY)[id];
  if (stored) {
    memoryMolecules.set(id, stored);
    return stored;
  }
  return null;
}

export function saveSpectrumLocally(spectrum: Spectrum): Spectrum {
  memorySpectra.set(spectrum.id, spectrum);
  // Only persist moderately sized spectra in localStorage
  if (spectrum.wavenumber.length <= 2500) {
    writeLocalEntry(SPECTRUM_STORE_KEY, spectrum.id, spectrum, 12);
  }
  return spectrum;
}

export function getSpectrumLocally(id: string): Spectrum | null {
  const mem = memorySpectra.get(id);
  if (mem) return mem;
  const stored = readLocalMap<Spectrum>(SPECTRUM_STORE_KEY)[id];
  if (stored) {
    memorySpectra.set(id, stored);
    return stored;
  }
  return null;
}

export interface LiveRunResponse {
  id: string;
  status: "queued" | "running" | "completed" | "failed";
  error?: string | null;
  events?: {
    type: string;
    data?: Record<string, unknown>;
    ts?: number;
  }[];
  live_stream?: {
    streaming?: boolean;
    content?: string;
    reasoning?: string;
    model?: string;
  } | null;
  result?: {
    answer?: string;
    reasoning?: string;
    model?: string;
    transport?: string;
    tasks?: string[];
    task?: string;
    clarification_kind?: string;
    has_spectra?: boolean;
    has_xyz?: boolean;
    task_outcomes?: {
      task: string;
      status: "completed" | "failed" | "skipped";
      inputs?: Record<string, unknown>;
      reason?: string;
      error?: string;
    }[];
    result?: Record<string, unknown> | null;
    results?: Record<string, unknown>[];
  } | null;
}

const RUN_ID = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i;

async function submitRun(
  base: string, body: Record<string, unknown>, signal: AbortSignal | undefined, retry: boolean,
  onSubmitting?: (base: string, requestId: string) => void,
) {
  const requestId = retry ? crypto.randomUUID() : undefined;
  const payload = JSON.stringify({ ...body, request_id: requestId });
  signal?.throwIfAborted();
  if (requestId) onSubmitting?.(base, requestId);
  for (let attempt = 0; ; attempt++) {
    signal?.throwIfAborted();
    try {
      const reply = await fetchJson<{ id: string }>("/api/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: payload,
        signal,
      }, 25000, base);
      if (!RUN_ID.test(reply?.id)) throw new ApiError("服务未返回有效的运行编号", "bad_response", 502);
      return { id: reply.id, base };
    } catch (error) {
      if (!requestId || signal?.aborted ||
          (error instanceof ApiError && error.status < 500 && error.code !== "bad_json")) throw error;
      if (attempt >= 2) {
        if (onSubmitting) return api.recoverRun(base, null, requestId, signal ?? new AbortController().signal);
        throw error;
      }
      await new Promise((resolve) => setTimeout(resolve, 400 * 2 ** attempt));
    }
  }
}

export const api = {
  async status(): Promise<ServiceStatus> {
    const base = await resolveApiBase();
    const raw = await fetchJson<Record<string, unknown>>("/api/status", undefined, 12000, base)
      .catch((error) => {
        if (cachedServiceConfig?.api_base?.replace(/\/+$/, "") === base) cachedServiceConfig = null;
        throw error;
      });
    if (typeof raw?.connected !== "boolean" || !Array.isArray(raw.tools))
      throw new ApiError("服务状态暂不可用", "bad_response", 502);
    const tools = raw.tools.filter((id): id is string =>
      typeof id === "string" && !!id && !id.toLowerCase().includes("mechfrag"));
    const byok = loadProviderSettings();
    const hasByok = Boolean(byok.api_key?.trim());
    const serverLlm = Boolean(raw.server_llm_configured);
    const defaultModel = String(raw.default_model || raw.model || TOKENPLAN_MODEL);
    const available = Array.isArray(raw.available_models)
      ? raw.available_models.filter((id): id is string => typeof id === "string" && !!id)
      : [defaultModel];
    const options = Array.isArray(raw.model_options) ? raw.model_options : [];
    const models = available.map((id) => {
      const option = options.find((value) => value?.id === id);
      return { id, label: String(option?.label || id), tag: String(option?.tag || ""),
        description: String(option?.description || "") };
    });
    const requested = selectedModel();
    const effectiveModel = hasByok ? byok.model : available.includes(requested) ? requested : defaultModel;

    const hasTool = (prefix: string) => tools.some((t) => t.startsWith(prefix));
    return {
      service: typeof raw.service === "string" ? raw.service : "MindSpec tools",
      brand: typeof raw.brand === "string" ? raw.brand : "书生·析微 · MindSpec",
      connected: raw.connected,
      provider: typeof raw.provider === "string" ? raw.provider : undefined,
      model_options: models,
      agent_available: raw.agent_available !== false,
      supports_request_id: raw.supports_request_id === true,
      supports_submission_lookup: raw.supports_submission_lookup === true,
      supports_spectrum_inputs: raw.supports_spectrum_inputs === true,
      supports_xyz_inputs: raw.supports_xyz_inputs === true,
      version: typeof raw.version === "string" ? raw.version : "1.1",
      transport:
        typeof raw.transport === "string"
          ? raw.transport
          : "MCP stdio + Warm Worker Pool",
      tools,
      default_base_url:
        typeof raw.default_base_url === "string" ? raw.default_base_url : undefined,
      default_model:
        typeof raw.default_model === "string" ? raw.default_model : undefined,
      server_llm_configured: serverLlm,
      cache_entries:
        typeof raw.cache_entries === "number" ? raw.cache_entries : undefined,
      api_base: base,
      rsi:
        raw.rsi && typeof raw.rsi === "object"
          ? (raw.rsi as ServiceStatus["rsi"])
          : undefined,
      agent: {
        configured: raw.agent_available !== false && (serverLlm || hasByok),
        verified: Boolean(raw.connected) && (serverLlm || hasByok),
        model: effectiveModel,
      },
      chemistry: {
        device: "MCP + Warm Worker Pool",
        root: "MindSpec",
        domain: "hybrid",
        capabilities: {
          predict_spectra: {
            available: hasTool("nmr.forward.") || hasTool("vibrational.forward"),
            detail: `${tools.filter((t) => t.includes("forward") || t.includes("hsqc")).length} 项正向预测工具在线（¹H/¹³C/杂核 NMR、2D HSQC、IR/Raman、MS/MS）`,
          },
          retrieve: {
            available: hasTool("nmr.retrieval.") || hasTool("vibrational.retrieval"),
            detail: "支持 NMR、IR/Raman 与多模态候选分子检索与重排",
          },
          predict_gap: {
            available: hasTool("vibrational.gap."),
            detail: "支持 IR / Raman / 四模态光谱估算 HOMO–LUMO 能隙",
          },
          generate: {
            available: hasTool("nmr.generation.") || hasTool("vibrational.generation."),
            detail: "支持 ¹H+¹³C NMR 与四模态光谱结构生成",
          },
        },
      },
    };
  },

  async submitAgentRun(
    prompt: string,
    history: { role: "user" | "assistant"; content: string }[],
    signal?: AbortSignal,
    previous?: { run_id?: string; api_base?: string },
    onSubmitting?: (base: string, requestId: string) => void,
    spectra?: SpectrumInputs,
    xyz?: string,
  ) {
    const status = await api.status();
    signal?.throwIfAborted();
    const base = status.api_base;
    if (!base || !status.connected || status.agent_available === false)
      throw new ApiError("智能体尚未连接，请稍后重试。", "offline", 503);
    const byok = loadProviderSettings();
    const payload: Record<string, unknown> = {
      kind: "agent",
      prompt,
      history: history.slice(-8).map(({role, content}) => ({role, content: content.slice(0, 2500)})),
    };
    if (spectra) {
      if (!status.supports_spectrum_inputs)
        throw new ApiError("当前服务版本无法接收完整谱图，请切换到支持文件输入的服务后重试。", "unsupported_spectra", 400);
      payload.spectra = spectra;
    }
    if (xyz !== undefined) {
      if (!status.supports_xyz_inputs)
        throw new ApiError("当前服务版本无法接收 XYZ 坐标，请切换到支持坐标输入的服务后重试。", "unsupported_xyz", 400);
      payload.xyz = xyz;
    }
    if (previous?.api_base === base && previous.run_id && RUN_ID.test(previous.run_id))
      payload.previous_run_id = previous.run_id;
    if (byok.api_key?.trim()) {
      payload.provider = {
        base_url: byok.base_url.trim() || TOKENPLAN_BASE,
        model: byok.model.trim() || TOKENPLAN_MODEL,
        api_key: byok.api_key.trim(),
      };
    } else if (status.server_llm_configured && status.agent.model) {
      payload.model = status.agent.model;
    }
    return submitRun(base, payload, signal, status.supports_request_id === true,
      status.supports_submission_lookup ? onSubmitting : undefined);
  },

  async recoverRun(base: string, id: string | null, requestId: string | undefined, signal: AbortSignal) {
    if (!base || base !== await resolveApiBase()) {
      throw new ApiError("请切回提交时的 MindSpec 服务地址，再查询原任务。", "different_service", 409);
    }
    signal.throwIfAborted();
    if (id && RUN_ID.test(id)) return { base, id };
    if (!requestId || !RUN_ID.test(requestId)) {
      throw new ApiError("缺少有效任务编号，无法找回该任务。", "invalid_reference", 400);
    }
    // Only read receipts on recovery. Replaying a POST could create a second job after expiry.
    const receipt = await fetchJson<{id: string; request_id: string}>(
      `/api/submissions/${requestId}`, {signal}, 12000, base,
    );
    if (receipt?.request_id !== requestId || !RUN_ID.test(receipt?.id)) {
      throw new ApiError("回执与原请求不匹配，请稍后再查询。", "bad_response", 502);
    }
    return { base, id: receipt.id };
  },

  async submitToolRun(
    task: string,
    inputs: Record<string, unknown>,
    signal?: AbortSignal,
  ) {
    const status = await api.status();
    if (!status.api_base || !status.connected || !status.tools.includes(task))
      throw new ApiError("所选工具暂不可用。", "offline", 503);
    return submitRun(status.api_base, {kind:"tool",task,inputs}, signal, status.supports_request_id === true);
  },

  async getRun(id: string, signal?: AbortSignal, base?: string): Promise<LiveRunResponse> {
    const job = await fetchJson<LiveRunResponse>(
      `/api/runs/${encodeURIComponent(id)}?poll=${Date.now()}`,
      { signal }, 20000, base,
    );
    const result = job?.result;
    if (job?.id !== id || !["queued", "running", "completed", "failed"].includes(job.status)
        || (job.events != null && !Array.isArray(job.events))
        || (result != null && (typeof result !== "object" || Array.isArray(result)
          || (result.tasks != null && (!Array.isArray(result.tasks) || result.tasks.some(t => typeof t !== "string")))
          || (result.task_outcomes != null && (!Array.isArray(result.task_outcomes)
            || result.task_outcomes.some(row => !row || typeof row.task !== "string" ||
               !["completed","failed","skipped"].includes(row.status))))
          || (result.results != null && !Array.isArray(result.results))
          || (result.answer != null && typeof result.answer !== "string")))
        || (job.status === "completed" && (!result || !Object.keys(result).length))) {
      throw new ApiError("运行编号或返回状态不匹配，正在重新获取结果。", "bad_response", 502);
    }
    return job;
  },

  async molecule(id: string): Promise<Molecule> {
    const found = getMoleculeLocally(id);
    if (!found) {
      throw new ApiError("未找到本地缓存的分子结构，请重新绘制或上传。", "not_found", 404);
    }
    return found;
  },

  async spectrum(id: string): Promise<Spectrum> {
    const found = getSpectrumLocally(id);
    if (!found) {
      throw new ApiError("未找到本地缓存的光谱数据，请重新上传。", "not_found", 404);
    }
    return found;
  },

  createMoleculeAttachment(molecule: Molecule): Attachment {
    saveMoleculeLocally(molecule);
    return {
      id: `att_${crypto.randomUUID().slice(0, 12)}`,
      name: `${molecule.formula || "molecule"}.${molecule.xyz && !molecule.smiles ? "xyz" : "mol"}`,
      kind: "molecule",
      molecule_id: molecule.id,
      smiles: molecule.smiles,
      formula: molecule.formula,
      size: molecule.molblock.length || molecule.xyz.length || molecule.smiles.length,
      molecule,
    };
  },

  createSpectrumAttachment(spectrum: Spectrum, modality: Modality, size: number): Attachment {
    saveSpectrumLocally(spectrum);
    return {
      id: `att_${crypto.randomUUID().slice(0, 12)}`,
      name: spectrum.name,
      kind: "spectrum",
      modality,
      spectrum_id: spectrum.id,
      size,
      spectrum,
    };
  },
};
