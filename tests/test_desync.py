"""Normalisation, control networks, minimisation and the independent certificate."""

import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from async_eda.certify import certify, check_network
from async_eda.desync import SINK, Network, Term, build_network, emit
from async_eda.flowcheck import run_iverilog
from async_eda.marked_graph import Edge, cycle_time
from async_eda.minimize import Timing, cost, minimize, separation, size_direct
from async_eda.regions import IN, OUT, Design, Register, analyze, normalize, partition
from async_eda.testbench import (agrees, async_bench, data_ports, random_vectors, source_bench, state_logs,
                                 sync_bench, write_vectors)

ROOT = Path(__file__).resolve().parents[1]
CELLS = [ROOT / "cells" / c for c in ("click_node.v", "delay_line.v")]
HAVE = shutil.which("yosys") and shutil.which("iverilog")


def random_design(rng: random.Random, n: int, cyclic: bool = False) -> Design:
    regs = {}
    for k in range(n):
        name = f"r{k}"
        pool = [f"r{x}" for x in range(n if cyclic else k)]
        src = {x for x in pool if rng.random() < 0.35}
        if not src or rng.random() < 0.3:
            src.add(IN)
        regs[name] = Register(name, name, 8, src)
    read = {s for r in regs.values() for s in r.sources}
    return Design({}, regs, {r for r in regs if r not in read} or {f"r{n-1}"})


def random_timing(rng: random.Random, net: Network) -> Timing:
    return Timing(data={d: rng.uniform(0.3, 5) for d in net.deps})


def explore(edges: list[Edge], deps: set[tuple], limit: int = 40000) -> bool:
    """Ground truth: run the parity rule in every order; False if a capture sees a wrong token.

    Counts, not parities, decide whether the value captured for token k+1 is the k-th one.
    """
    nodes = list({v: None for e in edges for v in (e.src, e.dst)})
    at = {v: i for i, v in enumerate(nodes)}
    fan = {v: [(at[e.src], e.tokens) for e in edges if e.dst == v] for v in nodes}
    seen, todo = set(), [(0,) * len(nodes)]
    seen.add(todo[0])
    while todo:
        s = todo.pop()
        moves = [v for v in nodes if all((s[u] + s[at[v]] + 1 + t) % 2 == 0 for u, t in fan[v])]
        if not moves:
            return False
        for v in moves:
            for i, j in deps:
                if j == v and i != j and s[at[i]] != s[at[v]] + (i == IN):
                    return False                       # captures a missing or an overwritten value
            t = list(s)
            t[at[v]] += 1
            low = min(t)
            t = tuple(x - low + low % 2 for x in t)
            if max(t) - min(t) > len(nodes) + 2 or len(seen) > limit:
                return False                           # some node runs away
            if t not in seen:
                seen.add(t)
                todo.append(t)
    return True


class CertificateTest(unittest.TestCase):
    """The certificate against exhaustive exploration of small networks and their mutants."""

    @staticmethod
    def problem(net: Network):
        deps = {(i, SINK if j == OUT else j) for i, j in net.deps if i != j}
        return net.edges(), deps

    def test_accepts_every_generated_network(self):
        rng = random.Random(1)
        for _ in range(60):
            design = random_design(rng, rng.randint(1, 5))
            net = build_network(design, partition(design, rng.choice(("scc", "level", "single"))), "x")
            small = minimize(net, random_timing(rng, net), 0.2)
            for candidate in (net, small):
                edges, deps = self.problem(candidate)
                self.assertEqual(check_network(edges, deps, SINK), [])
                self.assertTrue(explore(edges, deps))

    def test_never_accepts_a_broken_mutant(self):
        rng, caught, harmless, wrong = random.Random(2), 0, 0, 0
        for _ in range(60):
            design = random_design(rng, rng.randint(2, 4))
            net = build_network(design, partition(design, "scc"), "x")
            net = minimize(net, random_timing(rng, net), 0.2) if rng.random() < 0.5 else net
            edges, deps = self.problem(net)
            for k in range(len(edges)):
                e = edges[k]
                fed = sum(x.dst == e.dst for x in edges)
                flipped = Edge(e.src, e.dst, 1 - e.tokens)
                other = Edge(rng.choice(net.nodes), e.dst, e.tokens)
                for mutant in ([], [flipped], [other]):
                    if not mutant and fed == 1:
                        continue
                    changed = edges[:k] + mutant + edges[k + 1:]
                    accepted = not check_network(changed, deps, SINK)
                    correct = explore(changed, deps)
                    self.assertFalse(accepted and not correct, f"accepted a broken network: {changed}")
                    caught += not correct
                    harmless += correct
                    wrong += correct and not accepted
        self.assertGreater(caught, 300)
        print(f"\nmutants: {caught} broken, all rejected; {harmless} harmless, {wrong} of them rejected as well")


class MinimizeTest(unittest.TestCase):
    def test_constraints_survive_minimisation(self):
        rng = random.Random(3)
        for _ in range(40):
            design = random_design(rng, rng.randint(2, 9))
            net = build_network(design, partition(design, "scc"), "x")
            timing = random_timing(rng, net)
            direct = size_direct(net, timing, 0.2)
            small = minimize(net, timing, 0.2)
            a, b = cost(direct), cost(small)
            self.assertLessEqual(b["comparators"], a["comparators"])
            self.assertLessEqual(b["buffers"], a["buffers"])
            edges = small.edges(lambda t: timing.arc(t))
            for d in small.deps:
                self.assertGreaterEqual(separation(edges, d) + 1e-9, 1.2 * timing.required(d))
            slow = lambda n: cycle_time(n.edges(lambda t: timing.arc(t)))[0]
            self.assertLessEqual(slow(small), slow(direct) + 1e-6)

    def test_reports_an_impossible_network(self):
        net = Network("x", [["a"], ["b"]], [Term(0, 1, 1, 1), Term(1, 0, 0)], [(0, 1), (1, 0)], nodes=[0, 1])
        with self.assertRaises(ValueError):
            minimize(net, Timing(), 0.2)


