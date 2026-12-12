/**
 * useClipboard: copy text and report the outcome on the button itself.
 *
 * Uses the async clipboard API and falls back to a hidden textarea with
 * execCommand for contexts where the API is unavailable. The returned status
 * drives the button label: idle, done ("Copied") for 1.6 s, failed for 2 s.
 */
import { useCallback, useEffect, useRef, useState } from "react";

export type CopyStatus = "idle" | "done" | "failed";

async function writeClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to the legacy path.
  }
  try {
    const el = document.createElement("textarea");
    el.value = text;
    el.setAttribute("readonly", "");
    el.style.position = "fixed";
    el.style.opacity = "0";
    document.body.appendChild(el);
    el.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(el);
    return ok;
  } catch {
    return false;
  }
}

export function useClipboard(): { status: CopyStatus; copy: (text: string) => Promise<void> } {
  const [status, setStatus] = useState<CopyStatus>("idle");
  const timer = useRef<number | null>(null);

  useEffect(() => () => {
    if (timer.current) window.clearTimeout(timer.current);
  }, []);

  const copy = useCallback(async (text: string) => {
    const ok = await writeClipboard(text);
    setStatus(ok ? "done" : "failed");
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setStatus("idle"), ok ? 1600 : 2000);
  }, []);

  return { status, copy };
}
