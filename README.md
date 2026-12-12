<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/static/images/logo-dark.svg">
    <img src="docs/static/images/logo.svg" alt="MedNav" width="320">
  </picture>
</p>

<p align="center">
  <b>Grounding LLM agents in executable guideline graphs for surgical procedure coding</b>
</p>

<p align="center">
  <a href="https://amir-aghdam.github.io/MedNav/">Project page</a> ·
  <a href="https://amir-aghdam.github.io/MedNav/demo/">Live demo</a> ·
  <a href="https://arxiv.org/abs/2612.11687">Paper</a> ·
  <a href="https://amir-aghdam.github.io/MedNav/#video">Video</a>
</p>

---

MedNav turns an operative note into CPT procedure codes without letting the language model guess them.

- **The model navigates, it never names a code.** An LLM agent walks a knowledge graph compiled from coding
  guidelines and records each fact with a verbatim quote from the note.
- **A deterministic executor decides.** It picks between sibling codes, applies add-on, bundling and unit rules,
  and checks every encoded rule before a code is shown.
- **When the note is silent, it asks.** A missing fact becomes one targeted question for the surgeon. The answer
  re-runs the executor instantly, with no new model call.

<p align="center">
  <img src="docs/static/images/mednav-workflow.png" alt="MedNav workflow: compile the guidelines into a graph, the LLM navigates and the executor decides, the surgeon answers what the note leaves out" width="900">
</p>

## Contents

- [Quick start](#quick-start)
- [Choosing a model](#choosing-a-model)
- [Using your own graph](#using-your-own-graph)
- [Serving options](#serving-options)
- [Repository layout](#repository-layout)
- [Citation](#citation)
- [License](#license)

## Quick start

You need Python 3.12+ with [uv](https://docs.astral.sh/uv/), and Node.js 20+ for the interface.

```bash
uv sync
uv run mednav build-kb                                     # compile the demo graph (kb/demo)
(cd frontend && npx pnpm@10 install && npx pnpm@10 build)  # build the interface
uv run mednav serve --user-models all --ui frontend/dist
```

Open <http://localhost:8000>. The **demo cases** (a cerebral angiogram, a vasospasm treatment and a shunt revision)
replay recorded runs on synthetic notes, so they need no model or key. To code your own notes, open **Model settings** (top left)
and choose a model.

With Docker instead:

```bash
docker build -t mednav .
docker run -p 8000:8000 -e MODEL= -e BASE_URL= -e USER_MODELS=all mednav
```

## Choosing a model

MedNav works with any model that can answer in JSON. Pick one on the command line with `--provider`, or let each
visitor pick one in the interface with `--user-models`.

| `--provider` | Where the model runs | API key from |
|---|---|---|
| `compatible` (default) | your own OpenAI-compatible server: vLLM, SGLang, Ollama, LM Studio (`--base-url`) | `MEDNAV_API_KEY`, if needed |
| `openai` | OpenAI | `OPENAI_API_KEY` |
| `anthropic` | Anthropic | `ANTHROPIC_API_KEY` |
| `gemini` | Google Gemini | `GEMINI_API_KEY` |
| `openrouter` | OpenRouter | `OPENROUTER_API_KEY` |

```bash
# A model on your own machine or cluster
vllm serve openai/gpt-oss-120b --port 8001
uv run mednav serve --model openai/gpt-oss-120b --base-url http://localhost:8001/v1 --ui frontend/dist

# A hosted model
export OPENAI_API_KEY=...
uv run mednav serve --provider openai --model gpt-5 --ui frontend/dist
```

Keys are read only from environment variables, never from a command-line flag. With `--user-models`, a visitor's
key stays in their browser tab and is used only for that run; it is never stored or logged.

## Using your own graph

A graph is a folder of YAML files. `kb/demo` is a complete example to copy from.

| File | What it holds |
|---|---|
| `external_codes.yaml` | every code, with a short description, add-on flag and unit limit |
| `domains/<area>.yaml` | one clinical area: its procedures (concepts), the facts that tell codes apart (facets), families of sibling codes with their decision tables, and rules |
| `ncci.yaml` *(optional)* | pairs of codes that may not be billed together |
| `concepts.yaml`, `facets.yaml`, `families.yaml`, `rules.yaml` | shared entries used across areas |

A family is a decision table: each code lists the facts that select it.

```yaml
families:
  carotid_angiography:
    concept: carotid_angiography
    label: Carotid angiogram
    members:
      "36223": {carotid_vessel_selected: common_carotid_or_innominate, carotid_imaging: intracranial}
      "36224": {carotid_vessel_selected: internal_carotid, carotid_imaging: intracranial}
```

Rules cover add-ons (`addon_of`), exclusions (`excluded_by`), unit counts (`counts`), frequency limits
(`frequency`), documentation requirements (`requires_doc`) and implied steps (`implied_by`); see `kb/demo` for
one of each. Compile and serve:

```bash
uv run mednav build-kb --graph path/to/your-graph --out path/to/build
MEDNAV_KB_BUILD=path/to/build uv run mednav serve --user-models all --ui frontend/dist
```

The build refuses a graph with unknown references, two codes in a family that the same facts could select, codes
that no facts can reach, or add-ons without a primary code, and it lists every problem it finds.

## Serving options

| Option | Effect |
|---|---|
| `--user-models all` | visitors choose a model and paste their own key (or a list such as `openai,anthropic`) |
| `--max-runs-per-hour N` | model runs per visitor per hour |
| `--max-concurrent-runs N` | model runs streaming at once |
| `--max-note-chars N` | longest note accepted |
| `--audit-dir DIR` | audit log of every run (codes, versions and a hash of the note, never its text) |
| `--no-demo` | hide the demo cases |

Serve a public instance over HTTPS.

## Repository layout

| Path | Contents |
|---|---|
| `src/mednav/agent` | the LLM agent: tools, actions, model providers |
| `src/mednav/core` | the executor, three-valued logic, quote matching |
| `src/mednav/kb` | loading, checking and compiling a graph |
| `src/mednav/api` | HTTP API and event stream |
| `src/mednav/report.py` | PDF case report |
| `src/mednav/demo.py` | replay of the recorded demo cases |
| `frontend/` | the web interface (React) |
| `kb/demo` | the demo graph, and its demo cases (`cases/`: synthetic notes with recorded runs) |
| `docs/` | the project page, and the live demo (`docs/demo`), which runs MedNav in the browser |

## Citation

```bibtex
@misc{aghdam2026mednav,
  title         = {{MedNav}: Grounding LLM Agents in Executable Guideline Graphs for Surgical Procedure Coding},
  author        = {Aghdam, Amir and Bonk, Shawn and Alizadeh, Mahdi},
  year          = {2026},
  eprint        = {2612.11687},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CL},
  url           = {https://arxiv.org/abs/2612.11687}
}
```

## License

Code: [Apache-2.0](LICENSE). The demo graph and demo cases in `kb/demo`: CC BY 4.0. The demo graph is for
trying the system out and is not a coding reference.
