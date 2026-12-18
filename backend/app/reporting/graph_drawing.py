from __future__ import annotations

from typing import Any

import networkx as nx
from reportlab.graphics.shapes import Circle, Drawing, Line, String
from reportlab.lib import colors

_BASIS_COLOR = {
    "verified": colors.HexColor("#15803d"),
    "inferred": colors.HexColor("#b45309"),
    "manual": colors.HexColor("#475569"),
}


def relationship_drawing(graph_data: dict[str, Any], *, width: float = 500, height: float = 250):
    """Return a small deterministic vector diagram, or None when no links exist."""
    nodes = graph_data.get("nodes", [])
    edges = graph_data.get("edges", [])
    graph = nx.Graph()
    for node in nodes:
        graph.add_node(node["id"], label=node["label"])
    for edge in edges:
        graph.add_edge(edge["src"], edge["dst"], **edge)
    if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
        return None

    # Keep the vector readable in reports with large graphs; the relationship table remains complete.
    selected_nodes = list(graph.nodes)[:35]
    view = graph.subgraph(selected_nodes).copy()
    positions = nx.spring_layout(view, seed=41, iterations=60, weight=None)
    drawing = Drawing(width, height)
    pad_x, pad_y = 38, 32
    scaled = {
        node: (pad_x + (float(point[0]) + 1) * (width - 2 * pad_x) / 2,
               pad_y + (float(point[1]) + 1) * (height - 2 * pad_y) / 2)
        for node, point in positions.items()
    }

    for src, dst, data in view.edges(data=True):
        x1, y1 = scaled[src]
        x2, y2 = scaled[dst]
        color = _BASIS_COLOR.get(data.get("basis", "manual"), colors.grey)
        drawing.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=1.15, strokeOpacity=0.75))
        label = str(data.get("label", ""))[:18]
        if label:
            drawing.add(String((x1 + x2) / 2, (y1 + y2) / 2 + 3, label,
                               fontName="Helvetica", fontSize=5.5, fillColor=color))

    for node, data in view.nodes(data=True):
        x, y = scaled[node]
        drawing.add(Circle(x, y, 9, fillColor=colors.HexColor("#dbeafe"),
                           strokeColor=colors.HexColor("#334155"), strokeWidth=0.8))
        label = str(data.get("label", node))[:22]
        drawing.add(String(x + 11, y - 2, label, fontName="Helvetica", fontSize=6.5,
                           fillColor=colors.HexColor("#0f172a")))
    return drawing
