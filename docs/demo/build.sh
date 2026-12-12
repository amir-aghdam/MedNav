#!/usr/bin/env bash
# Build the online demo page (docs/demo): the interface from frontend/, MedNav as a wheel, the compiled demo graph
# and the demo cases. backend.js and backend.py run it in the browser with Pyodide; nothing in src/ or frontend/
# changes. Run from anywhere; needs uv and Node.js.
set -euo pipefail

DEMO="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DEMO/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

rm -rf "$DEMO/py" "$DEMO/assets" "$DEMO/index.html"
mkdir -p "$DEMO/py"
(cd "$ROOT" && uv build --wheel -q -o "$DEMO/py" && uv run -q mednav build-kb --out "$TMP/kb" >/dev/null)
rm -f "$DEMO/py/.gitignore"     # uv build writes one; the page needs these files published
# The wheel sits in a folder named by its hash (py/wheel.txt points to it), so a cached older wheel is never reused.
WHEEL="$(cd "$DEMO/py" && ls mednav-*.whl)"
HASH="$(shasum -a 256 "$DEMO/py/$WHEEL" | cut -c1-10)"
mkdir -p "$DEMO/py/$HASH" && mv "$DEMO/py/$WHEEL" "$DEMO/py/$HASH/"
echo "py/$HASH/$WHEEL" > "$DEMO/py/wheel.txt"
cp "$TMP/kb/pack.json" "$DEMO/py/"
mkdir -p "$DEMO/py/cases"
cp "$ROOT"/kb/demo/cases/*.yaml "$DEMO/py/cases/"
(cd "$DEMO/py/cases" && ls *.yaml > index.txt)

(cd "$ROOT/frontend" && npx -y pnpm@10.12.1 install --frozen-lockfile >/dev/null \
  && npx -y pnpm@10.12.1 exec vite build --base ./ --outDir "$TMP/ui" --emptyOutDir >/dev/null)
cp -R "$TMP/ui/assets" "$DEMO/assets"
cp "$TMP/ui/favicon.svg" "$DEMO/favicon.svg"

# The interface's page, with the demo's bridge loaded before the interface.
# backend.js and demo.css keep their names, so each link carries a hash of the file: browsers that cached an older
# demo fetch the new one.
python3 - "$TMP/ui/index.html" "$DEMO/index.html" "$DEMO" <<'PY'
import hashlib, sys
html = open(sys.argv[1]).read()
v = lambda name: hashlib.sha256(open(f"{sys.argv[3]}/{name}", "rb").read()).hexdigest()[:10]
bridge = (f'    <link rel="stylesheet" href="./demo.css?v={v("demo.css")}">\n'
          '    <script src="https://cdn.jsdelivr.net/pyodide/v0.26.4/full/pyodide.js"></script>\n'
          f'    <script src="./backend.js?v={v("backend.js")}"></script>\n')
html = html.replace("<title>MedNav</title>", "<title>MedNav demo</title>", 1).replace("</head>", bridge + "  </head>", 1)
open(sys.argv[2], "w").write(html)
PY
echo "Built $DEMO"
