"""mednav command line.

  mednav build-kb [--graph DIR] [--out DIR]   compile a graph folder (default kb/demo) into pack.json
  mednav serve [--model M --base-url U] [--user-models all] [--ui frontend/dist]
                                              the web interface and API

Models: --provider compatible (default; any OpenAI-compatible server at --base-url, e.g. vLLM or Ollama),
openai, gemini, openrouter or anthropic. API keys are read from an environment variable (OPENAI_API_KEY,
GEMINI_API_KEY, OPENROUTER_API_KEY, ANTHROPIC_API_KEY, or MEDNAV_API_KEY for a compatible server; rename with
--api-key-env), never from the command line. `serve --user-models` lets users bring their own model and key.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mednav.config import REPO_ROOT, load_settings


def _pack():
    from mednav.kb.pack import Pack

    return Pack.load(load_settings().kb_build_dir / "pack.json")


KEY_ENV = {"compatible": "MEDNAV_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY",
           "openrouter": "OPENROUTER_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


def _model_config(a):
    """The model named on the command line, with its key from the environment (None when no --model)."""
    import os

    from mednav.agent.providers import ModelConfig

    if not a.model:
        return None
    env = a.api_key_env or KEY_ENV[a.provider]
    return ModelConfig(provider=a.provider, model=a.model, base_url=a.base_url, api_key=os.environ.get(env) or None,
                       effort=a.effort, max_tokens=a.max_tokens, temperature=a.temperature, seed=a.seed)


def _chat_factory(cfg):
    """A factory of chat clients for `cfg`, checked once up front so a missing key or URL fails at start-up."""
    from mednav.agent.providers import PROVIDERS, make_chat

    if PROVIDERS[cfg.provider].needs_key and not cfg.api_key:
        raise SystemExit(f"{PROVIDERS[cfg.provider].label} needs an API key: set {KEY_ENV[cfg.provider]} "
                         f"(or name another variable with --api-key-env).")
    try:
        make_chat(cfg)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    def factory():
        return make_chat(cfg)

    factory.model = cfg.model
    return factory


class _RefuseKeyFlag(argparse.Action):
    """Keys on the command line end up in shell history and process lists; this flag exists only to say so
    (without it, argparse would read `--api-key` as an abbreviation of `--api-key-env`)."""

    def __call__(self, parser, namespace, values, option_string=None):
        parser.error("pass API keys through an environment variable (see --api-key-env), not on the command line")


def _model_args(p: argparse.ArgumentParser, required: bool = True) -> None:
    from mednav.agent.providers import PROVIDERS

    p.add_argument("--provider", choices=list(PROVIDERS), default="compatible",
                   help="where the model runs (default: an OpenAI-compatible server at --base-url)")
    p.add_argument("--model", required=required)
    p.add_argument("--base-url", default=None, help="model server URL (required for --provider compatible)")
    p.add_argument("--api-key-env", default=None, help="environment variable holding the API key")
    p.add_argument("--api-key", action=_RefuseKeyFlag, help=argparse.SUPPRESS)
    p.add_argument("--temperature", type=float, default=None)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--max-tokens", type=int, default=16000, help="answer cap per step, thinking included")
    p.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], default=None,
                   help="reasoning effort (gpt-oss, OpenAI reasoning models, Claude)")


def cmd_build_kb(a) -> int:
    from mednav.kb.compile import compile_graph

    pack = compile_graph(Path(a.graph), Path(a.out or load_settings().kb_build_dir))
    print(json.dumps({"pack_version": pack.version, "codes": len(pack.codes), "families": len(pack.families)}))
    return 0


def cmd_serve(a) -> int:
    import uvicorn

    from mednav.agent.providers import PROVIDERS
    import tempfile

    from mednav.api import app as app_module
    from mednav.demo import Demo

    cfg = _model_config(a)
    policy = None
    if a.user_models:
        names = tuple(PROVIDERS) if a.user_models == "all" else tuple(n.strip() for n in a.user_models.split(","))
        unknown = [n for n in names if n not in PROVIDERS]
        if unknown:
            raise SystemExit(f"Unknown provider(s) for --user-models: {', '.join(unknown)}")
        policy = app_module.UserModelPolicy(providers=tuple(n for n in names if n != "compatible"),
                                 allow_base_url=a.user_base_url or "compatible" in names)
    demo = None if a.no_demo else Demo.load(Path(tempfile.mkdtemp(prefix="mednav-demo-")), a.demo_step_delay)
    if cfg is None and policy is None and demo is None:
        raise SystemExit("serve needs --model, --user-models, or the demo cases (drop --no-demo).")
    limits = app_module.RunLimits(runs_per_hour=a.max_runs_per_hour, concurrent=a.max_concurrent_runs,
                                  note_chars=a.max_note_chars)
    static = Path(a.ui) if a.ui else None
    uvicorn.run(app_module.create_app(_pack(), _chat_factory(cfg) if cfg else None, audit_dir=Path(a.audit_dir),
                                      static_dir=static, user_models=policy, default_model=cfg, demo=demo,
                                      limits=limits),
                host=a.host, port=a.port)
    return 0


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mednav", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("build-kb")
    p.add_argument("--graph", default=str(REPO_ROOT / "kb" / "demo"), help="graph folder (default kb/demo)")
    p.add_argument("--out", help="output folder (default MEDNAV_KB_BUILD)")
    p.set_defaults(fn=cmd_build_kb)
    p = sub.add_parser("serve")
    _model_args(p, required=False)
    p.add_argument("--user-models", default=None,
                   help="let users bring their own model and key: 'all' or a list such as openai,anthropic")
    p.add_argument("--user-base-url", action="store_true",
                   help="also accept user-supplied model URLs (only on a private network)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--audit-dir", default="runs/audit", help="JSONL audit log of every run (no note text)")
    p.add_argument("--ui", help="folder of the built interface (frontend/dist) to serve at /")
    p.add_argument("--no-demo", action="store_true", help="hide the replayed demo cases (shown by default)")
    p.add_argument("--demo-step-delay", type=float, default=0.6, help="seconds between replayed demo steps")
    p.add_argument("--max-runs-per-hour", type=int, default=None, help="model runs per visitor per hour")
    p.add_argument("--max-concurrent-runs", type=int, default=None, help="model runs streaming at once")
    p.add_argument("--max-note-chars", type=int, default=None, help="longest note accepted")
    p.set_defaults(fn=cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
