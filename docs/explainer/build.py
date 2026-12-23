"""Fill docs/explainer/template.html with the measured results and write build/explainer/index.html.

  /usr/bin/python3 docs/explainer/build.py
"""

import csv
import statistics
from collections import defaultdict
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "docs/results/desync"
gmean = statistics.geometric_mean


def read(name: str) -> list[dict]:
    path = DATA / name
    return list(csv.DictReader(path.open(), delimiter="\t")) if path.exists() else []


num = lambda r, k: float(r[k]) if r and r.get(k) not in (None, "") else None
fmt = lambda v, s=".2f": "–" if v is None else format(v, s)


def by_bench(rows):
    out = defaultdict(dict)
    for r in rows:
        out[r["bench"]][r["variant"]] = r
    return out


def bars(rows: list[tuple[str, list[tuple[float, str, str]]]], top: float) -> str:
    """rows: (label, [(value, text, colour)])"""
    return "".join(f'<div class="bar"><div>{escape(label)}</div><div>' + "".join(
        f'<span><i style="width:{max(0.6, 100 * v / top):.1f}%;background:{c}"></i>{escape(t)}</span>' for v, t, c in vals)
        + "</div></div>" for label, vals in rows)


def jpeg() -> str:
    rows = [r for r in read("sky130hd partitions.tsv") if r["bench"] == "jpeg"]
    if not rows:
        return ""
    one = num(next(r for r in rows if r["policy"] == "single"), "direct_cycle_ns")
    pick = [next(r for r in rows if r["policy"] == "single")]
    timed = sorted((r for r in rows if r["policy"] == "timed" and int(r["regions"]) > 1), key=lambda r: int(r["regions"]))
    for limit in (1.12, 1.6, 2.2):
        ok = [r for r in timed if num(r, "direct_cycle_ns") <= limit * one]
        if ok and ok[-1] not in pick:
            pick.append(ok[-1])
    pick += [next(r for r in rows if r["policy"] == p) for p in ("level", "scc")]
    label = dict(single="単一領域", timed="周期を見て選ぶ", level="段ごと", scc="最小の分割")
    worst = max(num(r, "direct_cycle_ns") for r in pick)
    level = next(r for r in rows if r["policy"] == "level")
    body = bars([(f"{label[r['policy']]}（{r['regions']}）", [(num(r, "direct_cycle_ns"), f"{num(r, 'direct_cycle_ns'):.1f} ns",
                  "#ff5c8a" if r["policy"] in ("level", "scc") else "#8fd3ff")]) for r in pick], worst)
    size = next(r for r in read("designs.tsv") if r["bench"] == "jpeg")
    return f"""<section class="band"><div class="in two"><div><h2>5,891 ビットの JPEG エンコーダでは、段ごとの分割で周期が {num(level, 'direct_cycle_ns') / one:.0f} 倍になる</h2>
<p>深いパイプラインを段ごとに切ると、何十段も飛び越す値のために応答の列が連なります。周期を決める閉路だけを選んでまとめると、領域を多く残したまま、この列を消せます。</p>
<p class="note">括弧内は領域の数。{size['registers']} 個のレジスタを {size['scc_regions']} 個まで分けられます。合成後の遅延（sky130）を使った計算値で、この設計は配線していません。</p></div>
<div>{body}</div></div></section>"""


def routed() -> str:
    sky = by_bench(read("sky130hd routed.tsv"))
    lines, ratio = [], defaultdict(list)
    for b, v in sky.items():
        s = v.get("sync")
        if not s or not v.get("single_min"):
            continue
        cells = [escape(b), fmt(num(s, "cycle_ns"))]
        for name in ("single_min", "timed_min", "level_min"):
            r = v.get(name)
            if name != "single_min":
                cells.append(r["regions"] if r else "–")
            q = num(r, "cycle_ns")
            cells.append(fmt(q))
            if q:
                ratio[name].append(q / num(s, "cycle_ns"))
                if num(r, "pj_per_token") and num(s, "pj_per_token"):
                    ratio[name + "e"].append(num(r, "pj_per_token") / num(s, "pj_per_token"))
                ratio[name + "a"].append(num(r, "area_um2") / num(s, "area_um2"))
        lines.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    if not lines:
        return ""
    m = {k: gmean(v) for k, v in ratio.items()}
    keys = [(fmt(m["single_min"]) + " 倍", "周期（単一領域、同期版との比）"), (fmt(m["single_mina"]) + " 倍", "面積（単一領域）")]
    if "single_mine" in m:
        keys.append((fmt(m["single_mine"]) + " 倍", "1 トークンのエネルギー（単一領域）"))
    return f"""<section class="band lift"><div class="in"><h2>典型コーナーでは、同期版より遅い</h2>
<div class="keys">{''.join(f'<div><strong>{a}</strong>{b}</div>' for a, b in keys)}</div>
<p>同期版は、典型コーナーで配線後に動く最短の周期です。非同期版は、20 % の遅延マージン、出力の受け渡し、領域間の応答の分だけ長くなります。</p>
<div class="scroll"><table><thead><tr><th rowspan="2">設計</th><th>同期</th><th>単一領域</th><th colspan="2">周期を見て選ぶ</th><th colspan="2">段ごと</th></tr><tr><th>周期 ns</th><th>周期 ns</th><th>領域</th><th>周期 ns</th><th>領域</th><th>周期 ns</th></tr></thead><tbody>{''.join(lines)}</tbody></table></div><p class="note">sky130、配線後の寄生で測った値。</p></div></section>"""