@unittest.skipUnless(HAVE, "needs yosys and iverilog")
class EndToEndTest(unittest.TestCase):
    MERGED = """
    module m (input clk, rst, clr, en, input [3:0] a, output reg [3:0] q, output reg p, output reg [3:0] s);
        reg r1, r2;                          // reset synchroniser: two clocks deep
        always @(posedge clk) begin
            if (rst || clr) q <= 4'd9; else if (en) q <= q + a;
            if (rst) p <= 1; else if (clr) p <= 0; else p <= p ^ a[0];
            r1 <= rst; r2 <= r1;
            if (rst) s <= 5; else s <= s ^ {4{r2}} ^ a;
        end
    endmodule"""

    def setUp(self):
        (ROOT / "build").mkdir(exist_ok=True)
        self.dir = tempfile.TemporaryDirectory(dir=ROOT / "build")
        self.addCleanup(self.dir.cleanup)
        self.out = Path(self.dir.name)

    def convert(self, source: str, top: str, policy: str, seed: int, *, n: int = 120, **options):
        rtl = self.out / f"{top}.v"
        rtl.write_text(source)
        module = json.loads(normalize([rtl], top, self.out, **options).read_text())["modules"][top + "_sync"]
        design = analyze(module)
        rng = random.Random(seed)
        net = build_network(design, partition(design, policy), top)
        net = minimize(net, random_timing(rng, net), 0.2)
        emit(module, net, self.out / f"{top}_async.v")
        ins, _ = data_ports(module)
        write_vectors(self.out / "vec", ins, random_vectors(ins, n, seed))
        plus = [f"+vec={self.out / 'vec'}"]
        (self.out / "s.v").write_text(sync_bench(module, top + "_sync", n, probe=(design, net.groups)))
        ref = run_iverilog([self.out / "s.v", self.out / f"{top}_sync.v"], self.out, "sync", top="tb", plusargs=plus,
                           transcript=self.out / "sync.txt")
        sync_states = state_logs(self.out / "sync.txt", design, net.groups)
        cert = certify(self.out / f"{top}_async.v", top + "_async")
        self.assertTrue(cert.ok, cert.problems)
        for jitter in (0.0, 7.0):
            (self.out / "a.v").write_text(async_bench(module, top + "_async", n, jitter=jitter, seed=seed + 1,
                                                      has_in=net.ack_source is not None, probe=(design, net.groups)))
            log = run_iverilog([self.out / "a.v", self.out / f"{top}_async.v", *CELLS], self.out, "async", top="tb",
                               plusargs=plus, transcript=self.out / "async.txt")
            self.assertEqual(log.read_text(), ref.read_text())
            async_states = state_logs(self.out / "async.txt", design, net.groups)
            for a, b in zip(async_states, sync_states, strict=True):
                self.assertGreaterEqual(len(a), n - 1)
                k = min(len(a), len(b))
                self.assertEqual(a[:k], b[:k])         # flow equivalence, register by register
        return module, design, net

    def test_reset_values_hidden_in_logic(self):
        module, design, _ = self.convert(self.MERGED, "m", "scc", 5, reset="rst")
        value = {design.registers[n].name: c["parameters"]["ARST_VALUE"][-design.registers[n].width:]
                 for n, c in module["cells"].items() if n in design.registers}
        self.assertEqual((value["q"], value["p"], value["s"]), ("1001", "1", "0101"))
        ins, outs = data_ports(module)
        (self.out / "o.v").write_text(source_bench(module, "m", 120, clock="clk", reset="rst", active=1))
        log = run_iverilog([self.out / "o.v", self.out / "m.v"], self.out, "source", top="tb",
                           plusargs=[f"+vec={self.out / 'vec'}"]).read_text()
        same, _ = agrees(log, (self.out / "sync.log").read_text(), sum(w for _, w in outs))
        self.assertTrue(same)

    def test_random_rtl_keeps_every_register_sequence(self):
        rng = random.Random(11)
        for case in range(12):
            n = rng.randint(2, 8)
            body, decl = [], []
            for k in range(n):
                src = [f"r{x}" for x in range(n if rng.random() < 0.3 else k) if rng.random() < 0.45]
                src += ["a"] if not src or rng.random() < 0.3 else []
                expr = f" {rng.choice('+^')} ".join(src) + f" + 8'd{rng.randrange(256)}"
                gate = f"if ({rng.choice(['a[0]', 'r0[1]'])}) " if rng.random() < 0.3 else ""
                decl.append(f"reg [7:0] r{k};")
                body.append(f"always @(posedge clk or negedge rst_n) if (!rst_n) r{k} <= {rng.randrange(256)}; "
                            f"else {gate}r{k} <= {expr};")
            outs = " ^ ".join(f"r{k}" for k in range(n) if k == n - 1 or rng.random() < 0.5)
            if rng.random() < 0.3:
                outs += " ^ a"                         # combinational input to output path
            text = (f"module f{case} (input clk, rst_n, input [7:0] a, output [7:0] y);\n" + "\n".join(decl + body)
                    + f"\nassign y = {outs};\nendmodule\n")
            with self.subTest(case=case):
                self.convert(text, f"f{case}", rng.choice(("scc", "level", "single")), case)


if __name__ == "__main__":
    unittest.main()
