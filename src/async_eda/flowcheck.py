"""処理段 [5] の芽: 同期版と非同期版のフロー等価をシミュの記録で比べる。

テストベンチは各レジスタに書かれた値を 1 行ずつ「<名前> <値>」で記録する。
同期版はクロックごと、非同期版は click ごと（どちらもリセット値を先頭に含む）。
フロー等価（各レジスタに書かれる値の列が同じ）なら、各列は共通の長さまで一致する。
同期版は入力が尽きた後も回るので列が長く、非同期版はトークンの数だけで止まる。
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping


def read_trace(path: str | Path) -> dict[str, list[str]]:
    trace: dict[str, list[str]] = {}
    for line in Path(path).read_text().splitlines():
        if line.strip():
            name, value = line.split()
            trace.setdefault(name, []).append(value)
    return trace


@dataclass
class Mismatch:
    name: str
    index: int          # 何番目の値か（0 がリセット値）
    sync: str | None    # None は「その側に記録が無い」
    asyn: str | None

    def __str__(self) -> str:
        return f"{self.name}[{self.index}]: sync={self.sync} async={self.asyn}"


def compare(sync: Mapping[str, list[str]], asyn: Mapping[str, list[str]],
            min_len: int = 1) -> list[Mismatch]:
    """各レジスタの列を共通の長さまで比べ、最初の食い違いを返す。

    非同期側の列が min_len に届かないもの（デッドロックや取り込み漏れ）も食い違いとする。
    """
    bad: list[Mismatch] = []
    for name in sorted(set(sync) | set(asyn)):
        s, a = sync.get(name, []), asyn.get(name, [])
        for i, (x, y) in enumerate(zip(s, a)):
            if x != y:
                bad.append(Mismatch(name, i, x, y))
                break
        else:
            if len(a) < min_len:
                bad.append(Mismatch(name, len(a), s[len(a)] if len(s) > len(a) else None, None))
    return bad


def run_iverilog(sources: Iterable[str | Path], out_dir: str | Path, tag: str,
                 defines: Iterable[str] = (), params: Mapping[str, object] | None = None,
                 top: str | None = None, flags: Iterable[str] = (),
                 plusargs: Iterable[str] = (), tool_dir: Path | None = None,
                 transcript: Path | None = None) -> Path:
    """iverilog でコンパイルして vvp で走らせ、+log= に書かれた記録のパスを返す。"""
    compiler, runtime = [str(tool_dir / exe) if tool_dir else exe for exe in ("iverilog", "vvp")]
    for exe in (compiler, runtime):
        if shutil.which(exe) is None:
            raise FileNotFoundError(f"{exe} が見つからない")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    vvp, log = out / f"{tag}.vvp", out / f"{tag}.log"
    cmd = [compiler, "-g2012", *flags, "-o", str(vvp)]
    cmd += [f"-D{d}" for d in defines]
    if params:
        if top is None:
            raise ValueError("params を渡すときは top が要る")
        cmd += [f"-P{top}.{k}={v}" for k, v in params.items()]
    if top:
        cmd += ["-s", top]
    cmd += [str(Path(s).resolve()) for s in sources]
    built = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if built.returncode:
        raise RuntimeError("iverilog: " + "\n".join(built.stdout.splitlines()[:8]))
    result = subprocess.run([runtime, "-n", str(vvp.resolve()), f"+log={log.resolve()}", *plusargs],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=out)
    if transcript:
        transcript.write_text(result.stdout)
    result.check_returncode()
    return log


# ---- 配線後ネットリストのゲートレベルシミュ（iverilog）-------------------------------
#
# OpenROAD は平坦化後の名前を Verilog ではエスケープ識別子（\u_c1.u_fire ）、SDF では
# u_c1\.u_fire と書く。iverilog の $sdf_annotate は後者を「.」で階層に分けてしまい、
# 該当セルに遅延が当たらない。両方を同じ規則で英数字と _ だけの名前に置き換える。

_SAFE = re.compile(r"[^A-Za-z0-9_]")


def iverilog_name(name: str) -> str:
    return _SAFE.sub("_", name)


def sanitize_for_iverilog(netlist: str | Path, sdf: str | Path, out_dir: str | Path) -> tuple[Path, Path]:
    """エスケープ識別子を _ 区切りの名前にしたネットリストと SDF を out_dir に書く。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    v = re.sub(r"\\(\S+)\s", lambda m: iverilog_name(m.group(1)) + " ", Path(netlist).read_text())

    def inst(m: re.Match) -> str:
        raw = re.sub(r"\\(.)", r"\1", m.group(1))  # SDF のエスケープを外す
        return f"(INSTANCE {iverilog_name(raw)})"

    def pin(name: str) -> str:
        instance, sep, terminal = name.rpartition("/")
        if not sep:
            return name
        return iverilog_name(re.sub(r"\\(.)", r"\1", instance)) + sep + terminal

    s = re.sub(r"\(INSTANCE ([^)]+)\)", inst, Path(sdf).read_text())
    s = re.sub(r"(\(INTERCONNECT )(\S+) (\S+)",
               lambda m: m[1] + pin(m[2]) + " " + pin(m[3]), s)
    # OpenSTA omits the typ field of these informational headers even in a single corner.
    s = re.sub(r"(\((?:VOLTAGE|TEMPERATURE|PROCESS) )([0-9.-]+)::\2\)",
               r"\1\2:\2:\2)", s)
    nv, ns = out / Path(netlist).name, out / Path(sdf).name
    nv.write_text(v)
    ns.write_text(s)
    return nv, ns


