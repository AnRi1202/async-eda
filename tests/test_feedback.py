"""Reachable handshake orderings and RTL regression for a two-click feedback bank."""

from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
import shutil
import unittest

from async_eda.flowcheck import read_trace, run_iverilog
from async_eda.netlist import synth_to_json
from async_eda.pipeline import generate_pipeline

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "build/test/gcd4"


@dataclass(frozen=True)
class State:
    req: int = 0
    prepare: int = 0
    commit: int = 1
    forward: int = 0
    returned: int = 1
    ack: int = 0
    command: int = 0
    shadow: int = 0
    value: int = 0
    reference: int = 0
    queue: tuple = (0, 0)


def internal_steps(s):
    # Each control transition / delay-line delivery is independently scheduled.
    if s.forward != s.prepare:
        yield replace(s, forward=s.prepare)
    if s.returned != s.commit:
        yield replace(s, returned=s.commit)
    if s.req != s.prepare and s.returned == s.prepare:
        yield replace(s, prepare=s.req, shadow=s.value ^ s.command)
    if s.forward != s.commit and s.ack == s.commit:
        yield replace(s, commit=s.forward, value=s.shadow)
    if s.ack != s.commit:
        if not s.queue or s.value != s.queue[0]:
            raise AssertionError(f"emitted the wrong state: {s}")
        yield replace(s, ack=s.commit, queue=s.queue[1:])


class FeedbackProtocolTest(unittest.TestCase):
    def test_all_reachable_orders(self):
        # Either hold or invert a bit on every command. The reference calculates the
        # whole input stream independently, including during receiver backpressure.
        seen = set()
        pending = deque([State()])
        while pending:
            s = pending.popleft()
            if s in seen:
                continue
            seen.add(s)
            self.assertLessEqual(len(s.queue), 3)
            pending.extend(internal_steps(s))
            if s.req == s.prepare:
                for command in (0, 1):
                    value = s.reference ^ command
                    pending.append(replace(s, req=1-s.req, command=command, reference=value,
                                           queue=s.queue + (value,)))

        # With no further sends, every enabled ordering must terminate with all
        # outstanding outputs consumed. A repeated state on a path is a livelock.
        drained = set()
        def drain(s, visiting):
            if s in drained:
                return
            self.assertNotIn(s, visiting)
            steps = list(internal_steps(s))
            if not steps:
                self.assertEqual(s.queue, ())
                self.assertEqual(s.req, s.prepare)
                self.assertEqual(s.commit, s.ack)
            for t in steps:
                drain(t, visiting | {s})
            drained.add(s)
        for s in seen:
            drain(s, set())
        self.assertEqual(drained, seen)


@unittest.skipUnless(all(shutil.which(t) for t in ("yosys", "iverilog", "vvp")), "EDA tools required")
class FeedbackRTLTest(unittest.TestCase):
    def test_all_gcd_operands(self):
        work = WORK
        ex = ROOT / "examples/gcd4"
        src = ex / "gcd4.v"
        js = synth_to_json([src], "gcd4", work / "gcd4.json", unmap_enable=True, check=True)
        generated = work / "gcd4_async.v"
        generate_pipeline(js, "gcd4", generated, [1, 10], feedback=True)
        tb = ex / "tb_gcd4.v"
        sync = read_trace(run_iverilog([tb, src], work, "sync", top="tb_gcd4"))
        self.assertEqual(len(sync["out"]), 1650)
        for seed in (7, 11, 23):
            log = run_iverilog([tb, generated, *sorted((ROOT / "cells").glob("*.v"))],
                               work, f"async_{seed}", top="tb_gcd4", defines=["ASYNC"],
                               params={"TSEED": seed})
            self.assertEqual(sync, read_trace(log))


    def test_autonomous_gcd(self):
        ex = ROOT / "examples/gcd_transaction"
        work = ROOT / "build/test/gcd_transaction"
        js = synth_to_json([ex / "gcd_transaction.v"], "gcd_transaction", work / "state.json",
                           unmap_enable=True, check=True)
        rtl = work / "gcd_transaction_async.v"
        generate_pipeline(js, "gcd_transaction", rtl, [1, 10], enable_port="step_enable")
        sources = [rtl, *sorted((ROOT / "cells").glob("*.v"))]
        for seed in (7, 11, 23):
            tb = ex / "tb_gcd_transaction.v"
            params = {"TSEED": seed}
            sync = run_iverilog([tb, ex / "gcd_transaction.v"], work, "sync",
                                top=tb.stem, params=params)
            log = run_iverilog([tb, *sources], work, f"async_{seed}",
                               top=tb.stem, defines=["ASYNC"], params=params)
            self.assertEqual(len(read_trace(log)["out"]), 256)
            self.assertEqual(read_trace(sync), read_trace(log))
        reset = ex / "tb_gcd_transaction_reset.v"
        log = run_iverilog([reset, *sources], work, "reset", top=reset.stem)
        self.assertEqual(read_trace(log), {"out": ["7"]})

    def test_autonomous_rejects_a_changing_idle_state(self):
        work = ROOT / "build/test/gcd_transaction"
        work.mkdir(parents=True, exist_ok=True)
        src = work / "bad_enable.v"
        src.write_text("""module bad_enable(input clk,rst_n,start, output enabled, output reg q);
assign enabled=start;
always @(posedge clk or negedge rst_n) if (!rst_n) q<=0; else q<=~q;
endmodule""")
        js = synth_to_json([src], "bad_enable", work / "bad_enable.json", check=True)
        with self.assertRaisesRegex(ValueError, "prove state holds"):
            generate_pipeline(js, "bad_enable", work / "bad_enable_async.v", enable_port="enabled")
