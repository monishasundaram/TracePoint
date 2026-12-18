from __future__ import annotations

import io
import json
from typing import Any

import networkx as nx


def graph_json(graph: nx.MultiDiGraph) -> bytes:
    nodes = [
        {"id": node, **attrs}
        for node, attrs in sorted(graph.nodes(data=True), key=lambda item: item[0])
    ]
    edges = [
        {"source": src, "target": dst, **attrs}
        for src, dst, _, attrs in sorted(
            graph.edges(keys=True, data=True),
            key=lambda item: (item[0], item[1], str(item[2])),
        )
    ]
    return json.dumps(
        {"directed": True, "multigraph": True, "nodes": nodes, "edges": edges},
        ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False,
    ).encode("utf-8")


def _graphml_value(value: Any) -> str | int | float | bool:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def graph_graphml(graph: nx.MultiDiGraph) -> bytes:
    serializable = nx.MultiDiGraph()
    for key, attrs in graph.nodes(data=True):
        serializable.add_node(key, **{k: _graphml_value(v) for k, v in attrs.items()})
    for src, dst, edge_key, attrs in graph.edges(keys=True, data=True):
        serializable.add_edge(src, dst, key=str(edge_key), **{k: _graphml_value(v) for k, v in attrs.items()})
    buffer = io.BytesIO()
    nx.write_graphml(serializable, buffer, encoding="utf-8")
    return buffer.getvalue()
