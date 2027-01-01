"""Draws charts/design.png, the design diagram in the report.

    python -m bench.diagram
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

from .common import ROOT

BLUE, ORANGE, AQUA, INK, QUIET = "#257de0", "#f47230", "#00a383", "#191919", "#5f6663"
plt.rcParams["font.family"] = "DejaVu Sans"


def main():
    fig, ax = plt.subplots(figsize=(10, 4.7))
    ax.set(xlim=(0, 100), ylim=(0, 47))
    ax.axis("off")

    def box(x, y, w, h, title, sub="", edge=INK, face="white"):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1",
                                    fc=face, ec=edge, lw=1.6))
        ax.text(x + w / 2, y + h / 2 + (1.45 if sub else 0), title, ha="center", va="center",
                fontsize=12, weight="bold", color=INK)
        if sub:
            ax.text(x + w / 2, y + h / 2 - 1.75, sub, ha="center", va="center", fontsize=10.5, color=QUIET)

    def arrow(a, b, color=INK, style="-|>", dash="-"):
        ax.annotate("", b, a, arrowprops={"arrowstyle": style, "color": color, "lw": 1.7,
                                          "linestyle": dash, "shrinkA": 0, "shrinkB": 0,
                                          "mutation_scale": 14})

    def label(x, y, text, color=QUIET, ha="center"):
        ax.text(x, y, text, ha=ha, va="center", fontsize=10.5, color=color)

    ax.add_patch(FancyBboxPatch((38, 1), 61, 32, boxstyle="round,pad=0,rounding_size=1",
                                fc="#f5f7f6", ec="#9aa19d", lw=1.2))
    ax.text(40, 30.6, "Downloader (one process)", fontsize=12, weight="bold", color=INK, va="center")

    box(38, 39, 24, 7, "Tracker", "list of peers and hashes", ORANGE)
    rows = [(21, "1"), (12.7, "2"), (2.4, "p")]
    for y, n in rows:
        box(1, y, 20, 7, f"Peer {n}", "one upload limit", BLUE)
        box(41, y, 22, 7, f"Worker {n}", "fetch, check, write", BLUE)
        arrow((21, y + 3.5), (41, y + 3.5), BLUE)
    for x in (11, 52):
        label(x, 11.4, "...", INK)
    label(29.5, 26.4, "chunks over TCP", BLUE)

    box(78, 18, 19, 9.5, "Scheduler", "queue + one lock", AQUA)
    box(78, 3, 19, 8, "Output file", "full size at start")
    for y, _ in rows:
        arrow((63, y + 4.6), (78, 22.7), AQUA, "<|-|>")
        arrow((63, y + 2.2), (78, 7), "#7c8581")
    label(87.5, 29.8, "take / give back", AQUA)
    label(87.5, 13.4, "own byte range, no lock")

    arrow((11, 28), (38, 42.5), ORANGE, dash="--")
    label(21, 38.6, "announce every 2 s", ORANGE, "right")
    arrow((56, 33), (56, 39), ORANGE, "<|-|>", "--")
    label(58, 36, "find peers", ORANGE, "left")
    fig.subplots_adjust(0, 0, 1, 1)
    fig.savefig(os.path.join(ROOT, "charts", "design.png"), dpi=200, facecolor="white")


if __name__ == "__main__":
    main()
