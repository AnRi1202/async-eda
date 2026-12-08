"""手書きの参照設計（examples/*/*_async.v）が同期版とフロー等価であることを iverilog で確かめる。

遅延線を短くした版では食い違いが出ること（比較が故障を見逃さないこと）も確かめる。
"""

import shutil
import unittest
from pathlib import Path

from async_eda.flowcheck import (Mismatch, add_specify_from_sdf, compare, read_trace, run_iverilog,
                                 sanitize_for_iverilog)

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "test" / "flowcheck"
CELLS = sorted((ROOT / "cells").glob("*.v"))
N = 64


def _sim(name: str, tag: str, asyn: bool, **params) -> dict[str, list[str]]:
    ex = ROOT / "examples" / name
    srcs = [ex / f"tb_{name}.v"]
    srcs += [ex / f"{name}_async.v", *CELLS] if asyn else [ex / f"{name}.v"]
    params.setdefault("N", N)
    log = run_iverilog(srcs, BUILD / name, tag, defines=["ASYNC"] if asyn else [],
                       params=params, top=f"tb_{name}")
    return read_trace(log)


class CompareTest(unittest.TestCase):
    def test_prefix_and_short(self):
        s = {"r": ["0", "1", "2", "3"]}
        self.assertEqual(compare(s, {"r": ["0", "1"]}), [])
        self.assertEqual(compare(s, {"r": ["0", "9"]}), [Mismatch("r", 1, "1", "9")])
        self.assertEqual(compare(s, {"r": ["0"]}, min_len=2), [Mismatch("r", 1, "1", None)])


class GateSimPrepTest(unittest.TestCase):
    """配線後ネットリストを iverilog の SDF シミュに通すための前処理。"""

    SDF = """(DELAYFILE
 (CELL
  (CELLTYPE "cell_1")
  (INSTANCE u_c1\\.g\\.u_phase)
  (DELAY (ABSOLUTE
    (IOPATH CLK Q (0.3:0.3:0.3) (0.4:0.4:0.4))
    (IOPATH RESET_B Q () (0.1:0.1:0.1))
  ))
 )
)
"""
    MODELS = """`ifdef X
`endif X_V
module cell_1 (
    Q, CLK, RESET_B
);
    output Q;
    input CLK;
    input RESET_B;
    cell base (
        .Q(Q),
        .CLK(CLK),
        .RESET_B(RESET_B)
    );
endmodule
module other_1 (Y, A);
    output Y;
endmodule
"""

    def setUp(self):
        self.dir = BUILD / "prep"
        self.dir.mkdir(parents=True, exist_ok=True)

    def test_sanitize(self):
        (self.dir / "n.v").write_text("cell_1 \\u_c1.g.u_phase  (.Q(\\u_c1.phase ), .CLK(c1));\n")
        (self.dir / "n.sdf").write_text(self.SDF)
        v, sdf = sanitize_for_iverilog(self.dir / "n.v", self.dir / "n.sdf", self.dir / "out")
        self.assertIn("cell_1 u_c1_g_u_phase  (.Q(u_c1_phase ), .CLK(c1));", v.read_text())
        self.assertIn("(INSTANCE u_c1_g_u_phase)", sdf.read_text())

    def test_interconnect_pins(self):
        (self.dir / "n.v").write_text("")
        (self.dir / "n.sdf").write_text(
            r"(INTERCONNECT in[0] u_c1\.inst\[0\]/A (0.001:0.001:0.001))")
        _, sdf = sanitize_for_iverilog(self.dir / "n.v", self.dir / "n.sdf", self.dir / "out")
        self.assertIn("in[0] u_c1_inst_0_/A", sdf.read_text())

    def test_add_specify(self):
        (self.dir / "m.v").write_text(self.MODELS)
        (self.dir / "s.sdf").write_text(self.SDF)
        text = add_specify_from_sdf(self.dir / "m.v", self.dir / "s.sdf", self.dir / "m_out.v").read_text()
        cell = text[text.index("module cell_1"):text.index("module other_1")]
        self.assertIn(".Q(Q__i)", cell)                 # 出力は buf を挟む
        self.assertIn("buf (Q, Q__i);", cell)
        self.assertIn("(CLK *> Q) = 0;", cell)
        self.assertIn("(RESET_B *> Q) = 0;", cell)
        self.assertNotIn("specify", text[text.index("module other_1"):])  # SDF に無いセルは触らない
        self.assertIn("`endif // X_V", text)            # 元ファイルの誤記を直す


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "iverilog が無い")
class FlowEquivalenceTest(unittest.TestCase):
    def check(self, name: str, depth: int, **params):
        sync = _sim(name, "sync", False)
        for tseed in (7, 11, 23):  # 環境のハンドシェイクの間合いを変える
            asyn = _sim(name, f"async_t{tseed}", True, TSEED=tseed, **params)
            with self.subTest(tseed=tseed):
                self.assertEqual(compare(sync, asyn, min_len=N + 1), [])
                # 全トークンが出口まで届いた（リセット値の段数分＋入力 N 個）
                self.assertEqual(len(asyn["out"]), N + depth)

    def test_fifo4(self):
        self.check("fifo4", 4)

    def test_pipe3(self):
        self.check("pipe3", 3)

    def test_pipe3_short_delay_line_is_caught(self):
        # TADD=1.0 ns に対し遅延線 6 段 ×0.1 ns では束データの条件を満たさない
        sync = _sim("pipe3", "sync", False)
        asyn = _sim("pipe3", "async_n12_6", True, N12=6)
        bad = compare(sync, asyn, min_len=N + 1)
        self.assertIn("s2", {m.name for m in bad})


if __name__ == "__main__":
    unittest.main()
