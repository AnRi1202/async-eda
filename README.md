# async-eda

Turn a supported synchronous Verilog design into a bundled-data asynchronous circuit. Yosys preserves the datapath while async-eda groups registers into regions, gives each region a local clock pulse from a click controller, and inserts delay lines on the handshake paths. The optional SkyWater 130 nm backend generates timing constraints and uses OpenROAD/OpenSTA to size those delays after routing.

**[Open the circuit workbench](https://anri1202.github.io/async-eda/)** · [English documentation](docs/README.md) · [Public benchmark results](docs/Public%20benchmark%20verification.md) · [日本語の使い方](docs/はじめての非同期回路変換.md)

[![Arithmetic pipeline in the workbench. The selected second region contains the nine-bit sum register.](docs/images/Arithmetic%20pipeline%20in%20the%20workbench.png)](https://anri1202.github.io/async-eda/#pipe3)

## Try a circuit

Open **Arithmetic pipeline** and select **Region 2**. Its nine-bit register `s2` receives the previous region’s two eight-bit operands. Choose **Generated Verilog** to see which click pulse clocks that register, or **Simulation** to compare the output transactions with the synchronous design. The hosted gallery works in a browser without installing EDA tools.

| Design | What to look for |
| --- | --- |
| [Arithmetic pipeline](https://anri1202.github.io/async-eda/#pipe3) | Two operands share the first click region. Addition and XOR occupy the next two regions. |
| [Shift register](https://anri1202.github.io/async-eda/#fifo4) | Four regions pass a byte from input to output. |
| [Extended pipeline](https://anri1202.github.io/async-eda/#pipe4) | A fourth region increments the result. |
| [Stepped GCD](https://anri1202.github.io/async-eda/#gcd4) | One external request advances the prepare/commit bank by one synchronous step. |
| [Autonomous GCD](https://anri1202.github.io/async-eda/#gcd_transaction) | One operand pair starts an entire GCD calculation. Watch the return delay from Commit to Prepare. |

## Convert your own RTL

Use Python 3.10+ with `yosys`, `iverilog` and `vvp` on your PATH. OSS CAD Suite provides all three executables. The Python code uses the standard library. [OSS CAD Suite downloads and setup](https://github.com/YosysHQ/oss-cad-suite-build#installation)

```sh
git clone https://github.com/AnRi1202/async-eda.git
cd async-eda
python3 workbench/app.py
```

Open the loopback URL printed in the terminal. Choose **Convert your RTL**, pick a self-contained `.v` or `.sv` file, check its top module and choose **Generate Verilog**. In the **Generated Verilog** tab, download `<top>_async.v`. The converter runs on your machine. The example gallery also runs its RTL testbenches at startup.

The command line accepts multiple source files. For example, to regenerate the three-stage pipeline with 12 and 4 delay buffers on its two forward links, run the following from the checkout.

```sh
PYTHONPATH=src python3 -m async_eda pipe3 examples/pipe3/pipe3.v \
  --out build/pipe3.json --async-verilog build/pipe3_async.v --delays 12 4
```

### Any register dependencies

`async_eda.convert` also handles values that skip stages, reconvergence and arbitrary feedback. It chooses the clocking regions, minimises their control network, checks a correctness certificate on the emitted Verilog and compares output tokens with the synchronous design.

```sh
PYTHONPATH=src python3 -m async_eda.convert fpadd benchmarks/rtl/fpadd.v --out build/convert/fpadd --check
```

[Desynchronising arbitrary RTL](docs/Desynchronising%20arbitrary%20RTL.md) explains the method with a worked example; the [paper draft](docs/paper) has the proofs and the routed results in sky130 and gf180.

## Supported designs and verification

The limits below apply to the workbench and to `python3 -m async_eda`. `async_eda.convert` needs one clock and one reset; memories become flip-flops.

The generator expects rising-edge `clk`, a common active-low asynchronous `rst_n`, and supported word-level combinational logic. Linear pipelines require balanced register depths and outputs driven by the final register stage. Feedback conversion uses a prepare/commit bank. Autonomous feedback additionally requires a scalar step-enable output and a successful Yosys proof that disabled steps hold all state.

The gallery compares simulated RTL transactions. The separate sky130hd flow generates SDC, routes the design, extracts parasitics and checks the request delay against the datapath. Published GCD results include the assumptions behind the PVT and energy estimates. General control-flow synthesis and Innovus validation remain development goals.

| For this task | Read or run |
| --- | --- |
| Choose the conversion mode, inspect a trace or fix a rejected design | [Workbench guide](docs/Workbench%20guide.md) |
| Generate SDC, tune delay lines and reproduce a routed example | [Sky130 timing and verification guide](docs/Sky130%20timing%20and%20verification.md) |
| Reproduce public asynchronous references and a routed EPFL datapath | [Public benchmark verification](docs/Public%20benchmark%20verification.md) |
| Compare autonomous GCD with synchronous and clock-gated RTL | [Autonomous GCD after routing](docs/Autonomous%20GCD%20after%20routing.md) |
| Understand the design decisions and development history | [Bundled-data design decisions](docs/Bundled-data%20design%20decisions.md) and [development plan and results](docs/Development%20plan%20and%20results.md) |
| Run the regression suite | `PYTHONPATH=src python3 -m unittest discover -s tests -v` |

The examples include both a synchronous input and a testbench. Behavioral click and delay-line models live in [cells](cells), with separate [sky130hd implementations](cells/sky130hd) for synthesis. Build outputs stay under `build/`.
