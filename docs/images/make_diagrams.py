"""Explanatory SVG figures of the desynchronisation documents (standard library only).

  /usr/bin/python3 docs/images/make_diagrams.py
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
INK, MUTED, LINE, BLUE, ORANGE, AQUA = "#191919", "#5c5c5c", "#8a8a8a", "#257de0", "#d9591a", "#008f73"
HEAD = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="'Hiragino Sans','Noto Sans JP','Noto Sans CJK JP',system-ui,sans-serif" font-size="13" fill="{ink}">
<rect width="{w}" height="{h}" fill="#ffffff"/>
<defs>{markers}</defs>
"""


def marker(name: str, color: str) -> str:
    return (f'<marker id="{name}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto-start-reverse" '
            f'markerUnits="userSpaceOnUse"><path d="M0,0 L8,4 L0,8 z" fill="{color}"/></marker>')


def text(x, y, s, size=13, color=INK, anchor="middle", weight="normal") -> str:
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}">{s}</text>\n'


def box(x, y, w, h, label, sub="", fill="#eef5fd", stroke=BLUE) -> str:
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>\n'
    out += text(x + w / 2, y + h / 2 + (-3 if sub else 5), label, 14, weight="600")
    return out + (text(x + w / 2, y + h / 2 + 14, sub, 11, MUTED) if sub else "")


def path(d, color, dash="", width=1.8) -> str:
    name = {BLUE: "b", ORANGE: "o", LINE: "g", AQUA: "a"}[color]
    dash = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{dash} marker-end="url(#{name})"/>\n'


def svg(name: str, w: int, h: int, body: str) -> None:
    marks = "".join(marker(n, c) for n, c in (("b", BLUE), ("o", ORANGE), ("g", LINE), ("a", AQUA)))
    (HERE / name).write_text(HEAD.format(w=w, h=h, ink=INK, markers=marks) + body + "</svg>\n")


def network(words: dict, name: str) -> None:
    """Three regions with a value that skips one of them: registers, clicks, requests, acknowledges."""
    b = text(24, 28, words["title"], 15, anchor="start", weight="600")
    xs = (70, 330, 590)
    for k, x in enumerate(xs):
        b += box(x, 210, 120, 50, f"{words['reg']} {'ABC'[k]}")
        b += box(x, 90, 120, 44, f"click {'ABC'[k]}", fill="#fff4ee", stroke=ORANGE)
        b += path(f"M{x + 60},134 V208", LINE)
    b += text(xs[0] + 66, 176, words["pulse"], 11, MUTED, "start")
    for k in (0, 1):                                              # logic, request with delay line, acknowledge
        x = xs[k] + 120
        b += f'<ellipse cx="{x + 70}" cy="235" rx="38" ry="17" fill="#f4f4f4" stroke="{LINE}"/>' + text(x + 70, 239, words["logic"], 11, MUTED)
        b += path(f"M{x},235 H{x + 30}", LINE) + path(f"M{x + 108},235 H{x + 138}", LINE)
        b += f'<rect x="{x + 42}" y="94" width="56" height="18" rx="3" fill="#ffffff" stroke="{BLUE}"/>' + text(x + 70, 107, words["delay"], 10.5, MUTED)
        b += path(f"M{x},103 H{x + 40}", BLUE) + path(f"M{x + 98},103 H{x + 138}", BLUE)
        b += path(f"M{x + 140},124 H{x + 2}", ORANGE, "5 4")
    b += f'<path d="M{xs[0] + 100},260 C{xs[0] + 160},318 {xs[2] - 60},318 {xs[2] + 20},262" fill="none" stroke="{LINE}" stroke-width="1.8" marker-end="url(#g)"/>'
    b += text(390, 322, words["skip"], 11.5, MUTED)
    b += f'<path d="M{xs[2] + 30},90 C{xs[2] - 60},44 {xs[0] + 180},44 {xs[0] + 92},88" fill="none" stroke="{ORANGE}" stroke-width="1.8" stroke-dasharray="5 4" marker-end="url(#o)"/>'
    b += text(390, 50, words["skipack"], 11.5, MUTED)
    y = 356
    b += path(f"M70,{y} H104", BLUE) + text(112, y + 4, words["req"], 12, anchor="start")
    b += path(f"M330,{y} H364", ORANGE, "5 4") + text(372, y + 4, words["ack"], 12, anchor="start")
    b += path(f"M590,{y} H624", LINE) + text(632, y + 4, words["data"], 12, anchor="start")
    svg(name, 780, 380, b)


