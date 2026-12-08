"""Compare the complete generated wiring and output transactions to the references."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from async_eda.flowcheck import read_trace, run_iverilog
from async_eda.netlist import load_json, main, synth_to_json
from async_eda.pipeline import pipeline_regions

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/test/pipeline"
CELLS = sorted((ROOT / "cells").glob("*.v"))


def structure(source, name, directory):
    """Number cells at first visit from a named output, following ordered input pins."""
    script = (f"read_verilog -lib {' '.join(map(str, CELLS))}; read_verilog {source}; "
              "proc; opt; write_json structure.json")
    subprocess.run(["yosys", "-q", "-p", script], cwd=directory, check=True, capture_output=True)
    mod = json.loads((directory / "structure.json").read_text())["modules"][name]
    ports, cells = mod["ports"], mod["cells"]
    drivers = {bit: ("port", p, i) for p, port in ports.items() if port["direction"] == "input"
               for i, bit in enumerate(port["bits"])}
    for c, cell in cells.items():
        for p, bits in cell["connections"].items():
            if cell["port_directions"][p] == "output":
                drivers.update({bit: (c, p, i) for i, bit in enumerate(bits)})
    indices = {}
    nodes = []

    def visit(bit):
        if isinstance(bit, str):
            return bit
        c, pin, index = drivers[bit]
        if c == "port":
            return c, pin, index
        if c not in indices:
            indices[c] = len(nodes)
            nodes.append(None)
            cell = cells[c]
            inputs = {p: [visit(b) for b in bits] for p, bits in sorted(cell["connections"].items())
                      if cell["port_directions"][p] == "input"}
            params = {p: int(v, 2) for p, v in cell["parameters"].items()
                      if p not in ("TG", "TCQ", "TD")}
            nodes[indices[c]] = (cell["type"], params, inputs)
        return indices[c], pin, index

    outputs = {p: [visit(b) for b in port["bits"]] for p, port in sorted(ports.items())
               if port["direction"] == "output"}
    assert len(nodes) == len(cells), "unexpected disconnected cells"
    return outputs, nodes


@unittest.skipUnless(all(shutil.which(x) for x in ("yosys", "iverilog", "vvp")), "EDA tools required")
class PipelineTest(unittest.TestCase):
    def test_references(self):
        for name, delays in (("fifo4", [1, 1, 1]), ("pipe3", [12, 4])):
            with self.subTest(name=name):
                work = BUILD / name
                work.mkdir(parents=True, exist_ok=True)
                ex = ROOT / "examples" / name
                rtl = ex / f"{name}.v"
                tb = ex / f"tb_{name}.v"
                top = f"{name}_async"
                generated = work / f"{top}.v"
                main([name, str(rtl), "--out", str(work / "sync.json"), "--async-verilog",
                      str(generated), "--delays", *map(str, delays)])
                self.assertEqual(structure(generated, top, work), structure(ex / f"{top}.v", top, work))
                sync = read_trace(run_iverilog([rtl, tb], work, "sync"))["out"]
                count = 64 + len(delays) + 1
                for seed in (7, 11, 23):
                    trace = run_iverilog([generated, tb, *CELLS], work, f"async_{seed}",
                                         defines=["ASYNC", "GATE"], params={"TSEED": seed},
                                         top=f"tb_{name}")
                    self.assertEqual(len(read_trace(trace)["out"]), count)
                    self.assertEqual(read_trace(trace)["out"], sync[:count])

    def test_invalid_dependencies(self):
        BUILD.mkdir(parents=True, exist_ok=True)
        for expr, message in (("a ^ x", "unbalanced"), ("y ^ x", "feedback")):
            rtl = BUILD / "bad.v"
            rtl.write_text(f"""module bad(input clk,rst_n,a, output reg y);
reg x;
always @(posedge clk or negedge rst_n)
  if (!rst_n) begin x<=0; y<=0; end else begin x<=a; y<={expr}; end
endmodule""")
            nl = load_json(synth_to_json([rtl], "bad", BUILD / "bad.json"))
            with self.assertRaisesRegex(ValueError, message):
                pipeline_regions(nl)