def corners() -> str:
    gf = by_bench(read("gf180 routed.tsv"))
    rows, tt, ff = [], [], []
    for b, v in gf.items():
        s, r = v.get("sync"), v.get("single_min")
        if not s or not r or not num(r, "cycle_ss_ns"):
            continue
        ref = num(s, "cycle_ss_ns")
        q = [num(r, k) / ref for k in ("cycle_ss_ns", "cycle_ns", "cycle_ff_ns")]
        tt.append(q[1])
        ff.append(q[2])
        rows.append((b, [(q[0], f"低速 {q[0]:.2f}", "#5f86ad"), (q[1], f"典型 {q[1]:.2f}", "#8fd3ff"), (q[2], f"高速 {q[2]:.2f}", "#ffffff")]))
    if not rows:
        return ""
    top = max(v for _, vals in rows for v, _, _ in vals)
    return f"""<section class="band deep"><div class="in two"><div><h2>ばらつきを含めると、典型のチップで {gmean(tt):.2f} 倍、高速なチップで {gmean(ff):.2f} 倍の周期になる</h2>
<p>同期版は、いちばん遅いチップに合わせたクロックで全チップを動かします。遅延線は論理と同じチップの上にあるので、チップが速ければ一緒に速くなります。</p>
<p class="note">棒は、同期版の低速コーナーの周期を 1 とした比（gf180、単一領域、配線後）。遅延線は典型コーナーだけで長さを決めました。クロックをチップごとに調整する同期設計とは比べていません。</p></div>
<div>{bars(rows, top)}</div></div></section>"""


def checks() -> str:
    route = [r for p in ("sky130hd", "gf180") for r in read(f"{p} routed.tsv")]
    sims = [r.get(k) for r in route for k in ("sim", "sim_ss", "sim_ff")]
    lec = [r["lec"].split("/") for r in route if r.get("lec")]
    fault = [f for p in ("sky130hd", "gf180") for f in read(f"{p} delay faults.tsv")]
    vary = [v for p in ("sky130hd", "gf180") for v in read(f"{p} variation.tsv") if float(v["sigma"]) <= 0.1]
    rtl = read("rtl checks.tsv")
    part = read("partition optimality.tsv")
    items = [f"{len(rtl)} 通りの変換結果（設計 × 切り方 × 制御）を RTL で同期版と比べ、不一致は {sum(r['equivalent'] != 'True' for r in rtl)} 件。",
             f"配線後のネットリスト {len(lec)} 個を形式検証し、{sum(a == b for a, b in lec)} 個で全比較点を証明。",
             f"配線後の遅延を入れたシミュレーション {sum(s in ('ok', 'FAIL') for s in sims)} 回のうち、失敗は {sims.count('FAIL')} 回。"]
    if fault:
        items.append(f"遅延線を 5 % 刻みで短くする試験 {sum(int(f['points']) for f in fault)} 点で、サインオフが安全とした範囲の失敗は {sum(int(f['failures_above_prediction']) for f in fault)} 点。")
    if vary:
        items.append(f"全セルの遅延をばらばらに振る試験（標準偏差 10 % まで）{sum(int(v['samples']) for v in vary)} 回で、失敗は {sum(int(v['failed']) for v in vary)} 回。")
    if part:
        hit = sum(r[f"optimum_{s}"] == r[f"found_{s}"] for r in part for s in ("0.1", "0.25", "0.5"))
        items.append(f"領域の選び方を小さいグラフの全列挙と比べ、{3 * len(part)} 通り中 {hit} 通りで最適。")
    return f"""<section class="band"><div class="in two"><div><h2>確かめたこと</h2><ul>{''.join(f'<li>{x}</li>' for x in items)}</ul></div>
<div><h2>まだ言えないこと</h2><ul><li>チップは作っていません。数値はすべてレイアウト後の計算とシミュレーションです。</li>
<li>統計的なばらつきを考えたサインオフ（OCV）はしていません。</li>
<li>クロックゲーティングした同期版とは比べていません。全 FF が毎トークン動くので、待機の多い回路では不利です。</li>
<li>メモリは FF に展開します。クロックとリセットは 1 本ずつに限ります。</li></ul></div></div></section>"""


def main() -> None:
    page = (HERE / "template.html").read_text().replace("<!--RESULTS-->", jpeg() + routed() + corners() + checks())
    out = ROOT / "build/explainer/index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page)
    print(out)


if __name__ == "__main__":
    main()
