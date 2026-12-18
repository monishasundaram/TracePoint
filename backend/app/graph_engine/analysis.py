from __future__ import annotations

import networkx as nx


MAX_EXACT_CENTRALITY_NODES = 2000


def analyze_graph(graph: nx.MultiDiGraph) -> dict:
    """Return explainable, deterministic structural metrics for the graph's weak components."""
    undirected = nx.Graph()
    undirected.add_nodes_from(graph.nodes(data=True))
    undirected.add_edges_from((src, dst) for src, dst in graph.edges())
    components = [set(c) for c in nx.connected_components(undirected)]
    components.sort(key=lambda c: (-len(c), sorted(c)))
    if len(undirected) > MAX_EXACT_CENTRALITY_NODES:
        raise ValueError(f"Graph has {len(undirected)} nodes; centrality analysis is limited to {MAX_EXACT_CENTRALITY_NODES}.")
    centrality = nx.betweenness_centrality(undirected, normalized=True, weight=None)
    degrees = {
        node: int(graph.in_degree(node) + graph.out_degree(node)) for node in graph.nodes
    }
    metrics = []
    for node in sorted(graph.nodes, key=lambda n: (-centrality.get(n, 0.0), -degrees.get(n, 0), n)):
        attrs = graph.nodes[node]
        metrics.append({
            "id": node, "node_type": attrs.get("node_type"), "label": attrs.get("label"),
            "display_id": attrs.get("display_id"), "degree": degrees[node],
            "betweenness": round(float(centrality.get(node, 0.0)), 8),
        })
    clusters = [
        sorted(c) for c in components if len(c) > 1
    ]
    return {
        "node_count": graph.number_of_nodes(), "edge_count": graph.number_of_edges(),
        "component_count": len(components), "components": [sorted(c) for c in components],
        "clusters": clusters, "nodes": metrics,
    }
