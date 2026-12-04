/**
 * ModelDialog: choose the model that codes the note. Lists the providers the server accepts; for hosted APIs
 * the user enters their own key, which is sent with each run and kept only in this page's memory.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { EXAMPLES, isComplete, type ModelChoice, type ModelsInfo } from "../stream/models";
import "./ModelDialog.css";

interface Props {
  info: ModelsInfo;
  choice: ModelChoice | null;
  /** The new choice, or null to use the server's own model. */
  onSave: (choice: ModelChoice | null) => void;
  onClose: () => void;
}

export function ModelDialog({ info, choice, onSave, onClose }: Props) {
  const providers = useMemo(() => info.user_models?.providers ?? [], [info]);
  const [provider, setProvider] = useState(choice?.provider ?? providers[0]?.name ?? "");
  const [model, setModel] = useState(choice?.model ?? "");
  const [apiKey, setApiKey] = useState(choice?.apiKey ?? "");
  const [baseUrl, setBaseUrl] = useState(choice?.baseUrl ?? "");
  const ref = useRef<HTMLDivElement>(null);
  const current = providers.find((p) => p.name === provider);
  const draft: ModelChoice = { provider, model, apiKey, baseUrl };

  useEffect(() => {
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="model-backdrop" onClick={onClose}>
      <div className="model-dialog" role="dialog" aria-modal="true" aria-label="Model settings" tabIndex={-1} ref={ref}
        onClick={(e) => e.stopPropagation()}>
        <header className="model-head">
          <h2>Model settings</h2>
          <button type="button" className="model-close" aria-label="Close" onClick={onClose}>×</button>
        </header>

        {info.default && (
          <button type="button" className="model-server" onClick={() => onSave(null)}>
            <span>Use the server model</span>
            <span className="mono">{info.default.model}</span>
          </button>
        )}

        {providers.length > 0 ? (
          <form className="model-form" onSubmit={(e) => { e.preventDefault(); if (isComplete(draft, providers)) onSave(draft); }}>
            <label>
              <span>Provider</span>
              <select aria-label="Provider" value={provider} onChange={(e) => setProvider(e.target.value)}>
                {providers.map((p) => <option key={p.name} value={p.name}>{p.label}</option>)}
              </select>
            </label>
            <label>
              <span>Model</span>
              <input value={model} onChange={(e) => setModel(e.target.value)} placeholder={EXAMPLES[provider] ?? ""}
                spellCheck={false} autoCapitalize="off" />
            </label>
            {current?.needs_base_url && (
              <label>
                <span>Server URL</span>
                <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="http://localhost:8001/v1"
                  spellCheck={false} autoCapitalize="off" />
              </label>
            )}
            {(current?.needs_key || current?.needs_base_url) && (
              <label>
                <span>API key</span>
                <input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)}
                  autoComplete="off" spellCheck={false} placeholder={current?.needs_key ? "" : "optional"} />
              </label>
            )}
            <p className="model-note">
              Your key is sent with each coding run and is not stored, logged, or kept after you close this page.
              Answers, what-if previews and the addendum never call the model.
            </p>
            <div className="model-actions">
              <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={!isComplete(draft, providers)}>Use this model</button>
            </div>
          </form>
        ) : (
          <p className="model-note">This server codes notes with its own model only.</p>
        )}
      </div>
    </div>
  );
}
