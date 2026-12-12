"""The guideline graph: a graph folder (YAML) is checked and compiled into the runtime pack.

- curated.py   load and validate codes, concepts, facets, decision tables and rules
- graph.py     the typed networkx graph
- validate.py  build-time checks (reachable codes, add-on primaries)
- pack.py      the frozen runtime model the engine loads
- compile.py   graph folder -> pack.json
"""
