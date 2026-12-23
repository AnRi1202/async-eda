"""Benchmark designs. RTL from ORFS is copied out of the pinned container image."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORFS_RTL = ROOT / "build/bench/orfs"
LOCAL = ROOT / "benchmarks/rtl"
IMAGE = "openroad/orfs:26Q4-192-g0b5664359"


@dataclass
class Bench:
    top: str
    files: list[Path]
    period: dict[str, float]                 # data-path budget T per platform (ns)
    options: dict = field(default_factory=dict)        # normalize()
    stimulus: dict = field(default_factory=dict)       # random_vectors()
    util: int = 40
    vectors: int = 300
    large: bool = False                       # partitions are studied after synthesis; layout only on request


def fetch() -> None:
    if (ORFS_RTL / "aes").exists() and (ORFS_RTL / "dynamic_node").exists():
        return
    ORFS_RTL.mkdir(parents=True, exist_ok=True)
    names = "aes gcd uart spi riscv32i jpeg tpu picorv32 dynamic_node"
    subprocess.run(["docker", "run", "--rm", "-v", f"{ORFS_RTL}:/o", IMAGE, "bash", "-c",
                    f"cd /OpenROAD-flow-scripts/flow/designs/src && cp -r {names} /o/ && chmod -R a+rwX /o"], check=True)


def _rtl(d: str, *names: str) -> list[Path]:
    return [ORFS_RTL / d / n for n in names]


def _rv32(rng, k: int) -> int:
    """Initialise x1..x31, then random legal-looking RV32I instructions."""
    if k < 31:
        return rng.getrandbits(12) << 20 | (k + 1) << 7 | 0x13
    op = rng.choice((0x33, 0x33, 0x13, 0x13, 0x03, 0x23, 0x63, 0x6F, 0x37))
    word = rng.getrandbits(25) << 7 | op
    if op in (0x33, 0x13):                       # funct7 selects only add/sub and logical/arithmetic shift
        word &= ~(0xBE << 24)
        if op == 0x33 and word >> 12 & 7 not in (0, 5):
            word &= ~(1 << 30)
    return word


def benches() -> dict[str, Bench]:
    ex = ROOT / "examples"
    return {
        "pipe4": Bench("pipe4", [ex / "pipe4/pipe4.v"], dict(sky130hd=2.0, gf180=3.0), util=30),
        "gcd": Bench("gcd", _rtl("gcd", "gcd.v"), dict(sky130hd=2.8, gf180=5.5), dict(reset="reset"), util=30),
        "spi": Bench("spi", _rtl("spi", "spi.v"), dict(sky130hd=1.5, gf180=2.5), dict(reset="rst"),
                     dict(hold=dict(ss=.98, sck=.5), make=dict(ss=lambda rng, k: 1 if k < 4 else None)), util=30),
        "uart": Bench("uart", _rtl("uart", "uart.v", "uart_rx.v", "uart_tx.v"), dict(sky130hd=2.5, gf180=4.0),
                      dict(reset="rst"), dict(fixed=dict(prescale=1), hold=dict(rxd=.8)), util=35),
        "fir8": Bench("fir8", [LOCAL / "fir8.v"], dict(sky130hd=5.0, gf180=9.5)),
        "cordic": Bench("cordic", [LOCAL / "cordic.v"], dict(sky130hd=3.4, gf180=6.5)),
        "fpadd": Bench("fpadd", [LOCAL / "fpadd.v"], dict(sky130hd=3.5, gf180=5.5)),
        "jpeg_qnr": Bench("jpeg_qnr", _rtl("jpeg", "jpeg_qnr.v", "div_su.v", "div_uu.v"),
                          dict(sky130hd=2.9, gf180=5.5),
                          dict(reset="rst", reset_low=True, includes=[ORFS_RTL / "jpeg/include"]), dict(fixed=dict(ena=1))),
        "tpu4": Bench("tpu", _rtl("tpu", "tpu.sv", "tpu_array.sv", "tpu_pe.sv"), dict(sky130hd=5.0, gf180=8.0),
                      dict(reset="rst", params=dict(N=4, ACCW=24)), dict(hold=dict(w_valid=.9, a_valid=.9))),
        "riscv32i": Bench("riscv", [ORFS_RTL / "riscv32i" / n for n in (
            "adder.v alu.v aludec.v controller.v datapath.v flopenr.v flopens.v flopr.v magcompare2b.v "
            "magcompare2c.v magcompare32.v maindec.v mux2.v mux3.v mux4.v mux5.v mux8.v regfile.v riscv.v "
            "shifter.v signext.v").split()], dict(sky130hd=7.0, gf180=11.0), dict(reset="reset"),
                         dict(make=dict(instr=_rv32))),
        "aes": Bench("aes_cipher_top", _rtl("aes", "aes_cipher_top.v", "aes_key_expand_128.v", "aes_rcon.v",
                                            "aes_sbox.v"), dict(sky130hd=4.0, gf180=6.5),
                     dict(reset="rst", reset_low=True, includes=[ORFS_RTL / "aes"]), dict(hold=dict(ld=.0)), vectors=120),
        "picorv32": Bench("picorv32", _rtl("picorv32", "picorv32.sv"), dict(sky130hd=6.0, gf180=10.0),
                          dict(reset="resetn", reset_low=True), large=True),
        "dyn_node": Bench("dynamic_node_top_wrap", _rtl("dynamic_node", "dynamic_node.pickle.v"),
                          dict(sky130hd=6.0, gf180=10.0), dict(reset="reset_in", reset_low=False), large=True),
        "jpeg": Bench("jpeg_encoder", _rtl("jpeg", *(f"{n}.v" for n in (
            "jpeg_encoder fdct dct dctu dctub dct_mac zigzag jpeg_qnr div_su div_uu jpeg_rle jpeg_rle1 jpeg_rzs").split())),
                      dict(sky130hd=5.0, gf180=9.0), dict(reset="rst", reset_low=True, includes=[ORFS_RTL / "jpeg/include"]),
                      dict(fixed=dict(ena=1)), large=True),
    }
