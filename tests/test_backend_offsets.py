import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/desync"))
from flow import PLATFORMS, merge_sdf, shift_to_tree, tree_offsets     # noqa: E402
from async_eda.regions import IN, OUT                                  # noqa: E402


def cell(name, rise):
    return (f' (CELL\n  (CELLTYPE "and2")\n  (INSTANCE {name})\n  (DELAY\n   (ABSOLUTE\n'
            f"    (IOPATH A X ({rise}:{rise}:{rise}) (0.900:0.900:0.900))\n"
            f"    (IOPATH B X ({rise}:{rise}:{rise}) (0.900:0.900:0.900))\n   )\n  )\n )\n")


SDF = "".join(f"    (INTERCONNECT u_ctl_1\\.x/X u_ctl_1\\.{g}/{p} ({w}:{w}:{w}) (0.500:0.500:0.500))\n"
              for g, w in (("u_fire", "0.010"), ("u_tree", "0.030")) for p in "AB")
SDF += cell("u_ctl_1\\.u_root", "0.150") + cell("u_ctl_1\\.u_troot", "0.200") + cell("u_ctl_1\\.u_fire", "0.110") + cell("u_ctl_1\\.u_tree", "0.120")


class OffsetTest(unittest.TestCase):
    def test_difference_of_the_rising_edges(self):
        out = tree_offsets(PLATFORMS["sky130hd"], SimpleNamespace(nodes=[1, "sink"]), SDF)
        self.assertAlmostEqual(out[1][0], 0.07)            # 0.05 of the gate and 0.02 of the wire
        self.assertAlmostEqual(out[1][1], 0.07)
        self.assertEqual(out["sink"], (0.0, 0.0))

    def test_late_launch_needs_time_and_late_capture_needs_hold(self):
        m = dict(required={(1, 2): 1.0, (2, 1): 1.0, (1, 1): 1.0, (IN, 1): 1.0, (1, OUT): 1.0},
                 hold={k: 0.0 for k in ((1, 2), (2, 1), (1, 1), (IN, 1), (1, OUT))})
        shift_to_tree(m, {1: (0.05, 0.07), 2: (0.0, 0.0)})
        for key, need, hold in (((1, 2), 1.07, -0.05), ((2, 1), 0.95, 0.07), ((1, 1), 1.0, 0.0),
                                ((IN, 1), 0.95, 0.07), ((1, OUT), 1.07, -0.05)):
            self.assertAlmostEqual(m["required"][key], need, msg=key)
            self.assertAlmostEqual(m["hold"][key], hold, msg=key)

    def test_twins_become_the_gates_again(self):
        work = ROOT / "build/test_offsets"
        work.mkdir(parents=True, exist_ok=True)
        (work / "cut.sdf").write_text(SDF)
        merge_sdf(work / "cut.sdf", work / "final.sdf")
        text = (work / "final.sdf").read_text()
        self.assertNotIn("root", text)
        self.assertNotIn("0.110", text)                    # the unloaded copies are gone
        self.assertEqual((text.count("(0.150:"), text.count("(0.200:")), (2, 2))


if __name__ == "__main__":
    unittest.main()
