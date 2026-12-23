"""Figures of the paper from docs/results/desync/*.tsv.

Needs matplotlib, which the tool itself does not use; only the paper is built with it.
  /usr/bin/python3 docs/paper/figures.py
"""

import csv
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

HERE = Path(__file__).resolve().parent
DATA, OUT = HERE.parent / "results/desync", HERE / "figures"
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"          # first three slots of a CVD-checked order
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7.5, "axes.edgecolor": "#bbbbbb", "axes.linewidth": 0.7,
                     "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
                     "grid.linewidth": 0.6, "axes.axisbelow": True, "legend.frameon": False, "svg.fonttype": "none",
                     "pdf.fonttype": 42})


def read(name: str) -> list[dict]:
    path = DATA / name
    return list(csv.DictReader(path.open(), delimiter="\t")) if path.exists() else []


def save(fig, name: str) -> None:
    OUT.mkdir(exist_ok=True)
    for kind in ("pdf", "svg"):
        fig.savefig(OUT / f"{name}.{kind}", bbox_inches="tight")
    fig.savefig(OUT / f"{name}.png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(name)


def granularity(plat: str = "sky130hd") -> None:
    """Regions against the cycle time of the direct network, per design."""
    rows = [r for r in read(f"{plat} partitions.tsv")]
    names = [b for b in dict.fromkeys(r["bench"] for r in rows)
             if max(int(r["regions"]) for r in rows if r["bench"] == b) > 4 and b not in ("picorv32", "dyn_node")][:8]
    if not names:
        return
    cols = 4
    fig, axes = plt.subplots(-(-len(names) // cols), cols, figsize=(7.1, 1.75 * -(-len(names) // cols)), squeeze=False)
    styles = dict(greedy=(ORANGE, "s", "fewest channels"), level=(AQUA, "D", "pipeline level"), timed=(BLUE, "o", "this work"))
    for ax, b in zip(axes.flat, names):
        mine = [r for r in rows if r["bench"] == b]
        base = min(float(r["direct_cycle_ns"]) for r in mine if r["policy"] == "single")
        for policy, (color, marker, label) in styles.items():
            pts = sorted((int(r["regions"]), float(r["direct_cycle_ns"]) / base) for r in mine
                         if r["policy"] == policy or (policy != "level" and r["policy"] in ("single", "scc")))
            ax.plot(*zip(*pts), color=color, marker=marker, ms=4.2, lw=0 if policy == "level" else 1.5, label=label,
                    markeredgecolor="white", markeredgewidth=0.6, zorder=4 if policy == "timed" else 3)
        ax.set_title(b, fontsize=8, color=INK, loc="left")
        ax.set_ylim(bottom=0.9)
        ax.set_xlim(left=0)
        ax.xaxis.set_major_locator(MaxNLocator(5, integer=True))
    for ax in axes.flat[len(names):]:
        ax.axis("off")
    for ax in axes[-1]:
        ax.set_xlabel("regions")
    for ax in axes[:, 0]:
        ax.set_ylabel("cycle / one region")
    fig.legend(*axes.flat[0].get_legend_handles_labels(), loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.07))
    fig.tight_layout()
    save(fig, "granularity")


def optimality() -> None:
    rows = read("optimality.tsv")
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(3.4, 1.9))
    for key, color, label in (("direct", ORANGE, "direct"), ("greedy", AQUA, "greedy"), ("refined", BLUE, "greedy + search")):
        q = sorted(float(r[key]) / float(r["optimum"]) for r in rows)
        ax.step(q, [(k + 1) / len(q) * 100 for k in range(len(q))], where="post", color=color, lw=1.8, label=label)
    ax.set_xlim(1, 2.5)
    ax.set_ylim(0, 101)
    ax.set_xlabel("control area / lower bound of the optimum")
    ax.set_ylabel("cases [%]")
    ax.legend(loc="lower right")
    save(fig, "optimality")


def faults() -> None:
    rows = [r for p in ("sky130hd", "gf180") for r in read(f"{p} delay faults.tsv")]
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(3.4, 0.55 + 0.2 * len(rows)))
    for k, r in enumerate(rows):
        predicted, seen = float(r["predicted_factor"]), float(r["first_failure"] or 0)
        ax.plot([seen, predicted], [k, k], color="#c9c9c9", lw=1.2, zorder=2)
        ax.plot(predicted, k, "o", color=BLUE, ms=5, markeredgecolor="white", label="sign-off limit" if not k else None, zorder=3)
        ax.plot(seen, k, "X", color=ORANGE, ms=5.5, markeredgecolor="white", label="first failure in simulation" if not k else None, zorder=3)
    ax.set_yticks(range(len(rows)), [f"{r['bench']} {r['variant'].removesuffix('_min')}" for r in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.set_xlabel("delay of the request lines / nominal")
    ax.legend(loc="upper center", bbox_to_anchor=(0.4, 1.0 + 0.45 / len(rows) + 0.1), ncol=2, handletextpad=0.2)
    save(fig, "faults")


def variation() -> None:
    """Share of failing samples when every cell varies on its own."""
    rows = [r for p in ("sky130hd", "gf180") for r in read(f"{p} variation.tsv")]
    if not rows:
        return
    runs = list(dict.fromkeys((r["platform"], r["bench"], r["variant"]) for r in rows))
    levels = sorted({float(r["sigma"]) for r in rows})
    table = {(r["platform"], r["bench"], r["variant"], float(r["sigma"])): int(r["failed"]) / int(r["samples"]) for r in rows}
    fig, ax = plt.subplots(figsize=(3.4, 1.9))
    total = [100 * sum(table.get((*k, s), 0) for k in runs) / len(runs) for s in levels]
    for k in runs:
        ax.plot([100 * s for s in levels], [100 * table.get((*k, s), 0) for s in levels], color="#c9c9c9", lw=0.9, zorder=2)
    ax.plot([], [], color="#c9c9c9", lw=0.9, label="single layouts")
    ax.plot([100 * s for s in levels], total, color=BLUE, marker="o", ms=4.5, lw=2, markeredgecolor="white", label="mean", zorder=3)
    ax.set_xlabel("standard deviation of each cell delay [%]")
    ax.set_ylabel("failing samples [%]")
    ax.set_ylim(-2, 102)
    ax.legend(loc="upper left")
    save(fig, "variation")


def corners() -> None:
    """Synchronous circuit clocked for its slow corner against the self-timed circuit in each corner."""
    rows = read("gf180 routed.tsv")
    by = defaultdict(dict)
    for r in rows:
        by[r["bench"]][r["variant"]] = r
    names = [b for b, v in by.items() if "sync" in v and "single_min" in v and v["single_min"].get("cycle_ss_ns")]
    if not names:
        return
    fig, ax = plt.subplots(figsize=(3.4, 2.0))
    width = 0.26
    for k, (c, color, label) in enumerate((("cycle_ss_ns", ORANGE, "slow"), ("cycle_ns", AQUA, "typical"), ("cycle_ff_ns", BLUE, "fast"))):
        ratio = [float(by[b]["single_min"][c]) / float(by[b]["sync"]["cycle_ss_ns"]) for b in names]
        ax.bar([i + (k - 1) * width for i in range(len(names))], ratio, width - 0.03, color=color, label=label)
    ax.axhline(1, color=MUTED, lw=1.2, ls=(0, (5, 3)))
    ax.text(len(names) - 0.45, 1.02, "synchronous, slow-corner clock", ha="right", va="bottom", fontsize=6.5, color=MUTED)
    ax.set_xticks(range(len(names)), names, rotation=30, ha="right")
    ax.grid(axis="x", visible=False)
    ax.set_ylabel("cycle time ratio")
    ax.legend(loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.18), handlelength=1)
    save(fig, "corners")


if __name__ == "__main__":
    granularity()
    optimality()
    faults()
    variation()
    corners()
