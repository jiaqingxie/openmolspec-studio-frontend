import { BASE_PATH } from "./base-path.ts";
import type {
  Attachment,
  Modality,
  Molecule,
  ProviderSettings,
  ServiceStatus,
  Spectrum,
} from "./types.ts";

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

export function loadProviderSettings(): ProviderSettings {
  if (typeof window === "undefined") {
    return { base_url: "https://api.deepseek.com/v1", model: "deepseek-chat", api_key: "" };
  }
  try {
    const raw = JSON.parse(sessionStorage.getItem(PROVIDER_KEY) || "{}");
    return {
      base_url: String(raw.base_url || "https://api.deepseek.com/v1"),
      model: String(raw.model || "deepseek-chat"),
      api_key: String(raw.api_key || ""),
      api_base_override: raw.api_base_override ? String(raw.api_base_override) : "",
    };
  } catch {
    return { base_url: "https://api.deepseek.com/v1", model: "deepseek-chat", api_key: "" };
  }
}

export function saveProviderSettings(settings: ProviderSettings): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(PROVIDER_KEY, JSON.stringify(settings));
    window.dispatchEvent(new Event("mindspec-provider-updated"));
  } catch {
    /* sessionStorage unavailable */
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
        const resp = await fetch(`${url}?v=${Date.now()}`, { cache: "no-store" });
        if (resp.ok) {
          cachedServiceConfig = await resp.json();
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
): Promise<T> {
  const base = await resolveApiBase();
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
    result?: Record<string, unknown> | null;
    results?: Record<string, unknown>[];
  } | null;
}

export const api = {
  async status(): Promise<ServiceStatus> {
    const base = await resolveApiBase();
    const raw = await fetchJson<Record<string, unknown>>("/api/status", undefined, 12000);
    const tools = Array.isArray(raw.tools)
      ? raw.tools
          .map(String)
          .filter((id) => !id.toLowerCase().includes("mechfrag"))
      : [];
    const byok = loadProviderSettings();
    const hasByok = Boolean(byok.api_key?.trim());
    const serverLlm = Boolean(raw.server_llm_configured);
    const effectiveModel = hasByok
      ? byok.model || "custom"
      : typeof raw.model === "string"
        ? raw.model
        : typeof raw.default_model === "string"
          ? raw.default_model
          : null;

    const hasTool = (prefix: string) => tools.some((t) => t.startsWith(prefix));
    return {
      service: typeof raw.service === "string" ? raw.service : "MindSpec tools",
      brand: typeof raw.brand === "string" ? raw.brand : "书生·析微 · MindSpec",
      connected: Boolean(raw.connected),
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
        configured: serverLlm || hasByok || raw.agent_available !== false,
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
  ): Promise<{ id: string }> {
    const byok = loadProviderSettings();
    const payload: Record<string, unknown> = {
      kind: "agent",
      prompt,
      history: history.slice(-8),
    };
    if (byok.api_key?.trim()) {
      payload.provider = {
        base_url: byok.base_url.trim() || "https://api.deepseek.com/v1",
        model: byok.model.trim() || "deepseek-chat",
        api_key: byok.api_key.trim(),
      };
    }
    return fetchJson<{ id: string }>(
      "/api/runs",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal,
      },
      25000,
    );
  },

  async submitToolRun(
    task: string,
    inputs: Record<string, unknown>,
    signal?: AbortSignal,
  ): Promise<{ id: string }> {
    return fetchJson<{ id: string }>(
      "/api/runs",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "tool", task, inputs }),
        signal,
      },
      25000,
    );
  },

  async getRun(id: string, signal?: AbortSignal): Promise<LiveRunResponse> {
    return fetchJson<LiveRunResponse>(
      `/api/runs/${encodeURIComponent(id)}?poll=${Date.now()}`,
      { signal },
      20000,
    );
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
      name: `${molecule.formula || "molecule"}.mol`,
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
