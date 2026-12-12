/**
 * Model choice: which model codes the note. A server may have its own model, accept user-supplied models
 * (bring your own key), or both; GET /api/v1/models says which.
 *
 * The API key lives only in memory: it is sent with each run and is never written to browser storage. The
 * provider, model and base URL are remembered so a returning user only re-enters the key.
 */
const API_BASE = "/api/v1";

export interface ProviderInfo {
  name: string;
  label: string;
  needs_key: boolean;
  needs_base_url: boolean;
}

export interface ModelsInfo {
  default: { provider: string; model: string } | null;
  user_models: { providers: ProviderInfo[]; custom_base_url: boolean } | null;
  /** The server offers the replayed demo case (GET /api/v1/demo). */
  demo?: boolean;
}

export interface ModelChoice {
  provider: string;
  model: string;
  apiKey: string;
  baseUrl?: string;
}

export interface ModelRequest {
  provider: string;
  model: string;
  api_key?: string;
  base_url?: string;
}

const STORE = "mednav.model";

export async function fetchModels(base = API_BASE): Promise<ModelsInfo> {
  const response = await fetch(`${base}/models`);
  if (!response.ok) throw new Error(`The server did not describe its models (HTTP ${response.status}).`);
  return (await response.json()) as ModelsInfo;
}

export function toRequest(c: ModelChoice): ModelRequest {
  const out: ModelRequest = { provider: c.provider, model: c.model.trim() };
  if (c.apiKey) out.api_key = c.apiKey;
  if (c.baseUrl?.trim()) out.base_url = c.baseUrl.trim();
  return out;
}

export function isComplete(c: ModelChoice | null, providers: ProviderInfo[]): boolean {
  if (!c || !c.model.trim()) return false;
  const p = providers.find((x) => x.name === c.provider);
  if (!p) return false;
  if (p.needs_key && !c.apiKey) return false;
  if (p.needs_base_url && !c.baseUrl?.trim()) return false;
  return true;
}

/** Remember the provider, model and base URL (never the key). Storage may be unavailable; then nothing is kept. */
export function rememberChoice(c: ModelChoice): void {
  try {
    window.localStorage.setItem(STORE, JSON.stringify({ provider: c.provider, model: c.model, baseUrl: c.baseUrl ?? "" }));
  } catch {
    // Private windows and blocked storage: the choice is simply not remembered.
  }
}

export function recallChoice(): ModelChoice | null {
  try {
    const raw = window.localStorage.getItem(STORE);
    if (!raw) return null;
    const saved = JSON.parse(raw) as { provider?: string; model?: string; baseUrl?: string };
    if (!saved.provider || !saved.model) return null;
    return { provider: saved.provider, model: saved.model, apiKey: "", baseUrl: saved.baseUrl ?? "" };
  } catch {
    return null;
  }
}

export function forgetChoice(): void {
  try {
    window.localStorage.removeItem(STORE);
  } catch {
    // Nothing stored or storage blocked; nothing to forget.
  }
}

/** Example model names shown as placeholders; any model the provider serves can be typed. */
export const EXAMPLES: Record<string, string> = {
  anthropic: "claude-opus-5-5",
  openai: "e.g. gpt-5",
  gemini: "e.g. gemini-2.5-pro",
  openrouter: "e.g. qwen/qwen3-32b",
  compatible: "e.g. openai/gpt-oss-120b",
};
