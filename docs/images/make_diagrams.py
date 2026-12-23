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
    """Same pipeline, three partitions: acknowledge ripple on the critical cycle."""
    b = text(24, 28, words["title"], 15, anchor="start", weight="600")
    rows = ((words["levels"], ("A", "B", "C", "D"), "D₍A→D₎ + 3a"), (words["timed"], ("A B C", "D"), "D₍A→D₎ + a"),
            (words["single"], ("A B C D",), "D₍A→D₎"))
    for k, (label, parts, cost) in enumerate(rows):
        y = 62 + 112 * k
        b += text(24, y + 32, label, 13, anchor="start", weight="600")
        n, x0, width = len(parts), 200, 400
        each = {4: 70, 2: 0, 1: 0}[n]
        xs, ws = [], []
        if n == 4:
            xs, ws = [x0 + 110 * i for i in range(4)], [each] * 4
        elif n == 2:
            xs, ws = [x0, x0 + 330], [290, 70]
        else:
            xs, ws = [x0], [width]
        for x, w, p in zip(xs, ws, parts):
            b += box(x, y + 8, w, 40, p)
        if n > 1:
            b += (f'<path d="M{xs[0] + ws[0] / 2},{y + 8} C{xs[0] + ws[0] / 2 + 40},{y - 22} {xs[-1]},{y - 22} {xs[-1] + ws[-1] / 2},{y + 6}" '
                  f'fill="none" stroke="{BLUE}" stroke-width="1.8" marker-end="url(#b)"/>')
            for i in range(n - 1, 0, -1):
                b += path(f"M{xs[i] + ws[i] / 2},{y + 48} v14 H{xs[i - 1] + ws[i - 1] - 14} v-12", ORANGE, "5 4")
        else:
            b += (f'<path d="M{x0 + 330},{y + 8} C{x0 + 330},{y - 24} {x0 + 70},{y - 24} {x0 + 70},{y + 6}" fill="none" stroke="{BLUE}" '
                  f'stroke-width="1.8" marker-end="url(#b)"/>')
        b += text(640, y + 26, words["cycle"], 11, MUTED, "start") + text(640, y + 46, cost, 14, anchor="start", weight="600")
    b += path("M200,404 H234", BLUE) + text(242, 408, words["req"], 12, anchor="start")
    b += path("M430,404 H464", ORANGE, "5 4") + text(472, 408, words["ack"], 12, anchor="start")
    svg(name, 780, 426, b)


JA = dict(title="3 領域の制御網：A の値が B を飛び越えて C にも届く場合", reg="FF 群", pulse="取り込み", logic="論理", delay="遅延線",
          skip="飛び越し依存 A → C（データ）", skipack="C → A の応答：C が取り込むまで A は次の値に進めない",
          req="要求（1 トークン・遅延線あり）", ack="応答（0 トークン）", data="データ")
EN = dict(title="Control of three regions; a value of A also skips B and feeds C", reg="registers", pulse="capture", logic="logic", delay="delay",
          skip="skipping dependency A → C (data)", skipack="acknowledge C → A: A may not move on before C has captured",
          req="request (one token, delay line)", ack="acknowledge (no token)", data="data")
JA2 = dict(title="領域の切り方と周期（A → D の依存がある 4 段）", levels="段ごとに分割", timed="timed で 2 領域", single="単一領域", cycle="周期の下界",
           req="要求 A → D", ack="応答の連鎖（1 段ごとに遅延 a）")
EN2 = dict(title="Partition and cycle time (four stages with a dependency A → D)", levels="one per stage", timed="timed, two regions",
           single="one region", cycle="lower bound", req="request A → D", ack="chain of acknowledges, a per region")

if __name__ == "__main__":
    network(JA, "領域と制御網.svg")
    network(EN, "Regions and control network.svg")
    ripple(JA2, "領域分割と周期.svg")
    ripple(EN2, "Partition and cycle time.svg")
