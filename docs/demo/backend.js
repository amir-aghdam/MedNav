// The demo page's bridge: loads MedNav into the browser with Pyodide and answers the interface's /api/v1
// requests from backend.py, so the page runs without a server. Loaded before the interface; requests made
// while Python is still loading wait for it.
(() => {
  const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
  const here = new URL(".", document.currentScript.src);
  const asset = (path) => new URL(path, here).href;

  // A small status pill while Python loads.
  const status = document.createElement("div");
  status.className = "demo-status";
  status.textContent = "Loading MedNav in your browser…";
  document.addEventListener("DOMContentLoaded", () => document.body.append(status));

  const ready = (async () => {
    const py = await loadPyodide({ indexURL: PYODIDE });
    await py.loadPackage(["micropip", "pydantic", "pyyaml", "networkx", "jsonschema", "pillow"]);
    // Revalidate every file, so a browser that cached an older demo picks up the new one.
    const text = async (path) => (await fetch(asset(path), { cache: "no-cache" })).text();
    py.FS.mkdirTree("/demo/cases");
    py.FS.writeFile("/demo/pack.json", await text("py/pack.json"));
    for (const name of (await text("py/cases/index.txt")).split("\n").filter(Boolean)) {
      py.FS.writeFile(`/demo/cases/${name}`, await text(`py/cases/${name}`));
    }
    py.FS.writeFile("/demo/backend.py", await text("backend.py"));
    const wheel = asset((await text("py/wheel.txt")).trim());
    await py.runPythonAsync(`
import sys, types, micropip
sys.modules["httpx"] = types.ModuleType("httpx")    # the demo case never calls a model
await micropip.install(["${wheel}", "reportlab==4.2.5", "chardet"], deps=False)
sys.path.insert(0, "/demo")
`);
    const backend = py.pyimport("backend");
    status.textContent = "Ready";
    status.classList.add("is-ready");
    setTimeout(() => status.remove(), 1500);
    return backend;
  })();
  ready.catch((error) => {
    console.error(error);
    status.textContent = "MedNav could not load in this browser. Try a recent Chrome, Edge, Firefox or Safari.";
    status.classList.add("is-error");
  });

  // A compact note inside the note box, which stays as in the full system: this page runs the demo cases,
  // and the repository has the rest. The interface re-creates the box on every new case, so the note is re-attached
  // whenever it is missing.
  const REPO = "https://github.com/amir-aghdam/MedNav";
  const welcome = () => {
    const editor = document.querySelector(".entry-editor");
    if (!editor || editor.querySelector(".demo-note")) return;
    const box = editor.querySelector("textarea");
    if (box) { box.readOnly = true; box.tabIndex = -1; }
    const note = document.createElement("div");
    note.className = "demo-note";
    note.innerHTML = `<span class="demo-note-dot"></span>Live demo: pick a case below
      <span class="demo-note-info">
        <button type="button" class="demo-note-i" aria-label="About this demo" aria-describedby="demo-about">i</button>
        <span class="demo-note-pop" id="demo-about" role="tooltip">Coding a new note needs a language model, so this page
          replays the agent's recorded steps on synthetic notes. Everything else (the graph, rules, questions, what-if
          and report) is computed live in your browser, and nothing leaves your machine.</span>
      </span>
      <span class="demo-note-sep">·</span>
      <a href="${REPO}#quick-start" target="_blank" rel="noopener">code your own notes with MedNav on GitHub →</a>`;
    editor.append(note);
  };
  new MutationObserver(welcome).observe(document.documentElement, { childList: true, subtree: true });

  const json = (body, status = 200) =>
    new Response(body, { status, headers: { "Content-Type": "application/json" } });

  const stream = (run) => new Response(new ReadableStream({
    async start(controller) {
      const enc = new TextEncoder();
      try {
        await run((chunk) => controller.enqueue(enc.encode(chunk)));
      } catch (error) {
        console.error(error);
      }
      controller.close();
    },
  }), { headers: { "Content-Type": "text/event-stream" } });

  const route = async (path, init) => {
    const backend = await ready;
    const body = init && typeof init.body === "string" ? init.body : "{}";
    let m;
    if (path === "models") return json(backend.models());
    if (path === "demo") return json(backend.demo_cases());
    if (path === "demo/run") return stream((push) => backend.demo_run(body, push));
    if ((m = path.match(/^runs\/([^/]+)\/answers$/))) return stream((push) => backend.answers(decodeURIComponent(m[1]), body, push));
    if ((m = path.match(/^runs\/([^/]+)\/whatif$/))) {
      try {
        return json(backend.preview(decodeURIComponent(m[1]), body));
      } catch (error) {
        return json(JSON.stringify({ detail: String(error.message || error).split("\n").pop() }), 422);
      }
    }
    if (path === "report") {
      const bytes = backend.report(body).toJs();
      return new Response(bytes, { headers: { "Content-Type": "application/pdf" } });
    }
    if (path === "health") return json(JSON.stringify({ status: "ok" }));
    return json(JSON.stringify({ detail: "This online demo runs the demo case only. Install MedNav to code your own notes." }), 400);
  };

  const realFetch = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    const i = url.pathname.indexOf("/api/v1/");
    return i === -1 ? realFetch(input, init) : route(url.pathname.slice(i + "/api/v1/".length), init);
  };
})();
