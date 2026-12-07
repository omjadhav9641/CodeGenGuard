from typing import Dict, List, Any, Optional
import networkx as nx


def compute_change_impact(
    G: nx.DiGraph,
    target_file: str,
    max_depth: int = 3,
) -> Dict[str, Any]:
    """
    Given a target file, compute all files that depend on it (ancestors in G where A -> B means A imports B).
    Traverses up to max_depth.
    Returns direct and indirect dependents, each with:
      - file: string
      - depth: int
      - path: list of strings (e.g. ['a.py', 'b.py', 'target.py'])
      - path_str: string formatted as 'a.py -> b.py -> target.py'
    """
    target = target_file.replace("\\", "/")

    result: Dict[str, Any] = {
        "target_file": target,
        "max_depth": max_depth,
        "found_in_graph": False,
        "total_impacted": 0,
        "direct_count": 0,
        "indirect_count": 0,
        "direct": [],
        "indirect": [],
    }

    if not G.has_node(target):
        return result

    result["found_in_graph"] = True

    # Reverse graph: edge B -> A in G_rev means A imports B (i.e. A depends on B)
    # So BFS from target in G_rev explores files impacted by target
    G_rev = G.reverse(copy=False)

    direct_list: List[Dict[str, Any]] = []
    indirect_list: List[Dict[str, Any]] = []

    # Using single-source shortest path lengths in G_rev
    try:
        lengths = nx.single_source_shortest_path_length(G_rev, target, cutoff=max_depth)
    except Exception:
        lengths = {}

    for dependent_node, depth in sorted(lengths.items(), key=lambda x: (x[1], x[0])):
        if dependent_node == target or depth == 0:
            continue

        # In G, dependent_node imports ... imports target
        try:
            path = nx.shortest_path(G, source=dependent_node, target=target)
        except Exception:
            path = [dependent_node, target]

        path_str = " -> ".join(path)
        impact_entry = {
            "file": dependent_node,
            "depth": depth,
            "path": path,
            "path_str": path_str,
        }

        if depth == 1:
            direct_list.append(impact_entry)
        else:
            indirect_list.append(impact_entry)

    result["direct"] = direct_list
    result["indirect"] = indirect_list
    result["direct_count"] = len(direct_list)
    result["indirect_count"] = len(indirect_list)
    result["total_impacted"] = len(direct_list) + len(indirect_list)

    return result
