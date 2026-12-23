"""Give a domain to what nobody assigned one, such as a source system or a dashboard."""

from collections import Counter

from .graph import Graph


def infer(graph: Graph) -> None:
    """Take the domain most neighbours have, spreading outward from the tables that were given one.

    What no given domain reaches starts from the names of its dbt sources instead.
    Run this after the graph is cut for its audience, or a guess could name the domain of a hidden table.
    """
    neighbours: dict[str, list[str]] = {at: [] for at in graph.nodes}
    for source, target in graph.edges:
        neighbours[source].append(target)
        neighbours[target].append(source)

    _spread(graph, neighbours)
    for node in graph.nodes.values():
        if not node.get("domain") and (name := node.get("source_name")):
            node |= {"domain": name, "domain_guessed": True}
    _spread(graph, neighbours)


def _spread(graph: Graph, neighbours: dict[str, list[str]]) -> None:
    missing = [at for at, node in graph.nodes.items() if not node.get("domain")]
    while missing:
        found = {}
        for at in missing:
            votes = Counter(d for n in neighbours[at] if (d := graph.nodes[n].get("domain")))
            if votes:
                found[at] = min(votes, key=lambda d: (-votes[d], d))
        if not found:
            break
        for at, domain in found.items():
            graph.nodes[at] |= {"domain": domain, "domain_guessed": True}
        missing = [at for at in missing if at not in found]
