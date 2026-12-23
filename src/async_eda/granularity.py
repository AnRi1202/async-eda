"""Cycle-time lower bound of a register partition, and partitions chosen by it.

Every correct control network contains, for each dependency i -> j between two
regions, a path i -> j with at most one token that is at least as long as the
required separation (B1), and a token-free path j -> i (B2).  A path that enters
a controller costs at least one controller latency ``ack``.  Replace the edges
of any cycle of the *dependency graph* below by those paths: the result is a
closed walk of the network with no more tokens and no less delay.  The maximum
cycle ratio of the dependency graph is therefore a lower bound on the cycle time
of every correct network over the same partition, and the directly sized network
meets it up to the rounding of its delay lines (and the latency of the input
acknowledge join, if that is on the critical cycle).

Merging i and j replaces the request/acknowledge pair by one self loop and saves
the acknowledge ripple.  ``merge_for_cycle`` merges only where that is needed to
reach a target cycle time.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict

from .desync import SINK
from .marked_graph import Edge, cycle_time, sccs
from .regions import IN, OUT, Design

Need = dict[tuple, float]                # dependency -> required separation, margin included


def dependency_graph(need: Need, ack: float, env: tuple[float, ...] = (0.0, 0.0), *, join: bool = False) -> list[Edge]:
    """``env``: delay from the phase register to the port, plus that of the environment if known, at
    the input (hs_ack_o) and at the output (hs_req_o). A third value is the latency of an arc from a
    port to a controller, which has no phase register and is shorter than ``ack``.

    ``join`` adds the controller that collects several input acknowledges. A minimised network may
    do without it, so it is no part of the bound, but the directly sized network has it.
    """
    edges, entry = [], env[2] if len(env) > 2 else ack
    join = join and ((IN, OUT) in need or sum(i == IN for i, _ in need) > 1)
    for (i, j), d in need.items():
        d = max(d - (env[1] if j == OUT else 0.0), entry if i == IN else ack)    # the request leaves after the port delay
        if i == IN:
            edges.append(Edge(IN, SINK if j == OUT else j, 0, d))
            edges.append(Edge(j, IN, 1, env[0] + (ack if j == OUT or join else 0.0)))
        elif j == OUT:
            edges += [Edge(i, SINK, 1, d), Edge(OUT, i, 0, entry)]
        else:
            edges.append(Edge(i, j, 1, d))
            if i != j:
                edges.append(Edge(j, i, 0, ack))
    return edges + [Edge(SINK, OUT, 0, env[1]), Edge(OUT, SINK, 1, entry)]


def cycle_bound(need: Need, ack: float, env: tuple[float, ...] = (0.0, 0.0)) -> tuple[float, list[Edge]]:
    return cycle_time(dependency_graph(need, ack, env))


def budgets(need: Need, ack: float, env: tuple[float, ...], cycle: float) -> Need:
    """Longest separation each dependency may need on its own without raising the cycle time above ``cycle``.

    Weighted with cycle * tokens - delay the graph has no negative cycle, and the lightest cycle
    through a request edge is the slack of its dependency. ``cycle`` is raised to the bound of the
    direct network if it lies below.
    """
    edges = dependency_graph(need, ack, env, join=True)
    cycle = max(cycle, cycle_time(edges)[0])
    out, entry = {}, env[2] if len(env) > 2 else ack
    for target in {i for i, _ in need}:                       # lightest path from every node to the target
        dist = {target: 0.0}
        for _ in range(len(edges)):
            changed = False
            for e in edges:
                if e.dst in dist:
                    d = dist[e.dst] + cycle * e.tokens - e.delay
                    if d < dist.get(e.src, math.inf) - 1e-9:
                        dist[e.src], changed = d, True
            if not changed:
                break
        for (i, j), d in need.items():
            if i == target:
                node = SINK if j == OUT else j
                spare = cycle * (0 if i == IN else 1) - max(d - (env[1] if j == OUT else 0.0), entry if i == IN else ack) + dist[node]
                out[i, j] = d + max(0.0, spare)
    return out


def coarsen(need: Need, where: dict) -> Need:
    out: Need = {}
    for (i, j), d in need.items():
        key = (where.get(i, i), where.get(j, j))
        out[key] = max(out.get(key, 0.0), d)
    return out


def _contract(need: Need, a, b) -> dict:
    """Merge a and b with everything that lies on a path between them."""
    succ = defaultdict(set)
    for i, j in need:
        if IN != i != j != OUT:
            succ[i].add(j)
    succ[b].add(a)
    if a not in succ[b] or b not in succ[a]:
        succ[a].add(b)
    comp = next(c for c in sccs(sorted({x for d in need for x in d if x not in (IN, OUT)}),
                                lambda v: sorted(succ[v])) if a in c)
    return {v: min(comp) for v in comp}


LARGE, SAMPLE = 100, 6        # beyond this many regions, look at a sample of the candidates only


def merge_for_cycle(design: Design, groups: list[list[str]], need: Need, ack: float, target: float,
                    env: tuple[float, ...] = (0.0, 0.0), *, tries: int = 16, seed: int = 1,
                    ) -> tuple[list[list[str]], list[tuple[int, float]]]:
    """Merge regions on critical cycles until the direct network reaches the cycle time ``target``.

    A merge can lengthen another cycle, so the descent is repeated with perturbed choices and the
    result with the most regions is kept. Returns the regions in topological order and the trace
    [(regions, cycle), ...] of the chosen descent. Large designs start with coarser steps, which
    merge a quarter of the critical cycle at once, and are repeated less often.
    """
    rng, best = random.Random(seed), None
    tries = max(1, tries * LARGE // len(groups)) if len(groups) > LARGE else tries
    for k in range(tries):
        noise = (lambda: 1.0) if k == 0 else (lambda: 1 + rng.random() * 0.2)
        parts, trace = _descend(design, groups, need, ack, target, env, noise)
        rank = (max(0.0, trace[-1][1] - target - 1e-9), -len(parts), trace[-1][1])
        if best is None or rank < best[0]:
            best = (rank, parts, trace)
        if len(trace) == 1:
            break
    return best[1], best[2]


def _absorb(member: dict, size: dict, where: dict) -> None:
    for v, root in where.items():
        if v != root:
            member[root] += member.pop(v)
            size[root] += size.pop(v)


def _descend(design, groups, need, ack, target, env, noise):
    member = {i: list(g) for i, g in enumerate(groups)}
    size = {i: sum(design.registers[r].width for r in g) for i, g in member.items()}
    bound, critical = cycle_time(dependency_graph(need, ack, env, join=True))
    trace = [(len(member), bound)]
    while bound > target + 1e-9:
        pairs = {(e.dst, e.src) for e in critical if e.tokens == 0 and e.src in member and e.dst in member}
        # A cycle through the environment can only shrink by merging the regions it visits.
        visited = [n for e in critical for n in (e.src, e.dst) if n in member]
        pairs = pairs or {(a, b) for a in visited for b in visited if a < b}
        if not pairs:                             # only merging the input readers removes their join
            readers = {j for i, j in need if i == IN and j != OUT}
            pairs = {(a, b) for a in readers & set(visited) for b in readers if a != b}
        best, candidates = None, sorted(pairs)
        if len(member) > LARGE and len(candidates) > SAMPLE:
            if bound > 1.5 * target:
                for a, b in candidates[::4]:
                    where = _contract(need, a, b) if a in member and b in member else {}
                    need = coarsen(need, where)
                    _absorb(member, size, where)
                bound, critical = cycle_time(dependency_graph(need, ack, env, join=True))
                trace.append((len(member), bound))
                continue
            candidates = candidates[::-(-len(candidates) // SAMPLE)]
        for a, b in candidates:
            where, scale = _contract(need, a, b), noise()
            coarse = coarsen(need, where)
            value, cycle = cycle_time(dependency_graph(coarse, ack, env, join=True), stop=best[0][0] / scale if best else math.inf)
            rank = (value * scale, len(where), sum(size[v] for v in where))
            if best is None or rank < best[0]:
                best = (rank, where, coarse, value, cycle)
        if best is None:
            break                                 # a self loop or the environment sets the pace
        _, where, need, bound, critical = best
        _absorb(member, size, where)
        trace.append((len(member), bound))
    succ = defaultdict(set)
    for i, j in need:
        if i in member and j in member and i != j:
            succ[i].add(j)
    order = [c[0] for c in reversed(sccs(sorted(member), lambda v: sorted(succ[v])))]
    return [member[v] for v in order], trace
