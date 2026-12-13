export type Operation =
  | "predict_spectra"
  | "retrieve"
  | "predict_gap"
  | "generate";

export type Modality = "ir" | "raman" | "nmr_1h" | "nmr_13c" | "hsqc";
export type Mode = "quick" | "deep";

export interface ProviderSettings {
  base_url: string;
  model: string;
  api_key: string;
  api_base_override?: string;
}

export interface RsiSummary {
  enabled: boolean;
  verifier_version?: string;
  reward_formula?: string;
  pass_threshold?: number;
  online_runs_completed?: number;
  closed_loop_verifications?: number;
  verified_passed?: number;
  mean_reward?: number;
  ascend_npu_target?: string;
}

export interface Capabilities {
  device: string;
  root: string;
  domain: "theoretical" | "hybrid";
  capabilities: Record<Operation, { available: boolean; detail: string }>;
}

export interface ServiceStatus {
  service?: string;
  brand?: string;
  connected: boolean;
  version: string;
  transport?: string;
  tools: string[];
  default_base_url?: string;
  default_model?: string;
  model_options?: { id: string; label: string; tag?: string; description?: string }[];
  provider?: string;
  agent_available?: boolean;
  supports_request_id?: boolean;
  supports_submission_lookup?: boolean;
  supports_spectrum_inputs?: boolean;
  supports_xyz_inputs?: boolean;
  server_llm_configured?: boolean;
  cache_entries?: number;
  api_base?: string;
  rsi?: RsiSummary;
  chemistry: Capabilities | null;
  chemistry_error?: string | { code?: string; message?: string };
  agent: { configured: boolean; verified?: boolean; model: string | null };
}

export interface Attachment {
  id: string;
  name: string;
  kind: "spectrum" | "molecule";
  modality?: Modality;
  spectrum_id?: string;
  molecule_id?: string;
  smiles?: string;
  formula?: string;
  size: number;
  molecule?: Molecule;
  spectrum?: Spectrum;
}

export interface ToolRecord {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "completed" | "failed" | "interrupted";
  error?: string;
  elapsed_seconds?: number;
  cache_hit?: boolean;
  result?: Record<string, unknown>;
}

export interface ResultStep {
  task: string;
  subject?: string;
  status: "completed" | "failed" | "skipped";
  detail?: string;
  resultIndex?: number;
}

export interface MessageMeta {
  run_id?: string;
  api_base?: string;
  model?: string;
  elapsed_s?: number;
  transport?: string;
  tasks?: string[];
  steps?: ResultStep[];
}

export interface RunReference {
  base: string;
  id: string | null;
  requestId?: string;
}

export interface Message {
  recovery?: RunReference;
  id: string;
  role: "user" | "assistant";
  content: string;
  reasoning?: string;
  created_at: string;
  status: "completed" | "running" | "failed";
  attachments: Attachment[];
  tool_calls: ToolRecord[];
  results?: Record<string, unknown>[];
  unassignedResults?: unknown[];
  meta?: MessageMeta;
  context?: ContextReferences;
}

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface Conversation extends ConversationSummary {
  messages: Message[];
  active_run_id: string | null;
}

export interface Molecule {
  id: string;
  smiles: string;
  formula: string;
  molecular_weight: number;
  atom_count: number;
  inchi_key: string;
  molblock: string;
  xyz: string;
  applicability?: {
    model_eligible: boolean;
    reasons: string[];
    elements: string[];
  };
  svg: string;
}

export interface SpectrumMetadata {
  axis_unit: "cm^-1" | "nm" | "ppm" | "m/z" | "unknown";
  intensity_unit: string;
  domain: "theoretical" | "experimental" | "unknown";
  axis_mode: "explicit" | "model_grid";
}

export type SpectrumInputs = Partial<Record<
  "nmr_h" | "nmr_c" | "hsqc_peaks" | "ir" | "raman",
  { domain: SpectrumMetadata["domain"]; values: number[] | [number, number][] }
>>;

export interface Spectrum
  extends Partial<Omit<SpectrumMetadata, "axis_unit">> {
  axis_unit?: SpectrumMetadata["axis_unit"] | "index";
  id: string;
  name: string;
  modality: Modality;
  wavenumber: number[];
  intensity: number[];
  hsqc_pairs?: [number, number][];
  raw?: {
    wavenumber: number[] | null;
    intensity: number[];
    axis_unit: string;
    intensity_unit: string;
  } | null;
  quality?: { model_eligible: boolean; reasons: string[] };
  processing?: { steps: string[] };
  provenance?: { source?: string; job_id?: string; molecule_id?: string };
}

export interface Job {
  id: string;
  operation: Operation;
  task?: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  inputs: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  result: Record<string, unknown> | null;
  error: { code: string; message: string } | null;
}

export interface ContextReferences {
  molecule_id?: string;
  smiles?: string;
  ir_id?: string;
  raman_id?: string;
  nmr_h?: number[];
  nmr_c?: number[];
}

export interface MessageInput {
  request_id?: string;
  content: string;
  mode: Mode;
  attachment_ids?: string[];
  attachments?: Attachment[];
  context?: ContextReferences;
}

export type RunEvent =
  | {
      event: "run";
      data: { id: string; user_message: Message; assistant_message_id: string };
    }
  | { event: "status"; data: { stage: string; label: string } }
  | {
      event: "tool_start";
      data: { id: string; name: string; args: Record<string, unknown> };
    }
  | {
      event: "tool_end";
      data: { id: string; name: string; result: Record<string, unknown> };
    }
  | { event: "delta"; data: { content: string } }
  | { event: "done"; data: { message: Message; job_ids: string[] } }
  | { event: "error"; data: { code: string; message: string } };

export type PersistedRunEvent = RunEvent & { id: number };
