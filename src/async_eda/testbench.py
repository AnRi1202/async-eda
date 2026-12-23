"""Token-accurate test benches for normalised synchronous and generated asynchronous modules.

Input vector k belongs to clock cycle k.  The synchronous bench samples all
outputs just before edge k+1; the asynchronous bench samples them with output
token k.  Flow equivalence at the ports means that both logs are identical.
"""

from __future__ import annotations

import random
from pathlib import Path


def data_ports(module: dict) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    ins, outs = [], []
    for name, p in module["ports"].items():
        if name in ("clk", "rst_n") or name.startswith("hs_"):
            continue
        (ins if p["direction"] == "input" else outs).append((name, len(p["bits"])))
    return ins, outs


def random_vectors(ins: list[tuple[str, int]], n: int, seed: int, hold: dict[str, float] | None = None,
                   fixed: dict[str, int] | None = None) -> list[dict[str, int]]:
    """Random stimulus. ``hold[port]`` is the chance of keeping the previous value."""
    rng = random.Random(seed)
    out, last = [], {}
    for _ in range(n):
        for name, width in ins:
            if fixed and name in fixed:
                last[name] = fixed[name]
            elif name not in last or rng.random() >= (hold or {}).get(name, 0):
                last[name] = rng.getrandbits(width)
        out.append(dict(last))
    return out


def write_vectors(path: Path, ins: list[tuple[str, int]], vectors: list[dict[str, int]]) -> None:
    lines = []
    for v in vectors:
        word = 0
        for name, width in ins:
            word = word << width | v[name] & (1 << width) - 1
        lines.append(f"{word:x}")
    path.write_text("\n".join(lines or ["0"]) + "\n")


def _connect(ins, outs) -> tuple[str, str, int, int]:
    wi, wo = sum(w for _, w in ins), sum(w for _, w in outs)
    conns, at = [], wi
    for name, w in ins:
        conns.append(f".\\{name} (din[{at-1}:{at-w}])")
        at -= w
    at = wo
    for name, w in outs:
        conns.append(f".\\{name} (dout[{at-1}:{at-w}])")
        at -= w
    return ", ".join(conns), "", max(wi, 1), max(wo, 1)


def sync_bench(module: dict, top: str, n: int, *, period: float = 10.0, gate: bool = False) -> str:
    ins, outs = data_ports(module)
    conn, _, wi, wo = _connect(ins, outs)
    sdf = """
    reg [8*512-1:0] sdf; initial if ($value$plusargs("sdf=%s", sdf)) $sdf_annotate(sdf, dut);""" if gate else ""
    return f"""`timescale 1ns/1ps
module tb;
    reg clk = 0, rst_n = 1; reg [{wi-1}:0] din = 0, vec [0:{n-1}]; wire [{wo-1}:0] dout;
    reg [8*512-1:0] file; integer log, k; real t0;
    {top} dut (.clk(clk), .rst_n(rst_n), {conn});{sdf}
    initial begin
        if ($value$plusargs("vcd=%s", file)) begin $dumpfile(file); $dumpvars(0, dut); end
        if (!$value$plusargs("vec=%s", file)) $fatal(1, "vec"); $readmemh(file, vec);
        if (!$value$plusargs("log=%s", file)) $fatal(1, "log"); log = $fopen(file, "w");
        #1 rst_n = 0; #100 rst_n = 1; #{period};
        t0 = $realtime;
        for (k = 0; k < {n}; k = k + 1) begin
            din = vec[k]; #({period}/2.0 * 0.98); $fdisplay(log, "%h", dout);
            #({period}/2.0 * 0.02) clk = 1; #({period}/2.0 * 0.04);
            #({period}/2.0 * 0.96) clk = 0;
        end
        $fclose(log); $display("cycle_ns %f", ($realtime - t0) / {n}); $finish;
    end
endmodule
"""


def async_bench(module: dict, top: str, n: int, *, jitter: float = 0.0, seed: int = 1, gate: bool = False,
                has_in: bool = True, setup: float = 0.0, limit: float = 1e6) -> str:
    """``jitter``: maximum random pause (ns) of the sender and the receiver; 0 is an eager environment."""
    ins, outs = data_ports(module)
    conn, _, wi, wo = _connect(ins, outs)
    sdf = """
    reg [8*512-1:0] sdf; initial if ($value$plusargs("sdf=%s", sdf)) $sdf_annotate(sdf, dut);""" if gate else ""
    hs = ".hs_req_i(req), .hs_ack_o(iack), " if has_in else ""
    pause = lambda rng: f"#({jitter} * ($unsigned($random({rng})) % 1000) / 1000.0);" if jitter else ""
    sender = f"""
    integer s, rs = {seed};
    initial begin
        @(posedge rst_n);
        for (s = 0; s < {n}; s = s + 1) begin
            {pause("rs")} din = vec[s]; #({setup}) req = ~req;
            wait (iack === req);
        end
    end""" if has_in else ""
    return f"""`timescale 1ns/1ps
module tb;
    reg rst_n = 1, req = 0, oack = 0; reg [{wi-1}:0] din = 0, vec [0:{n-1}]; wire [{wo-1}:0] dout; wire oreq, iack;
    reg [8*512-1:0] file; integer log, k, rr = {seed + 1000}; real t0, t1; reg [{wo-1}:0] seen;
    {top} dut (.rst_n(rst_n), {hs}.hs_req_o(oreq), .hs_ack_i(oack), {conn});{sdf}
    initial begin
        if ($value$plusargs("vcd=%s", file)) begin $dumpfile(file); $dumpvars(0, dut); end
        if (!$value$plusargs("vec=%s", file)) $fatal(1, "vec"); $readmemh(file, vec);
        if (!$value$plusargs("log=%s", file)) $fatal(1, "log"); log = $fopen(file, "w");
        #1 rst_n = 0; #100 rst_n = 1;
        for (k = 0; k < {n}; k = k + 1) begin
            wait (oreq === ~oack); if (k == {n // 4}) t0 = $realtime;
            #0.001 seen = dout; $fdisplay(log, "%h", seen); {pause("rr")}
            if (dout !== seen || oreq !== ~oack) $fatal(1, "output token %0d changed while pending", k);
            oack = oreq;
        end
        t1 = $realtime;
        $fclose(log); $display("cycle_ns %f", (t1 - t0) / {max(n - n // 4 - 1, 1)}); $finish;
    end{sender}
    initial #{limit} begin $display("TIMEOUT after %0d tokens", k); $finish; end
endmodule
"""