def ripple(words: dict, name: str) -> None:
    """The three-stage example under three partitions: the cycle that sets the period."""
    b = text(24, 28, words["title"], 15, anchor="start", weight="600")
    rows = ((words["levels"], [(200, 90, "A"), (355, 90, "B"), (510, 90, "C")], "3.6 + 0.9 + 0.9", "5.4 ns"),
            (words["timed"], [(200, 245, "A, B"), (510, 90, "C")], "3.6 + 0.9", "4.5 ns"),
            (words["single"], [(200, 400, "A, B, C")], "3.6", "3.6 ns"))
    for k, (label, regions, terms, cost) in enumerate(rows):
        y = 84 + 116 * k
        b += text(24, y + 25, label, 13, anchor="start", weight="600")
        for x, w, p in regions:
            b += box(x, y, w, 40, p)
        first, last = regions[0], regions[-1]
        if len(regions) > 1:
            x0, x1 = first[0] + first[1] / 2, last[0] + last[1] / 2
            b += (f'<path d="M{x0},{y} C{x0 + 40},{y - 34} {x1 - 40},{y - 34} {x1},{y - 2}" fill="none" stroke="{BLUE}" '
                  f'stroke-width="1.8" marker-end="url(#b)"/>')
            for (xa, wa, _), (xb, wb, _) in zip(regions, regions[1:]):
                b += path(f"M{xb + wb / 2 - 12},{y + 40} v16 H{xa + wa / 2 + 12} v-14", ORANGE, "5 4")
                b += text((xa + wa / 2 + xb + wb / 2) / 2, y + 72, "0.9", 11.5, MUTED)
        else:
            b += (f'<path d="M530,{y} C520,{y - 34} 280,{y - 34} 270,{y - 2}" fill="none" stroke="{BLUE}" stroke-width="1.8" '
                  f'marker-end="url(#b)"/>')
        b += text(400, y - 30, "3.6", 11.5, MUTED)
        b += text(640, y + 16, terms, 12, MUTED, "start") + text(640, y + 36, cost, 15, anchor="start", weight="600")
    b += path("M200,404 H234", BLUE) + text(242, 408, words["req"], 12, anchor="start")
    b += path("M450,404 H484", ORANGE, "5 4") + text(492, 408, words["ack"], 12, anchor="start")
    svg(name, 780, 426, b)


JA = dict(title="3 領域の制御網：A の値が B を飛び越えて C にも届く場合", reg="FF 群", pulse="取り込み", logic="論理", delay="遅延線",
          skip="飛び越し依存 A → C（データ）", skipack="C → A の応答：C が取り込むまで A は次の値に進めない",
          req="要求（1 トークン・遅延線あり）", ack="応答（0 トークン）", data="データ")
EN = dict(title="Control of three regions; a value of A also skips B and feeds C", reg="registers", pulse="capture", logic="logic", delay="delay",
          skip="skipping dependency A → C (data)", skipack="acknowledge C → A: A may not move on before C has captured",
          req="request (one token, delay line)", ack="acknowledge (no token)", data="data")
JA2 = dict(title="周期を決める閉路（1 トークンで 1 周するのにかかる時間 [ns]）", levels="段ごとに 3 領域", timed="A と B をまとめる", single="全部まとめる",
           req="要求 A → C（遅延線 3.6 ns）", ack="応答（1 段 0.9 ns）")
EN2 = dict(title="The cycle that sets the period (time for one token to go round, ns)", levels="one per stage", timed="A and B merged",
           single="all merged", req="request A → C (delay line, 3.6 ns)", ack="acknowledge (0.9 ns each)")

if __name__ == "__main__":
    network(JA, "領域と制御網.svg")
    network(EN, "Regions and control network.svg")
    ripple(JA2, "領域分割と周期.svg")
    ripple(EN2, "Partition and cycle time.svg")
