"""Generate two-phase click pipelines and two-stage state-transition banks."""

import copy
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .netlist import FlipFlop, Netlist

# Only combinational word-level operators may occur between pipeline registers.
_COMBINATIONAL = set("""
$not $pos $neg $and $or $xor $xnor $reduce_and $reduce_or $reduce_xor
$reduce_xnor $reduce_bool $shl $shr $sshl $sshr $shift $shiftx $lt $le
$eq $ne $eqx $nex $ge $gt $add $sub $mul $div $mod $divfloor $modfloor
$pow $logic_not $logic_and $logic_or $mux $pmux $bmux $bwmux $demux
""".split())


def _registers(nl: Netlist) -> list[FlipFlop]:
    ffs = nl.flip_flops()
    if not ffs:
        raise ValueError("no pipeline registers")
    for port in ("clk", "rst_n"):
        p = nl.ports.get(port, {})
        if p.get("direction") != "input" or len(p["bits"]) != 1:
            raise ValueError(f"expected scalar input {port}")
    if any(p["direction"] == "inout" for p in nl.ports.values()):
        raise ValueError("inout ports are unsupported")
    for cell in nl.cells.values():
        # Flatten records removed instance names in $scopeinfo metadata cells.
        if cell["type"] not in ("$adff", "$scopeinfo") and cell["type"] not in _COMBINATIONAL:
            raise ValueError(f"unsupported pipeline cell {cell['type']}")
    for ff in ffs:
        cell = nl.cells[ff.cell]
        params = cell["parameters"]
        if (ff.type != "$adff" or ff.clock != nl.ports["clk"]["bits"]
                or cell["connections"]["ARST"] != nl.ports["rst_n"]["bits"]
                or int(params["CLK_POLARITY"], 2) != 1 or int(params["ARST_POLARITY"], 2) != 0):
            raise ValueError(f"{ff.name}: expected posedge clk and negedge rst_n")
    return ffs


def pipeline_regions(nl: Netlist) -> list[list[FlipFlop]]:
    """Group FFs at the same transaction depth, rejecting non-adjacent paths."""
    ffs = _registers(nl)
    pending = {ff.name: nl.sources_of(ff.d) for ff in ffs}
    depths = {f"in:{p}": 0 for p, v in nl.ports.items()
              if v["direction"] == "input" and p not in ("clk", "rst_n")}
    while pending:
        ready = [name for name, sources in pending.items() if sources <= depths.keys()]
        if not ready:
            raise ValueError("feedback or clock/reset used as data")
        for name in ready:
            levels = {depths[s] for s in pending.pop(name)}
            if len(levels) != 1:
                raise ValueError(f"{name}: missing or unbalanced data dependencies")
            depths[name] = levels.pop() + 1
    regions = [[] for _ in range(max(depths.values()))]
    for ff in ffs:
        regions[depths[ff.name] - 1].append(ff)
    final_bits = {bit for ff in regions[-1] for bit in ff.q}
    outputs = [p for p in nl.ports.values() if p["direction"] == "output"]
    if not outputs or any(not set(p["bits"]) <= final_bits for p in outputs):
        raise ValueError("outputs must be driven by the final register stage")
    return regions


