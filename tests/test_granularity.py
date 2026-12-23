import random
import unittest

from async_eda.desync import build_network
from async_eda.granularity import budgets, coarsen, cycle_bound, dependency_graph, merge_for_cycle
from async_eda.minimize import Timing, feasible, minimize, objective, predicted_cycle, refine, size_direct
from async_eda.regions import IN, OUT, partition, quotient
from async_eda.marked_graph import cycle_time, sccs

from test_desync import random_design

MARGIN, ACK, ENV = 0.2, 0.5, (0.4, 0.3, 0.2)


def case(rng):
    design = random_design(rng, rng.randint(3, 9))
    groups = partition(design, "scc")
    net = build_network(design, groups, "x")
    timing = Timing(unit=0.01, data={d: rng.uniform(0.6, 5) for d in net.deps},
                    arcs={(t.src, t.dst, t.tokens): ENV[2] if t.src in (IN, OUT) else ACK for t in net.terms}, env=ENV, env_min=ENV)
    return design, groups, net, timing, {d: v * (1 + MARGIN) for d, v in timing.data.items()}


class GranularityTest(unittest.TestCase):
    def test_bound_holds_and_the_direct_network_meets_it(self):
        rng = random.Random(5)
        for k in range(120):
            _, _, net, timing, need = case(rng)
            bound = cycle_bound(need, ACK, ENV)[0]
            direct = size_direct(net, timing, MARGIN)
            small = minimize(net, timing, MARGIN)
            best = refine(small, net, timing, MARGIN, budget=20_000) if k % 4 == 0 else small
            for name, n in (("direct", direct), ("minimised", small), ("refined", best)):
                self.assertTrue(feasible(n, timing, MARGIN), (k, name))
                self.assertGreaterEqual(predicted_cycle(n, timing), bound - 1e-6, (k, name))
            self.assertLessEqual(predicted_cycle(direct, timing), bound + ACK + timing.unit, k)
            exact = cycle_time(dependency_graph(need, ACK, ENV, join=True))[0]
            self.assertLessEqual(abs(predicted_cycle(direct, timing) - exact), timing.unit, k)
            self.assertLessEqual(objective(best), objective(small), k)

    def test_merging_reaches_the_target_with_an_acyclic_partition(self):
        rng = random.Random(6)
        for k in range(120):
            design, groups, _, _, need = case(rng)
            alone = cycle_bound(coarsen(need, {i: 0 for i in range(len(groups))}), ACK, ENV)[0]
            finest = cycle_time(dependency_graph(need, ACK, ENV, join=True))[0]
            target = alone + rng.random() * max(0.0, finest - alone)
            merged, trace = merge_for_cycle(design, groups, need, ACK, target, ENV)
            self.assertEqual(sorted(r for g in merged for r in g), sorted(design.registers))
            self.assertEqual(len(merged), trace[-1][0])
            where = {r: i for i, g in enumerate(merged) for r in g}
            coarse = coarsen(need, {i: where[g[0]] for i, g in enumerate(groups)})
            self.assertAlmostEqual(cycle_time(dependency_graph(coarse, ACK, ENV, join=True))[0], trace[-1][1], 6)
            self.assertTrue(trace[-1][1] <= target + 1e-6 or len(merged) < len(groups) or finest <= alone + 1e-9, k)
            edges = {(i, j) for i, j in quotient(design, merged) if i != j}
            comps = sccs(range(len(merged)), lambda v: [j for i, j in edges if i == v])
            self.assertEqual(len(comps), len(merged))

    def test_budgets_fill_the_cycle_and_no_more(self):
        rng = random.Random(5)
        for _ in range(40):
            _, _, _, _, need = case(rng)
            target = cycle_time(dependency_graph(need, ACK, ENV, join=True))[0] * rng.choice((1.0, 1.3))
            limit = budgets(need, ACK, ENV, target)
            for dep, top in limit.items():
                self.assertGreaterEqual(top, need[dep] - 1e-9)
                at = lambda extra: cycle_time(dependency_graph({**need, dep: top + extra}, ACK, ENV, join=True))[0]
                self.assertLessEqual(at(0.0), target + 1e-6)
                self.assertGreater(at(0.01), target)


if __name__ == "__main__":
    unittest.main()
