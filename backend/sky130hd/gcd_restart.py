"""Reset and resume a routed GCD with a pending transaction."""

import os
from pathlib import Path

from flow import MODELS, ROOT
from async_eda.flowcheck import read_trace, run_iverilog


def check_gcd_restart(out):
    """Use the same routed models and SDF as the transaction run."""
    sim = out / "gatesim"
    tb = ROOT / "examples/gcd_transaction/tb_gcd_transaction_reset.v"
    log = run_iverilog([tb, sim / "final.v", MODELS / "primitives.v", sim / "cells_specify.v"],
                       sim, "reset", defines=["GATE", "FUNCTIONAL"], top=tb.stem,
                       flags=["-gspecify", "-ginterconnect"], plusargs=[f"+sdf={(sim / 'final.sdf').resolve()}"],
                       transcript=sim / "reset_simulator.log",
                       tool_dir=Path(os.environ.get("SKY130_IVERILOG_BIN", Path.home() / "tools/oss-cad-suite/bin")))
    if read_trace(log) != {"out": ["7"]}:
        raise RuntimeError(f"failed to restart after reset: {log}")