def _prove_idle_holds(nl, registers, enable, directory):
    """Prove a skipped synchronous edge cannot change state, for arbitrary Q and inputs."""
    before = [bit for ff in registers for bit in ff.q]
    after = [bit for ff in registers for bit in ff.d]
    cells = {name: cell for name, cell in nl.cells.items() if cell["type"] in _COMBINATIONAL}
    # Expose all former FF outputs as independent SAT inputs and compare D against Q.
    ports = {f"pi_{i}": p for i, p in enumerate(nl.ports.values()) if p["direction"] == "input"}
    ports["state"] = {"direction": "input", "bits": before}
    ports["enabled"] = {"direction": "output", "bits": enable}
    fresh = 1 + max(bit for net in nl.netnames.values() for bit in net["bits"] if isinstance(bit, int))
    ports["changed"] = {"direction": "output", "bits": [fresh]}
    width = format(len(before), "032b")
    # Use an instance name outside the user's namespace in this temporary proof.
    proof_cells = {f"comb_{i}": c for i, c in enumerate(cells.values())}
    proof_cells["compare_state"] = dict(
        type="$ne", hide_name=0, attributes={},
        parameters=dict(A_SIGNED="0", B_SIGNED="0", A_WIDTH=width, B_WIDTH=width, Y_WIDTH="1"),
        port_directions=dict(A="input", B="input", Y="output"),
        connections=dict(A=before, B=after, Y=[fresh]))
    proof = dict(ports=ports, cells=proof_cells, attributes={}, netnames={})
    with TemporaryDirectory(dir=directory) as tmp:
        (Path(tmp) / "hold.json").write_text(json.dumps({"modules": {"hold": proof}}))
        result = subprocess.run(["yosys", "-Q", "-p", "read_json hold.json; hierarchy -top hold; "
                                 "sat -verify -enable_undef -set-def-inputs -set enabled 0 -prove changed 0"],
                                cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode:
            raise ValueError("could not prove state holds when step enable is low: "
                             + result.stdout.strip().splitlines()[-1])


def generate_pipeline(source_json, top, output, delays=None, *, feedback=False, enable_port=None):
    """Preserve the Yosys datapath and substitute one click clock per region."""
    module = json.loads(Path(source_json).read_text())["modules"][top]
    nl = Netlist(top, module)
    if enable_port is not None:
        feedback = True
        port = nl.ports.get(enable_port, {})
        if port.get("direction") != "output" or len(port["bits"]) != 1:
            raise ValueError("the autonomous step enable must be a scalar output")
        enable = port["bits"]
        if isinstance(enable[0], str):
            raise ValueError("the autonomous step enable must be a signal")
        if nl.sources_of(enable) & {"in:clk", "in:rst_n"}:
            raise ValueError("clock/reset used as step enable")
        del nl.ports[enable_port]
    if feedback:
        # One transition prepares every next-state bit in a shadow register.
        # The second click commits the bank before the next transition may start.
        ffs = _registers(nl)
        q = {bit for ff in ffs for bit in ff.q}
        if any(not set(p["bits"]) <= q for p in nl.ports.values() if p["direction"] == "output"):
            raise ValueError("feedback outputs must be registered state bits")
        if enable_port is not None:
            directory = Path(output).parent
            directory.mkdir(parents=True, exist_ok=True)
            _prove_idle_holds(nl, ffs, enable, directory)
            # Capture occurs only when enable is high. Specialize its datapath
            # fanout, keeping its original driver for the prepare controller.
            # Never substitute control terminals of storage elements.
            for cell in nl.cells.values():
                for pin, bits in cell["connections"].items():
                    if cell["port_directions"][pin] == "input" and pin not in ("CLK", "ARST"):
                        cell["connections"][pin] = ["1" if bit == enable[0] else bit for bit in bits]
        if any(nl.sources_of(ff.d) & {"in:clk", "in:rst_n"} for ff in ffs):
            raise ValueError("clock/reset used as data")
        regions = [[], ffs]
    else:
        regions = pipeline_regions(nl)
    depth = len(regions)
    edges = depth if feedback else depth - 1
    if delays is None:
        delays = [1] * edges
    if len(delays) != edges or any(n < 0 for n in delays):
        raise ValueError(f"expected {edges} nonnegative delay lengths")

    used = set(nl.ports) | set(nl.netnames) | set(nl.cells)

    def reserve(name):
        if name in used:
            raise ValueError(f"generated name already exists: {name}")
        used.add(name)

    next_bit = 1 + max(b for n in nl.netnames.values() for b in n["bits"] if isinstance(b, int))

    def wire(name, direction=None, width=1):
        nonlocal next_bit
        reserve(name)
        bits = list(range(next_bit, next_bit + width))
        next_bit += width
        nl.netnames[name] = dict(hide_name=0, bits=bits, attributes={})
        if direction:
            nl.ports[name] = dict(direction=direction, bits=bits)
        return bits

    def instance(name, kind, parameters, connections, outputs):
        reserve(name)
        nl.cells[name] = dict(hide_name=0, type=kind, parameters=parameters, attributes={},
                              connections=connections, port_directions={
                                  p: "output" if p in outputs else "input" for p in connections})

    del nl.ports["clk"], nl.netnames["clk"]
    if enable_port is None:
        request = wire("in_req", "input")
        input_ack = wire("in_ack", "output")
        output_req = wire("out_req", "output")
        output_ack = wire("out_ack", "input")
        phases = [wire(f"phase_{i}") for i in range(depth - 1)] + [output_req]
    else:
        phases = [wire(f"phase_{i}") for i in range(depth)]
    if feedback:
        for index, ff in enumerate(ffs):
            name = f"u_prepare_{index}"
            reserve(name)
            original = nl.cells[ff.cell]
            shadow = copy.deepcopy(original)
            nl.cells[name] = shadow
            data = wire(f"prepared_{index}", width=ff.width)
            shadow["connections"]["Q"] = data
            original["connections"]["D"] = data
            ff.d = data
            regions[0].append(FlipFlop(f"prepared_{index}", name, ff.type, ff.width,
                                       d=list(shadow["connections"]["D"]), q=data))
        # The returning acknowledge qualifies the committed-state -> next-state path.
        returned = wire("commit_ack_delayed")
        instance("u_delay_return", "delay_line", {"N": format(delays[-1], "032b")},
                 dict(a=phases[-1], y=returned), {"y"})
    for i, group in enumerate(regions):
        click = wire(f"click_{i}")
        for ff in group:
            ff.clock = click
            nl.cells[ff.cell]["connections"]["CLK"] = click
        last = i == depth - 1
        if enable_port is not None:
            instance(f"u_click_{i}", "loop_click", {"MATCH": str(int(i == 0))},
                     dict(rst_n=nl.ports["rst_n"]["bits"], peer=returned if i == 0 else request,
                          enable=enable if i == 0 else nl.ports["rst_n"]["bits"], phase=phases[i], click=click),
                     {"phase", "click"})
        else:
            ack = output_ack if last else phases[i + 1]
            if feedback and not last:
                ack = returned
            instance(f"u_click_{i}", "click_ctrl", {"INIT": str((depth - i) % 2)},
                     dict(rst_n=nl.ports["rst_n"]["bits"], in_req=request,
                          in_ack=input_ack if i == 0 else [], out_req=phases[i],
                          out_ack=ack, click=click),
                     {"in_ack", "out_req", "click"})
        if not last:
            request = wire(f"request_{i+1}")
            instance(f"u_delay_{i}", "delay_line", {"N": format(delays[i], "032b")},
                     dict(a=phases[i], y=request), {"y"})

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        (work / "async.json").write_text(json.dumps({"modules": {top + "_async": module}}))
        optimize = "opt_expr; opt_clean; " if enable_port else ""
        script = f"read_json async.json; {optimize}write_verilog -noattr async.v"
        subprocess.run(["yosys", "-Q", "-q", "-p", script], cwd=work, check=True)
        (work / "async.v").replace(output)
    return regions
