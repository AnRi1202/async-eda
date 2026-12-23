import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from async_eda.convert import main

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("yosys") and shutil.which("iverilog"), "needs yosys and iverilog")
class ConvertTest(unittest.TestCase):
    def run_cli(self, *args):
        (ROOT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
            text = io.StringIO()
            with contextlib.redirect_stdout(text):
                code = main([*args, "--out", tmp, "--check", "--vectors", "60"])
            return code, text.getvalue()

    def test_pipeline_with_every_policy(self):
        for policy in ("timed", "scc", "level", "single"):
            code, text = self.run_cli("pipe4", str(ROOT / "examples/pipe4/pipe4.v"), "--policy", policy)
            self.assertEqual(code, 0, text)
            self.assertIn("4/4 environment timings", text)

    def test_skipping_dependencies(self):
        code, text = self.run_cli("fpadd", str(ROOT / "benchmarks/rtl/fpadd.v"), "--slack", "0.4", "--delay", "3")
        self.assertEqual(code, 0, text)
        self.assertIn("live, one-bounded, ordered", text)

    def test_include_directory(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
            (Path(tmp) / "inc").mkdir()
            (Path(tmp) / "inc/width.vh").write_text("localparam W = 8;\n")
            (Path(tmp) / "t.v").write_text(
                "module t(input clk, input rst_n, input [7:0] a_i, output reg [7:0] y_o);\n`include \"width.vh\"\n"
                "always @(posedge clk or negedge rst_n) if (!rst_n) y_o <= 0; else y_o <= a_i + W;\nendmodule\n")
            code, text = self.run_cli("t", f"{tmp}/t.v", "--include", f"{tmp}/inc")
            self.assertEqual(code, 0, text)


if __name__ == "__main__":
    unittest.main()
