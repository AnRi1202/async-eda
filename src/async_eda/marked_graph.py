"""Timed marked graphs for two-phase click networks.

Every comparator in a click controller is one place of a marked graph.  Let
v(k) be the k-th firing of node v after reset (v(0) is the reset event).

  "equal"  comparator, peer u: v(k+1) waits for u(k)    -> edge u->v, 1 token
  "differ" comparator, peer u: v(k+1) waits for u(k+1)  -> edge u->v, 0 tokens

This holds because every phase bit is reset to 0 and toggles once per firing.
The comparators only see firing counts modulo two, so an edge is meaningful
only while its place holds zero or one token; ``unsafe_edges`` checks that.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Hashable, Iterable

Node = Hashable


@dataclass(frozen=True)
class Edge:
    src: Node
    dst: Node
    tokens: int      # 0 or 1
    delay: float = 0.0


def adjacency(edges: Iterable[Edge]) -> dict[Node, list[Edge]]:
    adj: dict[Node, list[Edge]] = defaultdict(list)
    for e in edges:
        adj[e.src].append(e)
    return adj


def sccs(nodes: Iterable[Node], succ: Callable[[Node], Iterable[Node]]) -> list[list[Node]]:
    """Tarjan, iterative.  Components come out in reverse topological order."""
    index: dict[Node, int] = {}
    low: dict[Node, int] = {}
    on: set[Node] = set()
    stack: list[Node] = []
    out: list[list[Node]] = []
    for root in nodes:
        if root in index:
            continue
        index[root] = low[root] = len(index)
        stack.append(root)
        on.add(root)
        work = [(root, iter(succ(root)))]
        while work:
            v, it = work[-1]
            for w in it:
                if w not in index:
                    index[w] = low[w] = len(index)
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(succ(w))))
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        comp.append(w)
                        if w == v:
                            break
                    out.append(comp)
    return out


def token_free_cycle(edges: Iterable[Edge]) -> list[Node] | None:
    """Nodes of a cycle without tokens (a deadlock), or None if the graph is live."""
    adj: dict[Node, set[Node]] = defaultdict(set)
    nodes: dict[Node, None] = {}
    for e in edges:
        nodes[e.src] = nodes[e.dst] = None
        if e.tokens == 0:
            adj[e.src].add(e.dst)
    for comp in sccs(nodes, lambda v: adj[v]):
        if len(comp) > 1 or comp[0] in adj[comp[0]]:
            return comp
    return None


def min_tokens(edges: Iterable[Edge], src: Node, limit: int = 2) -> dict[Node, int]:
    """Fewest tokens on any path src->v, for paths of at most ``limit`` tokens."""
    adj = adjacency(edges)
    best = {src: 0}
    layer = [src]
    for t in range(limit + 1):
        following, stack = [], list(layer)
        while stack:
            v = stack.pop()
            if best.get(v) != t:
                continue
            for e in adj[v]:
                n = t + e.tokens
                if n <= limit and n < best.get(e.dst, limit + 1):
                    best[e.dst] = n
                    (stack if n == t else following).append(e.dst)
        layer = following
    return best


def unsafe_edges(edges: Iterable[Edge]) -> list[Edge]:
    """Edges whose place can hold more than one token.

    In a live marked graph the bound of a place is the fewest tokens on a cycle
    through it (Commoner et al., 1971).
    """
    edges = list(edges)
    reach: dict[Node, dict[Node, int]] = {}
    bad = []
    for e in edges:
        if e.dst not in reach:
            reach[e.dst] = min_tokens(edges, e.dst, limit=1)
        if reach[e.dst].get(e.src, 9) + e.tokens > 1:
            bad.append(e)
    return bad


def longest(edges: Iterable[Edge], src: Node, tokens: int = 1) -> dict[Node, list[float | None]]:
    """Longest delay from src(k) to v(k+t) over causal paths with exactly t tokens.

    Returns v -> [value for t = 0, ..., tokens]; None where no such path exists.
    Requires a live graph, so the zero-token subgraph is acyclic.  The value is a
    lower bound on the separation of the two events for k >= 1; reset events
    (k = 0) are simultaneous and are not ordered by any edge.
    """
    edges = list(edges)
    zero: dict[Node, list[Edge]] = defaultdict(list)
    one: list[Edge] = []
    nodes: dict[Node, None] = {src: None}
    for e in edges:
        nodes[e.src] = nodes[e.dst] = None
        zero[e.src].append(e) if e.tokens == 0 else one.append(e)
    order = [c[0] for c in reversed(sccs(nodes, lambda v: [e.dst for e in zero[v]]))]
    out: dict[Node, list[float | None]] = {v: [None] * (tokens + 1) for v in nodes}
    out[src][0] = 0.0
    for t in range(tokens + 1):
        if t:
            for e in one:
                base = out[e.src][t - 1]
                if base is not None and (out[e.dst][t] is None or base + e.delay > out[e.dst][t]):
                    out[e.dst][t] = base + e.delay
        for v in order:
            base = out[v][t]
            if base is None:
                continue
            for e in zero[v]:
                if out[e.dst][t] is None or base + e.delay > out[e.dst][t]:
                    out[e.dst][t] = base + e.delay
    return out


def cycle_time(edges: Iterable[Edge], stop: float = float("inf")) -> tuple[float, list[Edge]]:
    """Maximum cycle ratio (delay per token) and one critical cycle.

    Gives up as soon as some cycle has a ratio above ``stop`` and returns that cycle.
    """
    edges = list(edges)
    number: dict[Node, int] = {}
    for e in edges:
        number.setdefault(e.src, len(number))
        number.setdefault(e.dst, len(number))
    n = len(number)
    flat = [(number[e.src], number[e.dst], e.delay, e.tokens, e) for e in edges]

    def parent_cycle(via: list) -> list[Edge] | None:
        """A cycle of the predecessor graph has positive weight, so there is no need to wait n rounds."""
        color = [0] * n
        for root in range(n):
            v = root
            while via[v] is not None and color[v] == 0:
                color[v] = root + 1
                v = via[v][0]
            if via[v] is not None and color[v] == root + 1:
                cycle, w = [], v
                while True:
                    cycle.append(via[w][4])
                    w = via[w][0]
                    if w == v:
                        return cycle[::-1]
            if color[v] == 0:
                color[v] = root + 1
        return None

    ratio, critical = 0.0, []
    while True:
        weighted = [(a, b, d - ratio * t, x) for x in flat for a, b, d, t, _ in (x,)]
        dist, via = [0.0] * n, [None] * n
        cycle = None
        for _ in range(n + 1):
            changed = False
            for a, b, w, x in weighted:
                d = dist[a] + w
                if d > dist[b] + 1e-9:
                    dist[b], via[b], changed = d, x, True
            if not changed:
                return ratio, critical
            cycle = parent_cycle(via)
            if cycle is not None:
                break
        if cycle is None:
            raise RuntimeError("cycle ratio: no convergence")
        tokens = sum(e.tokens for e in cycle)
        if tokens == 0:
            raise ValueError("token-free cycle: the network deadlocks")
        better = sum(e.delay for e in cycle) / tokens
        if better <= ratio + 1e-9:
            return ratio, critical
        ratio, critical = better, cycle
        if ratio > stop:
            return ratio, critical
