"""examples/pipe3 を Yosys で JSON に落とし、FF と FF 間の依存を確かめる。"""

import shutil
import unittest
from pathlib import Path

from async_eda import load_json, synth_to_json

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "test"


@unittest.skipUnless(shutil.which("yosys"), "yosys が無い")
class Pipe3Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = synth_to_json([ROOT / "examples/pipe3/pipe3.v"], "pipe3",
                           BUILD / "pipe3.json")
        cls.nl = load_json(js)

    def test_flip_flops(self):
        ffs = {f.name: f for f in self.nl.flip_flops()}
        self.assertEqual(set(ffs), {"s1_a", "s1_b", "s2", "s3"})
        self.assertEqual(ffs["s2"].width, 9)
        for f in ffs.values():
            self.assertEqual(f.type, "$adff")
            self.assertEqual(len(f.clock), 1)

    def test_edges(self):
        self.assertEqual(self.nl.ff_edges(), {
            ("in:a", "s1_a"), ("in:b", "s1_b"),
            ("s1_a", "s2"), ("s1_b", "s2"),
            ("s2", "s3"), ("s3", "out:y"),
        })


if __name__ == "__main__":
    unittest.main()
