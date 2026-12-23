"""Minimise a click control network under bundling constraints.

A direct request with its own matched delay line is sufficient for a data
dependency i -> j, but not necessary.  In a marked graph every causal path is a
guaranteed separation.  With minimum delays on the arcs, j(k+1) happens no
earlier than i(k) plus the longest one-token path from i to j.  The network is
therefore correct when, for every dependency,

  B1  some path i -> j with at most one token is at least as long as the
      required separation (data arrival + setup - capture latency) * (1 + margin)
  B2  a token-free path j -> i exists, so i holds its value until j captured it

together with liveness and one-bounded comparator places.  ``minimize`` removes
comparators and delay cells greedily while these conditions hold.  Removing a
comparator only drops constraints, so the cycle time never grows.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from dataclasses import dataclass, field

from .desync import JOIN, SINK, Network, Term
from .marked_graph import Edge, cycle_time, longest, min_tokens, unsafe_edges
from .regions import IN, OUT


@dataclass
class Timing:
    """Arc and data delays in ns. Measured values override the parametric estimate."""
    unit: float = 0.35                       # one delay buffer, minimum
    base: float = 0.60                       # phase clk-to-q + comparator + AND, minimum
    ack: float = 0.60
    level: float = 0.10                      # one level of the AND tree
    default_data: float = 2.0
    data: dict[tuple, float] = field(default_factory=dict)      # (i, j) -> required separation
    arcs: dict[tuple, float] = field(default_factory=dict)      # (src, dst, tokens) -> min without buffers

    def required(self, dep: tuple) -> float:
        return self.data.get(dep, self.default_data)

    def arc(self, term: Term, fanin: int = 2) -> float:
        key = (term.src, term.dst, term.tokens)
        fixed = self.arcs.get(key)
        if fixed is None:
            fixed = self.base if term.src not in (IN, OUT) else self.base / 2
            fixed += self.level * max(0, (fanin - 1).bit_length() - 1)
        return fixed + self.unit * term.buffers


def separation(edges: list[Edge], dep: tuple, table: dict | None = None) -> float | None:
    """Guaranteed launch-to-capture time for one dependency, or None if unordered."""
    i, j = dep
    paths = (table or longest(edges, i)).get(j, [None, None])
    if i == IN:                                  # input vector k+1 is launched by request k+1
        return paths[0]
    if i == j:
        return paths[1]
    found = [p for p in paths if p is not None]
    return max(found) if found else None


class _Checker:
    def __init__(self, net: Network, timing: Timing, margin: float):
        self.net, self.timing, self.margin = net, timing, margin
        self.by_source: dict[object, list[tuple]] = defaultdict(list)
        for d in net.deps:
            self.by_source[d[0]].append(d)

    def edges(self) -> list[Edge]:
        # Fan-in shrinks as comparators go. Delays use the smallest AND tree, so
        # that no later removal invalidates an earlier decision.
        return self.net.edges(lambda t: self.timing.arc(t))

    def slack(self, dep, table) -> float:
        got = separation([], dep, table)
        return -1e9 if got is None else got - self.timing.required(dep) * (1 + self.margin)

    def timing_ok(self, edges, sources=None) -> bool:
        for s in sources or self.by_source:
            table = longest(edges, s)
            if any(self.slack(d, table) < -1e-9 for d in self.by_source[s]):
                return False
        return True

    def order_ok(self, edges) -> bool:
        cache: dict = {}
        def reach(v):
            if v not in cache:
                cache[v] = min_tokens(edges, v, 1)
            return cache[v]
        for i, j in self.net.deps:
            if i == j:
                continue
            back = reach(j).get(i, 9)
            if back > (1 if i == IN else 0):
                return False
        return not unsafe_edges(edges)

    def structure_ok(self) -> bool:
        fed = {t.dst for t in self.net.terms}
        return all(n in fed for n in self.net.nodes)


def size_direct(net: Network, timing: Timing, margin: float) -> Network:
    """Conventional sizing: every dependency is covered by its own request line."""
    net = copy.deepcopy(net)
    want = {(i, SINK if j == OUT else j): timing.required((i, j)) * (1 + margin) for i, j in net.deps}
    for t in net.terms:
        if (t.src, t.dst) in want and (t.tokens == 1 or t.src == IN):
            t.buffers = 0
            missing = want[t.src, t.dst] - timing.arc(t)
            floor = 1 if t.src == t.dst else 0       # an undelayed self comparator is always false
            t.buffers = max(floor, -int(-(missing - 1e-9) // timing.unit))
    return net


def minimize(net: Network, timing: Timing, margin: float, *, prune: bool = True, borrow: bool = True) -> Network:
    """``prune`` removes redundant comparators, ``borrow`` shortens delay lines."""
    net = size_direct(net, timing, margin)
    if net.enable is not None:
        return net
    check = _Checker(net, timing, margin)

    def acceptable(sources=None) -> bool:
        edges = check.edges()
        return check.timing_ok(edges, sources) and check.order_ok(edges)

    if not acceptable():
        raise ValueError("the unreduced network violates its own constraints")
    if prune:
        # Long delay lines first, then acknowledges. Requests to the sink stay last.
        for t in sorted(net.terms, key=lambda t: (-t.buffers, t.tokens, str(t.dst) == SINK, str(t.src), str(t.dst))):
            if t.src == OUT and t.dst == SINK:
                continue                           # keeps hs_req_o a legal two-phase signal
            if not borrow and t.buffers and t.src != t.dst:
                continue
            at = next(k for k, u in enumerate(net.terms) if u is t)
            del net.terms[at]
            if not (check.structure_ok() and acceptable()):
                net.terms.insert(at, t)
        if JOIN in net.nodes:
            mine = [t for t in net.terms if t.dst == JOIN]
            # A join of one region is that region's own phase.
            if len(mine) == 1 and mine[0].src not in (OUT,) and not any(t.src == JOIN for t in net.terms):
                net.nodes.remove(JOIN)
                net.terms.remove(mine[0])
                net.ack_from = mine[0].src
    if borrow:
        for t in sorted(net.terms, key=lambda t: -t.buffers):
            low, high = (1 if t.src == t.dst else 0), t.buffers
            while low < high:                      # feasibility is monotone in the buffer count
                mid = (low + high) // 2
                t.buffers = mid
                if check.timing_ok(check.edges()):
                    high = mid
                else:
                    low = mid + 1
            t.buffers = high
    return net


def cost(net: Network) -> dict[str, int]:
    """Structure sizes. Buffers count each tapped line once."""
    line = defaultdict(int)
    for t in net.terms:
        line[t.src] = max(line[t.src], t.buffers)
    return dict(nodes=len(net.nodes), comparators=len(net.terms), buffers=sum(line.values()),
                untapped=sum(t.buffers for t in net.terms))


def predicted_cycle(net: Network, timing: Timing, slowdown: float = 1.0) -> float:
    fanin = defaultdict(int)
    for t in net.terms:
        fanin[t.dst] += 1
    return cycle_time(net.edges(lambda t: timing.arc(t, fanin[t.dst]) * slowdown))[0]
