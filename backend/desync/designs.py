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


def fetch() -> None:
    if (ORFS_RTL / "aes").exists():
        return
    ORFS_RTL.mkdir(parents=True, exist_ok=True)
    names = "aes gcd uart spi riscv32i jpeg tpu picorv32"
    subprocess.run(["docker", "run", "--rm", "-v", f"{ORFS_RTL}:/o", IMAGE, "bash", "-c",
                    f"cd /OpenROAD-flow-scripts/flow/designs/src && cp -r {names} /o/ && chmod -R a+rwX /o"], check=True)


def _rtl(d: str, *names: str) -> list[Path]:
    return [ORFS_RTL / d / n for n in names]


def benches() -> dict[str, Bench]:
    ex = ROOT / "examples"
    return {
        "pipe4": Bench("pipe4", [ex / "pipe4/pipe4.v"], dict(sky130hd=2.0, gf180=3.0), util=30),
        "gcd": Bench("gcd", _rtl("gcd", "gcd.v"), dict(sky130hd=1.8, gf180=3.0), dict(reset="reset"), util=30),
        "spi": Bench("spi", _rtl("spi", "spi.v"), dict(sky130hd=1.5, gf180=2.5), dict(reset="rst"),
                     dict(hold=dict(ss=.98, sck=.5)), util=30),
        "uart": Bench("uart", _rtl("uart", "uart.v", "uart_rx.v", "uart_tx.v"), dict(sky130hd=2.5, gf180=4.0),
                      dict(reset="rst"), dict(fixed=dict(prescale=1), hold=dict(rxd=.8)), util=35),
        "fir8": Bench("fir8", [LOCAL / "fir8.v"], dict(sky130hd=4.0, gf180=6.5)),
        "cordic": Bench("cordic", [LOCAL / "cordic.v"], dict(sky130hd=3.0, gf180=5.0)),
        "fpadd": Bench("fpadd", [LOCAL / "fpadd.v"], dict(sky130hd=3.5, gf180=5.5)),
        "jpeg_qnr": Bench("jpeg_qnr", _rtl("jpeg", "jpeg_qnr.v", "div_su.v", "div_uu.v"),
                          dict(sky130hd=2.5, gf180=4.0),
                          dict(reset="rst", includes=[ORFS_RTL / "jpeg/include"]), dict(fixed=dict(ena=1))),
        "tpu4": Bench("tpu", _rtl("tpu", "tpu.sv", "tpu_array.sv", "tpu_pe.sv"), dict(sky130hd=5.0, gf180=8.0),
                      dict(reset="rst", params=dict(N=4, ACCW=24)), dict(hold=dict(w_valid=.9, a_valid=.9))),
        "riscv32i": Bench("riscv", [ORFS_RTL / "riscv32i" / n for n in (
            "adder.v alu.v aludec.v controller.v datapath.v flopenr.v flopens.v flopr.v magcompare2b.v "
            "magcompare2c.v magcompare32.v maindec.v mux2.v mux3.v mux4.v mux5.v mux8.v regfile.v riscv.v "
            "shifter.v signext.v").split()], dict(sky130hd=7.0, gf180=11.0), dict(reset="reset")),
        "aes": Bench("aes_cipher_top", _rtl("aes", "aes_cipher_top.v", "aes_key_expand_128.v", "aes_rcon.v",
                                            "aes_sbox.v"), dict(sky130hd=4.0, gf180=6.5),
                     dict(reset="rst", includes=[ORFS_RTL / "aes"]), dict(hold=dict(ld=.0)), vectors=120),
    }
