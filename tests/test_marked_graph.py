"""The marked-graph model against exhaustive exploration of the click firing rule."""

from itertools import product
import random
import unittest

from async_eda.marked_graph import (Edge, cycle_time, longest, sccs, token_free_cycle, unsafe_edges)


def network(n, deps):
    """One request (1 token) and one acknowledge (0 tokens) per region dependency."""
    return [e for i, j in deps for e in (Edge(i, j, 1), Edge(j, i, 0))]


def explore(n, edges):
    """Reachable phase vectors under the click rule; reports deadlock and data errors.

    State: firing counts relative to node 0's component minimum (they stay bounded
    in a live safe network). Only the parity is visible to the firing rule.
    """
    start = (0,) * n
    seen, todo = {start}, [start]
    live = True
    while todo:
        s = todo.pop()
        enabled = [v for v in range(n) if all(
            (s[e.src] + s[e.dst] + 1 + e.tokens) % 2 == 0 for e in edges if e.dst == v)]
        live &= bool(enabled)
        for v in enabled:
            t = list(s)
            t[v] += 1
            low = min(t)
            t = tuple(x - low + low % 2 for x in t)   # keep parity, bound the counts
            if max(t) > 2 * n + 2:
                raise AssertionError("unbounded")
            if t not in seen:
                seen.add(t)
                todo.append(t)
    return live, seen


class MarkedGraphTest(unittest.TestCase):
    def test_liveness_theorem_on_every_small_region_graph(self):
        """Fully populated click networks are live iff the region graph is acyclic."""
        checked = 0
        for n in (2, 3, 4):
            pairs = [(i, j) for i in range(n) for j in range(n) if i != j]
            for mask in range(1, 1 << len(pairs)):
                deps = [p for b, p in enumerate(pairs) if mask >> b & 1]
                adj = {v: [j for i, j in deps if i == v] for v in range(n)}
                acyclic = all(len(c) == 1 for c in sccs(range(n), lambda v: adj[v]))
                edges = network(n, deps)
                self.assertEqual(token_free_cycle(edges) is None, acyclic)
                # A network with a stuck component keeps firing elsewhere, so
                # exhaustive search only decides weakly connected graphs.
                und = {v: {j for i, j in deps if i == v} | {i for i, j in deps if j == v}
                       for v in range(n)}
                if len(sccs(range(n), lambda v: und[v])) != 1:
                    continue
                live, _ = explore(n, edges)
                self.assertEqual(live, acyclic, deps)
                if acyclic:
                    self.assertEqual(unsafe_edges(edges), [])
                checked += 1
        self.assertGreater(checked, 3800)

    def test_reachable_states_respect_the_token_order(self):
        """i(k) <= j(k) <= i(k)+1 for each dependency, including reconvergence."""
        for deps in ([(0, 1), (1, 2), (0, 2)], [(0, 1), (1, 2), (2, 3), (0, 3)],
                     [(0, 1), (0, 2), (1, 3), (2, 3), (0, 3)]):
            n = 1 + max(max(d) for d in deps)
            _, states = explore(n, network(n, deps))
            for s in states:
                for i, j in deps:
                    self.assertIn(s[j] - s[i], (0, 1))

    def test_cycle_time_and_causal_paths_match_simulation(self):
        rng = random.Random(1)
        for _ in range(60):
            n = rng.randint(2, 7)
            deps = [(i, j) for i in range(n) for j in range(i + 1, n) if rng.random() < .5]
            deps += [(i, i + 1) for i in range(n - 1) if (i, i + 1) not in deps]
            edges = [Edge(e.src, e.dst, e.tokens, rng.randint(1, 50)) for e in network(n, deps)]
            order = [c[0] for c in reversed(sccs(
                range(n), lambda v: [e.dst for e in edges if e.src == v and not e.tokens]))]
            times = [{v: 0 for v in range(n)}]
            for k in range(1, 200):
                now = {}
                for v in order:
                    now[v] = max((times[-1][e.src] if e.tokens else now[e.src]) + e.delay
                                 for e in edges if e.dst == v)
                times.append(now)
            ratio, cycle = cycle_time(edges)
            self.assertAlmostEqual((times[199][0] - times[79][0]) / 120, ratio, delta=.6)
            self.assertAlmostEqual(sum(e.delay for e in cycle) / sum(e.tokens for e in cycle), ratio)
            for i, j in deps:
                bound = longest(edges, i)[j][1]
                # k = 0 is excluded: reset events are simultaneous, so nothing orders
                # them. Reset tokens settle during the reset pulse instead.
                self.assertGreaterEqual(min(times[k + 1][j] - times[k][i] for k in range(1, 199)), bound)


if __name__ == "__main__":
    unittest.main()
