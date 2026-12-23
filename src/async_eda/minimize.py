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
    unit: float = 0.09                       # one delay buffer, minimum
    base: float = 0.60                       # phase clk-to-q + comparator + AND, minimum
    ack: float = 0.60
    level: float = 0.10                      # one level of the AND tree
    default_data: float = 2.0
    data: dict[tuple, float] = field(default_factory=dict)      # (i, j) -> required separation
    arcs: dict[tuple, float] = field(default_factory=dict)      # (src, dst, tokens) -> min without buffers
    env: tuple[float, float] = (0.0, 0.0)    # typical response at the input and at the output, for the cycle time
    env_min: tuple[float, float] = (0.0, 0.0)          # what the circuit guarantees by itself: phase register to port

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
        return self.net.edges(lambda t: self.timing.arc(t), self.timing.env_min)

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


def feasible(net: Network, timing: Timing, margin: float) -> bool:
    """B1, B2 and one-bounded places."""
    check = _Checker(net, timing, margin)
    edges = check.edges()
    return check.structure_ok() and check.timing_ok(edges) and check.order_ok(edges)


def size_direct(net: Network, timing: Timing, margin: float) -> Network:
    """Conventional sizing: every dependency is covered by its own request line."""
    net = copy.deepcopy(net)
    want = {(i, SINK if j == OUT else j): timing.required((i, j)) * (1 + margin) for i, j in net.deps}
    for t in net.terms:
        if (t.src, t.dst) in want and (t.tokens == 1 or t.src == IN):
            t.buffers = 0
            missing = want[t.src, t.dst] - timing.arc(t) - (timing.env_min[1] if t.dst == SINK else 0.0)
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
            # A join of one region is that region's own phase. Paths through the join get shorter.
            if len(mine) == 1 and mine[0].src != OUT and not any(t.src == JOIN for t in net.terms):
                alone = copy.deepcopy(net)
                alone.nodes.remove(JOIN)
                alone.terms = [t for t in alone.terms if t.dst != JOIN]
                alone.ack_from = mine[0].src
                fixed = [_trim(r, timing, margin) for r in _repairs(alone, timing, margin)] if borrow else (
                    [alone] if feasible(alone, timing, margin) else [])
                net = min([net, *fixed], key=objective)
    if borrow:
        _trim(net, timing, margin)
    return net


COMPARATOR = 15.0 / 1.7                 # cell area of XOR + AND over the area of one delay unit (sky130hd)


def objective(net: Network, weight: float = COMPARATOR) -> float:
    """Control area in delay units: tapped lines plus comparators with their AND gates."""
    c = cost(net)
    return c["buffers"] + weight * c["comparators"]


def refine(net: Network, full: Network, timing: Timing, margin: float, *, effort: int = 4,
           budget: int = 3_000_000) -> Network:
    """Local search across the ridges that removal alone cannot cross.

    A move drops one comparator, or adds one back from ``full``, lengthens other lines until every
    dependency is covered again, and trims. It is kept when the network gets smaller and the
    predicted cycle time does not exceed that of the directly sized network. ``budget`` bounds the
    work on large networks (moves x comparators x sources).
    """
    if net.enable is not None:
        return net
    limit = predicted_cycle(size_direct(full, timing, margin), timing) + 1e-6
    best, value = net, objective(net)
    left = budget // (len(net.terms) * len({t.src for t in net.terms}))
    for _ in range(effort):
        improved = False
        present = {(t.src, t.dst, t.tokens) for t in best.terms}
        moves = [("drop", (t.src, t.dst, t.tokens)) for t in best.terms if (t.src, t.dst) != (OUT, SINK)]
        moves += [("add", (t.src, t.dst, t.tokens)) for t in full.terms
                  if (t.src, t.dst, t.tokens) not in present and t.dst in best.nodes and t.src in (*best.nodes, IN, OUT)]
        for kind, key in moves[:max(0, left)]:
            left -= 1
            trial = copy.deepcopy(best)
            if kind == "drop":
                rest = [t for t in trial.terms if (t.src, t.dst, t.tokens) != key]
                if len(rest) == len(trial.terms):
                    continue                             # an earlier move already took it
                trial.terms = rest
            else:
                if any((t.src, t.dst, t.tokens) == key for t in trial.terms):
                    continue
                trial.terms.append(Term(*key, int(key[0] == key[1])))
            for fixed in _repairs(trial, timing, margin):
                fixed = _trim(fixed, timing, margin)
                now = objective(fixed)
                if now < value - 1e-9 and predicted_cycle(fixed, timing) <= limit:
                    best, value, improved = fixed, now, True
        if not improved:
            break
    return best


def _repairs(net: Network, timing: Timing, margin: float):
    """Ways to cover the dependencies left open by a move: lengthen one line at a time, two policies."""
    check = _Checker(net, timing, margin)
    if not check.structure_ok() or not check.order_ok(check.edges()):
        return
    for shared in (True, False):
        trial = copy.deepcopy(net)
        check = _Checker(trial, timing, margin)
        for _ in range(3 * len(trial.deps)):
            edges = check.edges()
            tables = {s: longest(edges, s) for s in check.by_source}
            missing = [(check.slack(d, tables[d[0]]), str(d), d) for d in trial.deps]
            worst = min(missing)
            if worst[0] >= -1e-9:
                yield trial
                break
            if worst[0] < -1e8:
                break
            short = max(1, -int(-(-worst[0] - 1e-9) // timing.unit))
            line = defaultdict(int)
            for t in trial.terms:
                line[t.src] = max(line[t.src], t.buffers)
            options = []
            for t in _critical_terms(trial, timing, worst[2]):
                growth = max(0, t.buffers + short - line[t.src])
                options.append((growth if shared else 0, t.buffers == 0, -line[t.src], str((t.src, t.dst)), t))
            if not options:
                break
            min(options, key=lambda o: o[:4])[-1].buffers += short


def _critical_terms(net: Network, timing: Timing, dep: tuple) -> list[Term]:
    """Comparators on a longest causal path of one dependency."""
    edges = [(t.src, t.dst, t.tokens, timing.arc(t), t) for t in net.terms]
    if net.ack_source is not None:
        edges.append((net.ack_source, IN, 1, timing.env_min[0], None))
    if SINK in net.nodes:
        edges.append((SINK, OUT, 0, timing.env_min[1], None))
    i, j = dep
    table = longest([Edge(*e[:4]) for e in edges], i)
    row = table.get(j, [None, None])
    k = 0 if i == IN else 1 if i == j else max((x for x in (0, 1) if row[x] is not None), key=lambda x: row[x], default=None)
    if k is None or row[k] is None:
        return []
    found, v = [], j
    while (v, k) != (i, 0):
        for a, b, tok, d, t in edges:
            if b == v and tok <= k and table[a][k - tok] is not None and abs(table[a][k - tok] + d - table[v][k]) < 1e-9:
                if t is not None:
                    found.append(t)
                v, k = a, k - tok
                break
        else:
            return found
    return found


def _trim(net: Network, timing: Timing, margin: float) -> Network:
    check = _Checker(net, timing, margin)
    for t in sorted(net.terms, key=lambda t: -t.buffers):
        low, high = (1 if t.src == t.dst else 0), t.buffers
        while low < high:                          # feasibility is monotone in the buffer count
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
    return cycle_time(net.edges(lambda t: timing.arc(t, fanin[t.dst]) * slowdown, timing.env))[0]
