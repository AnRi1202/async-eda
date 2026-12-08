"""Yosys の JSON ネットリストを読み、FF（記憶素子）とその間のデータ依存を列挙する。

処理段 [1]（領域分割）の入口。ここでは「どの FF の出力が、組合せ回路を通って
どの FF の入力に届くか」を求めるところまでを行う。グループ化はまだしない。

端点の呼び方:
  FF          … Q につながるネット名（無ければセル名）
  外部入力    … "in:<ポート名>"
  外部出力    … "out:<ポート名>"
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

# Yosys の内部セルのうち記憶素子とみなすもの（粗粒度）
_COARSE_FF = {
    "$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce",
    "$aldff", "$aldffe", "$dffsr", "$dffsre",
    "$dlatch", "$adlatch", "$dlatchsr",
}
# 細粒度（techmap 後の 1 ビットセル）の接頭辞
_FINE_FF_PREFIX = ("$_DFF", "$_DFFE", "$_SDFF", "$_SDFFE", "$_SDFFCE",
                   "$_ALDFF", "$_ALDFFE", "$_DFFSR", "$_DFFSRE",
                   "$_DLATCH", "$_SR_")

# データ依存として辿る FF の入力ポート（クロック・リセットは辿らない）
_DATA_PORTS = ("D", "E", "EN", "AD")
_CLOCK_PORTS = ("CLK", "C")

Bit = int | str  # Yosys のビット番号、または定数 "0" "1" "x" "z"


def is_ff_type(cell_type: str) -> bool:
    return cell_type in _COARSE_FF or cell_type.startswith(_FINE_FF_PREFIX)


@dataclass
class FlipFlop:
    name: str            # 表示名（Q のネット名 or セル名）
    cell: str            # Yosys のセル名
    type: str            # $adff など
    width: int
    clock: list[Bit] = field(default_factory=list)
    d: list[Bit] = field(default_factory=list)
    q: list[Bit] = field(default_factory=list)


class Netlist:
    """1 モジュール分（flatten 済みを想定）の Yosys JSON を扱う。"""

    def __init__(self, module_name: str, module: dict):
        self.name = module_name
        self.ports: dict = module.get("ports", {})
        self.cells: dict = module.get("cells", {})
        self.netnames: dict = module.get("netnames", {})
        self._driver: dict[Bit, tuple[str, str]] = {}  # bit -> (種別, 名前)
        self._ffs: dict[str, FlipFlop] = {}            # セル名 -> FF
        self._build()

    # ---- 構築 -------------------------------------------------------------
    def _build(self) -> None:
        for pname, p in self.ports.items():
            if p["direction"] in ("input", "inout"):
                for b in p["bits"]:
                    self._driver[b] = ("in", pname)

        for cname, c in self.cells.items():
            dirs = c.get("port_directions")
            if dirs is None:
                raise ValueError(f"セル {cname} ({c['type']}) に port_directions が無い")
            if is_ff_type(c["type"]):
                ff = self._make_ff(cname, c)
                self._ffs[cname] = ff
                for b in ff.q:
                    self._driver[b] = ("ff", cname)
            else:
                for port, d in dirs.items():
                    if d == "output":
                        for b in c["connections"][port]:
                            self._driver[b] = ("cell", cname)

    def _make_ff(self, cname: str, c: dict) -> FlipFlop:
        conn = c["connections"]
        q = list(conn.get("Q", []))
        d = [b for p in _DATA_PORTS if p in conn for b in conn[p]]
        clk = [b for p in _CLOCK_PORTS if p in conn for b in conn[p]]
        return FlipFlop(name=self._name_for_bits(q) or cname, cell=cname,
                        type=c["type"], width=len(q), clock=clk, d=d, q=q)

    def _name_for_bits(self, bits: list[Bit]) -> str | None:
        """Q のビット列とちょうど一致する、利用者が付けたネット名を探す。"""
        for nname, n in self.netnames.items():
            if not n.get("hide_name") and n["bits"] == bits:
                return nname
        return None

    # ---- 問い合わせ -------------------------------------------------------
    def flip_flops(self) -> list[FlipFlop]:
        return sorted(self._ffs.values(), key=lambda f: f.name)

    def sources_of(self, bits: Iterable[Bit]) -> set[str]:
        """ビット列から組合せ回路を逆に辿り、届く FF / 外部入力の集合を返す。"""
        found: set[str] = set()
        seen: set[Bit] = set()
        stack = [b for b in bits if not isinstance(b, str)]  # 定数は除く
        while stack:
            b = stack.pop()
            if b in seen:
                continue
            seen.add(b)
            drv = self._driver.get(b)
            if drv is None:
                continue  # 未駆動（浮き）
            kind, name = drv
            if kind == "in":
                found.add(f"in:{name}")
            elif kind == "ff":
                found.add(self._ffs[name].name)
            else:
                c = self.cells[name]
                for port, d in c["port_directions"].items():
                    if d == "input":
                        stack.extend(x for x in c["connections"][port]
                                     if not isinstance(x, str))
        return found

    def ff_edges(self) -> set[tuple[str, str]]:
        """(送り元, 送り先) の集合。送り元は FF か in:、送り先は FF か out:。"""
        edges: set[tuple[str, str]] = set()
        for ff in self._ffs.values():
            for src in self.sources_of(ff.d):
                edges.add((src, ff.name))
        for pname, p in self.ports.items():
            if p["direction"] in ("output", "inout"):
                for src in self.sources_of(p["bits"]):
                    edges.add((src, f"out:{pname}"))
        return edges


def load_json(path: str | Path, top: str | None = None) -> Netlist:
    data = json.loads(Path(path).read_text())
    mods = data["modules"]
    if top is None:
        tops = [m for m, v in mods.items()
                if str(v.get("attributes", {}).get("top", "0")).lstrip("0")]
        if len(tops) != 1:
            raise ValueError(f"top を一意に決められない: {tops or list(mods)}")
        top = tops[0]
    return Netlist(top, mods[top])


def synth_to_json(sources: Iterable[str | Path], top: str, out_json: str | Path,
                  yosys: str = "yosys", *, check: bool = False, unmap_enable: bool = False) -> Path:
    """Verilog を Yosys で読み、flatten した粗粒度ネットリストを JSON に書く。

    techmap はしない（FF を語単位のまま残し、領域分割で扱いやすくするため）。
    """
    exe = shutil.which(yosys)
    if exe is None:
        raise FileNotFoundError(f"{yosys} が見つからない")
    out = Path(out_json)
    out.parent.mkdir(parents=True, exist_ok=True)
    reads = "; ".join(f'read_verilog -sv "{Path(s).resolve()}"' for s in sources)
    validate = "check -assert; " if check else ""
    unmap = "dffunmap -ce-only; " if unmap_enable else ""
    script = (f"{reads}; hierarchy -check -top {top}; proc; flatten; opt; "
              f'{unmap}opt_clean; {validate}write_json "{out.resolve()}"')
    subprocess.run([exe, "-q", "-p", script], check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return out


def main(argv: list[str] | None = None) -> int:
    """python -m async_eda <top> <file.v>... で FF と依存を表示する。"""
    import argparse

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("top")
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--out", default="build/netlist.json")
    ap.add_argument("--async-verilog", metavar="FILE", help="generate a click-controlled Verilog module")
    ap.add_argument("--delays", type=int, nargs="+", help="buffer counts in pipeline order (forward, return in feedback mode)")
    ap.add_argument("--feedback", action="store_true", help="generate a prepare/commit feedback bank")
    ap.add_argument("--step-enable", metavar="PORT", help="schedule feedback transitions while this output is high")
    a = ap.parse_args(argv)
    if a.step_enable:
        a.feedback = True
    if a.feedback and not a.async_verilog:
        ap.error("--feedback requires --async-verilog")
    if a.delays is not None and not a.async_verilog:
        ap.error("--delays requires --async-verilog")
    nl = load_json(synth_to_json(a.sources, a.top, a.out, check=bool(a.async_verilog),
                                 unmap_enable=a.feedback), a.top)
    if a.async_verilog:
        from .pipeline import generate_pipeline
        try:
            regions = generate_pipeline(a.out, a.top, a.async_verilog, a.delays, feedback=a.feedback, enable_port=a.step_enable)
        except ValueError as exc:
            ap.error(str(exc))
        for i, group in enumerate(regions, 1):
            print(f"R{i}: " + ", ".join(ff.name for ff in group))
    for ff in nl.flip_flops():
        print(f"FF {ff.name:12s} {ff.type:8s} width={ff.width}")
    for src, dst in sorted(nl.ff_edges()):
        print(f"  {src} -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