def add_specify_from_sdf(models: str | Path, sdf: str | Path, out: str | Path, *, checks: bool = False) -> Path:
    """specify ブロックの無いセルモデルに、SDF の IOPATH に合わせた空の specify を差し込む。

    iverilog の $sdf_annotate は specify のモジュール経路（A *> X）にしか遅延を当てない。
    oss-cad-suite に付く sky130_fd_sc_hd.v は機能だけのモデルで specify が無いので、
    SDF に出てくるセル種別ごとに (入力 *> 出力) = 0; を足す（遅延の値は SDF が上書きする）。
    checks=True では TIMINGCHECK に対応する $setup/$hold/$width/$recovery/$removal も足す
    （Icarus 14 開発版が必要。限界値は SDF から入る）。
    """
    paths: dict[str, set[tuple[str, str]]] = {}
    limits: dict[str, set[str]] = {}
    cell = None
    for line in Path(sdf).read_text().splitlines():
        m = re.search(r'\(CELLTYPE "([^"]+)"\)', line)
        if m:
            cell = m.group(1)
            continue
        m = re.search(r"\(IOPATH (\S+) (\S+)", line)
        if m and cell:
            paths.setdefault(cell, set()).add((m.group(1), m.group(2)))
        m = re.search(r"\((SETUP|HOLD|RECOVERY|REMOVAL|WIDTH) \((\w+ \w+)\)(?: \((\w+ \w+)\))?", line)
        if m and cell and checks:
            kind, data, clock = m.group(1).lower(), m.group(2), m.group(3)
            args = {"hold": f"{clock}, {data}, 0", "width": f"{data}, 0"}.get(kind, f"{data}, {clock}, 0")
            limits.setdefault(cell, set()).add(f"${kind}({args});")

    def inject(m: re.Match) -> str:
        name, body = m.group(1), m.group(2)
        if name not in paths:
            return m.group(0)
        # 外側のセル（and2_1 など）の出力は中の子モジュールの出力ポートに直結していて、
        # そのままだと iverilog はモジュール経路の遅延を黙って捨てる。出力ごとに
        # buf プリミティブを挟み、経路の終点をこのモジュールの中で駆動する。
        outs = re.findall(r"^\s*output\s+(\w+)\s*;", body, flags=re.M)
        for o in outs:
            body = re.sub(rf"\.{o}\(\s*{o}\s*\)", f".{o}({o}__i)", body)
        wires = "".join(f"    wire {o}__i;\n" for o in outs)
        body = body.replace(");", ");\n" + wires, 1)
        glue = "".join(f"    buf ({o}, {o}__i);\n" for o in outs)
        spec = "".join(f"        ({i} *> {o}) = 0;\n" for i, o in sorted(paths[name]))
        spec += "".join(f"        {c}\n" for c in sorted(limits.get(name, ())))
        return f"module {name} {body}{glue}    specify\n{spec}    endspecify\nendmodule"

    text = re.sub(r"module (\S+) (\(.*?)endmodule", inject, Path(models).read_text(), flags=re.S)
    # 元ファイルの誤記（`endif の後のコメント記号抜け。-DFUNCTIONAL のときだけ構文エラーになる）
    text = re.sub(r"`endif[ \t]+(?!//)(\S)", r"`endif // \1", text)
    o = Path(out)
    o.parent.mkdir(parents=True, exist_ok=True)
    o.write_text(text)
    return o
