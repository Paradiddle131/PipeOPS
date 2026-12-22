"""Give a domain to what nobody assigned one, such as a source system or a dashboard."""

from collections import Counter

from .graph import Graph


def infer(graph: Graph) -> None:
    """Take the domain most neighbours have, spreading outward from the tables that were given one.

    Run this after the graph is cut for its audience, or a guess could name the domain of a hidden table.
    """
    neighbours: dict[str, list[str]] = {at: [] for at in graph.nodes}
    for source, target in graph.edges:
        neighbours[source].append(target)
        neighbours[target].append(source)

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
    for at in missing:
        if name := graph.nodes[at].get("source_name"):
            graph.nodes[at] |= {"domain": name, "domain_guessed": True}
