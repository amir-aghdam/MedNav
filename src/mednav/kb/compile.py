"""Compile a graph folder (YAML, see kb/demo) into the runtime pack.

  compile_graph(Path("kb/demo"), Path("kb/build"))  ->  kb/build/pack.json

The folder holds external_codes.yaml (every code with its description), the vocabulary files (concepts, facets,
families, rules; one file per domain under domains/) and, optionally, ncci.yaml (Medicare code pairs). The
build refuses a graph that fails its checks: unknown references, overlapping family members, unreachable codes.
"""
from __future__ import annotations

from pathlib import Path

import networkx as nx
import yaml

from mednav.kb.curated import load_curated
from mednav.kb.graph import POLICY, curated_graph
from mednav.kb.pack import Pack, from_graph
from mednav.kb.validate import validate as check_graph

NCCI_SOURCE = "graph:ncci"


def add_ncci(g: nx.MultiDiGraph, path: Path) -> None:
    """Medicare NCCI procedure-to-procedure pairs among the graph's codes, as NCCI_PTP edges."""
    if not path.exists():
        return
    pairs = yaml.safe_load(path.read_text())["pairs"]
    g.add_node(f"source:{NCCI_SOURCE}", type="Source", kind="curated", page=None, bbox=None, section="NCCI",
               code=None, text="Medicare NCCI procedure-to-procedure edits", status="reviewed")
    for col1, col2, indicator in pairs:
        for code in (col1, col2):
            if f"code:{code}" not in g:
                raise ValueError(f"ncci.yaml pairs a code that is not in the graph: {code}")
        if indicator not in (0, 1):
            raise ValueError(f"ncci.yaml: indicator must be 0 or 1, got {indicator} for {col1}-{col2}")
        g.add_edge(f"code:{col1}", f"code:{col2}", type="NCCI_PTP", indicator=indicator, policy=POLICY,
                   src=NCCI_SOURCE)


def compile_graph(graph_dir: Path, out_dir: Path) -> Pack:
    """Load, check and compile a graph folder; writes out_dir/pack.json."""
    curated = load_curated(graph_dir)
    g = curated_graph(curated)
    add_ncci(g, graph_dir / "ncci.yaml")
    pack = from_graph(g, POLICY)
    checks = check_graph(pack)
    if checks["problems"]:
        raise ValueError(f"graph fails {len(checks['problems'])} checks: {checks['problems'][:5]}")
    out_dir.mkdir(parents=True, exist_ok=True)
    pack.save(out_dir / "pack.json")
    return pack
