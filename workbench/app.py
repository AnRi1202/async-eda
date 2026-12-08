"""Serve the local RTL workbench or export its read-only example gallery."""

import argparse
import json
import re
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from async_eda.flowcheck import read_trace, run_iverilog
from async_eda.netlist import load_json, synth_to_json
from async_eda.pipeline import generate_pipeline

BUILD = ROOT / "build/workbench"
ASSETS = Path(__file__).parent / "assets"
FILES = {"index.html": "text/html; charset=utf-8", "style.css": "text/css",
         "app.js": "text/javascript", "favicon.ico": "image/x-icon"}
EXAMPLES = (
    ("pipe3", "Arithmetic pipeline", "Capture two bytes, add them, then XOR adjacent slices of the sum.", "pipeline", [12, 4]),
    ("fifo4", "Shift register", "Follow one byte through four successive registers.", "pipeline", [1, 1, 1]),
    ("pipe4", "Extended pipeline", "Trace the capture, add, XOR and increment stages of an arithmetic datapath.", "pipeline", [7, 1, 3]),
    ("gcd4", "Stepped GCD", "Load two operands, then issue a request for each step of the Euclidean algorithm.", "feedback", [1, 10]),
    ("gcd_transaction", "Autonomous GCD", "Submit two operands once. The circuit repeats the subtraction internally and returns their GCD.", "autonomous", [1, 12]),
)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
MAX_BODY = 512 * 1024


def convert(source, top, mode, delays, enable, work):
    feedback = mode != "pipeline"
    netlist = synth_to_json([source], top, work / "sync.json", check=True, unmap_enable=feedback)
    original = load_json(netlist, top)
    input_registers = {ff.name: ff for ff in original.flip_flops()}
    rtl = work / f"{top}_async.v"
    regions = generate_pipeline(netlist, top, rtl, delays, feedback=feedback, enable_port=enable)
    stages = []
    for index, group in enumerate(regions):
        registers = []
        for n, ff in enumerate(group):
            if feedback and index == 1:
                inputs = [regions[0][n].name]
            else:
                state = regions[1][n].name if feedback else ff.name
                inputs = sorted(original.sources_of(input_registers[state].d))
            registers.append(dict(name=ff.name, bits=ff.width, inputs=inputs))
        stages.append(registers)
    links = len(stages) if feedback else len(stages) - 1
    return dict(top=top, mode=mode, stages=stages, delays=delays if delays is not None else [1] * links,
                source=source.read_text(), verilog=rtl.read_text())


def example_gallery(work):
    gallery = []
    for top, title, description, mode, delays in EXAMPLES:
        directory = work / top
        example = ROOT / "examples" / top
        source = example / f"{top}.v"
        report = convert(source, top, mode, delays, "step_enable" if mode == "autonomous" else None, directory)
        tb = example / f"tb_{top}.v"
        params = {"TSEED": 7}
        sync = run_iverilog([tb, source], directory, "sync", top=tb.stem, params=params)
        asyn = run_iverilog([tb, directory / f"{top}_async.v", *sorted((ROOT / "cells").glob("*.v"))],
                            directory, "async", defines=["ASYNC", "GATE"], top=tb.stem, params=params)
        expected = read_trace(sync)["out"]
        actual = read_trace(asyn)["out"]
        count = {"feedback": 1650, "autonomous": 256}.get(mode, 64 + len(report["stages"]))
        if len(actual) != count or actual != expected[:count] or any(set(v.lower()) & {"x", "z"} for v in actual):
            raise ValueError(f"{top}: the generated RTL failed its output trace comparison")
        report.update(title=title, description=description, trace=dict(count=count, sync=expected[:12], generated=actual[:12]))
        gallery.append(report)
    return gallery


def convert_submission(payload, work):
    if not isinstance(payload, dict):
        raise ValueError("Expected a design object.")
    top = payload.get("top")
    mode = payload.get("mode")
    delays = payload.get("delays")
    enable = payload.get("enable") if mode == "autonomous" else None
    source = payload.get("source")
    if not isinstance(top, str) or not IDENTIFIER.fullmatch(top):
        raise ValueError("Enter a simple Verilog module name such as pipe3.")
    if mode not in ("pipeline", "feedback", "autonomous"):
        raise ValueError("Select a conversion mode.")
    if mode == "autonomous" and (not isinstance(enable, str) or not IDENTIFIER.fullmatch(enable)):
        raise ValueError("Enter the scalar step-enable output port.")
    if delays is not None and (not isinstance(delays, list) or
                               not all(type(n) is int and 0 <= n < 2**31 for n in delays)):
        raise ValueError("Delay lengths must be nonnegative integers.")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Select a Verilog file first.")
    rtl = work / "input.v"
    rtl.write_text(source)
    result = convert(rtl, top, mode, delays, enable, work)
    result.update(title=top, description="Converted from your local RTL file.")
    return result


class WorkbenchHandler(BaseHTTPRequestHandler):
    def reply(self, status, content_type, data):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def host_matches(self):
        if self.headers.get("Host") == self.server.authority:
            return True
        self.send_error(403, "Use the displayed loopback URL.")
        return False

    def do_GET(self):
        if not self.host_matches():
            return
        name = self.path.partition("?")[0].removeprefix("/") or "index.html"
        if name == "gallery.json":
            self.reply(200, "application/json", self.server.gallery)
        elif name in FILES:
            self.reply(200, FILES[name], (ASSETS / name).read_bytes())
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.host_matches():
            return
        if self.path != "/api/convert":
            self.send_error(404)
            return
        if self.headers.get("Origin") != f"http://{self.server.authority}":
            self.send_error(403, "Open the local workbench to convert RTL.")
            return
        if self.headers.get_content_type() != "application/json":
            self.send_error(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                self.send_error(413)
                return
            payload = json.loads(self.rfile.read(length))
            with TemporaryDirectory(dir=BUILD) as tmp:
                report = convert_submission(payload, Path(tmp))
            status, result = 200, report
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            detail = (exc.output or exc.stderr or "Yosys could not convert this RTL.") if isinstance(exc, subprocess.CalledProcessError) else str(exc)
            status, result = 422, {"error": detail.strip()[-2500:]}
        self.reply(status, "application/json", json.dumps(result).encode())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=0, help="local HTTP port (default: select a free port)")
    ap.add_argument("--export", action="store_true", help="write the static workbench to build/workbench/site")
    args = ap.parse_args()
    missing = [t for t in ("yosys", "iverilog", "vvp") if not shutil.which(t)]
    if missing:
        ap.exit(1, f"Missing tools: {', '.join(missing)}. Add OSS CAD Suite bin to your PATH.\n")
    BUILD.mkdir(parents=True, exist_ok=True)
    print("Generating and simulating the five examples…", flush=True)
    with TemporaryDirectory(dir=BUILD) as tmp:
        gallery = example_gallery(Path(tmp))
    data = json.dumps(dict(local=not args.export, examples=gallery), ensure_ascii=False).encode()
    if args.export:
        site = BUILD / "site"
        site.mkdir(exist_ok=True)
        for name in FILES:
            shutil.copyfile(ASSETS / name, site / name)
        (site / "gallery.json").write_bytes(data)
        print(site)
        return
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), WorkbenchHandler)
    except OSError as exc:
        ap.exit(1, f"Could not open port {args.port}: {exc}. Choose another with --port.\n")
    with server:
        server.gallery = data
        server.authority = f"127.0.0.1:{server.server_port}"
        print(f"Open http://{server.authority}/   (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
