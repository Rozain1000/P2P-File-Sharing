"""Turns results/*.csv into results/tables.md and charts/*.png.

    python -m bench.plots
"""
import csv
import json
import os
import statistics as st

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator

from .common import ROOT

RES, OUT = os.path.join(ROOT, "results"), os.path.join(ROOT, "charts")
BLUE, ORANGE, AQUA, INK, QUIET, GRID, IDEAL = (
    "#257de0", "#f47230", "#00b894", "#191919", "#5f6663", "#e4e7e4", "#9aa19d")
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 12, "axes.edgecolor": IDEAL,
    "axes.labelcolor": QUIET, "xtick.color": QUIET, "ytick.color": QUIET,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "axes.axisbelow": True, "axes.titlesize": 14,
    "axes.titlelocation": "left", "axes.titleweight": "bold", "axes.titlecolor": INK,
    "axes.titlepad": 14, "lines.linewidth": 2, "lines.markersize": 8, "savefig.dpi": 200})


def read(name):
    with open(os.path.join(RES, name)) as f:
        return list(csv.DictReader(f))


def scaling_table(name):
    """Median time per p, then S, E and the Karp-Flatt metric e."""
    groups = {}
    for r in read(name):
        groups.setdefault(r["p"], []).append(r)
    med = lambda p, col: st.median(float(r[col]) for r in groups[p])
    t_serial = med("serial", "seconds")
    mb = float(next(iter(groups.values()))[0]["mb"])
    rows = []
    for p in sorted(int(k) for k in groups if k != "serial"):
        t = med(str(p), "seconds")
        times = [float(r["seconds"]) for r in groups[str(p)]]
        s = t_serial / t
        rows.append({"p": p, "T": t, "S": s, "E": s / p,
                     "e": None if p == 1 else (1 / s - 1 / p) / (1 - 1 / p),
                     "rate": mb / t, "cpu": 100 * med(str(p), "cpu_seconds") / t,
                     "busy": med(str(p), "machine_busy_pct"),
                     "spread": 100 * (max(times) - min(times)) / t})
    return t_serial, rows


def knee(rows):
    """Peak of S x E: the last point where more speedup is worth the lost efficiency."""
    return max(rows, key=lambda r: r["S"] * r["E"])["p"]


def md_scaling(title, t_serial, rows):
    out = [f"### {title}", "", f"Serial baseline: {t_serial:.3f} s. Knee (peak of S x E): p = {knee(rows)}", "",
           "| p | T_p (s) | Throughput (MB/s) | Speedup S | Efficiency E | Karp-Flatt e | S x E | Downloader CPU % | Machine busy % | Spread % |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        e = "-" if r["e"] is None else f"{r['e']:.4f}"
        out.append(f"| {r['p']} | {r['T']:.3f} | {r['rate']:.1f} | {r['S']:.2f} | {r['E']:.3f} | {e} | "
                   f"{r['S'] * r['E']:.2f} | {r['cpu']:.0f} | {r['busy']:.0f} | {r['spread']:.1f} |")
    return out + [""]


def log_axis(axis, ticks):
    axis.set_major_locator(FixedLocator(ticks))
    axis.set_minor_locator(NullLocator())
    axis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))


def finish(fig, name):
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, name), facecolor="white")
    plt.close(fig)


def speedup_chart(lim, unl):
    fig, ax = plt.subplots(figsize=(8, 5))
    ps = [r["p"] for r in lim]
    ax.plot(ps, ps, "--", color=IDEAL, lw=1.5)
    ax.plot(ps, [r["S"] for r in lim], "-o", color=BLUE)
    ax.plot([r["p"] for r in unl], [r["S"] for r in unl], "-s", color=ORANGE)
    ax.set_xscale("log", base=2)
    ax.set_yscale("log", base=2)
    log_axis(ax.xaxis, ps)
    log_axis(ax.yaxis, ps)
    ax.set(xlabel="Number of peers p (log scale)", ylabel="Speedup S (log scale)",
           title="Speedup against number of peers")
    ax.annotate("ideal S = p", (ps[-2], ps[-2]), (-12, 8), textcoords="offset points",
                color=QUIET, ha="right")
    k = next(r for r in lim if r["p"] == knee(lim))
    ax.annotate(f"knee, p = {k['p']}", (k["p"], k["S"]), (4, -34), textcoords="offset points",
                color=INK, ha="left", arrowprops={"arrowstyle": "-", "color": IDEAL})
    k = next(r for r in unl if r["p"] == knee(unl))
    ax.annotate(f"knee, p = {k['p']}", (k["p"], k["S"]), (0, -40), textcoords="offset points",
                color=INK, ha="center", arrowprops={"arrowstyle": "-", "color": IDEAL})
    ax.legend(handles=[ax.lines[1], ax.lines[2]],
              labels=["peers limited to 10 MB/s each", "no limit (CPU bound)"],
              frameon=False, loc="upper left")
    finish(fig, "speedup.png")


def efficiency_chart(lim, unl):
    fig, ax = plt.subplots(figsize=(8, 5))
    ps = [r["p"] for r in lim]
    ax.axhline(1, ls="--", color=IDEAL, lw=1.5)
    ax.plot(ps, [r["E"] for r in lim], "-o", color=BLUE, label="peers limited to 10 MB/s each")
    ax.plot([r["p"] for r in unl], [r["E"] for r in unl], "-s", color=ORANGE, label="no limit (CPU bound)")
    ax.set_xscale("log", base=2)
    log_axis(ax.xaxis, ps)
    ax.set_ylim(0, 1.12)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0%}"))
    ax.set(xlabel="Number of peers p (log scale)", ylabel="Efficiency E = S / p",
           title="Efficiency against number of peers")
    for r in lim[-3:]:
        ax.annotate(f"{r['E']:.0%}", (r["p"], r["E"]), (-8, -20), textcoords="offset points",
                    ha="right", color=INK)
    for r in unl[1:]:
        ax.annotate(f"{r['E']:.0%}", (r["p"], r["E"]), (-8, -20), textcoords="offset points",
                    ha="right", color=INK)
    ax.set_title(ax.get_title(loc="left"), pad=38)
    ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(-.01, 1), ncol=2)
    finish(fig, "efficiency.png")


def scaling_chart(lim, unl):
    """Speedup and efficiency side by side, for the report."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(12.6, 4.9))
    ps = [r["p"] for r in lim]
    pu = [r["p"] for r in unl]
    a.plot(ps, ps, "--", color=IDEAL, lw=1.5)
    b.axhline(1, ls="--", color=IDEAL, lw=1.5)
    for ax, key in ((a, "S"), (b, "E")):
        blue, = ax.plot(ps, [r[key] for r in lim], "-o", color=BLUE)
        orange, = ax.plot(pu, [r[key] for r in unl], "-s", color=ORANGE)
        ax.set_xscale("log", base=2)
        log_axis(ax.xaxis, ps)
        ax.set_xlabel("Number of peers p (log scale)")
    a.set_yscale("log", base=2)
    log_axis(a.yaxis, ps)
    a.set(ylabel="Speedup S (log scale)", title="Speedup")
    a.annotate("ideal S = p", (ps[-2], ps[-2]), (-12, 8), textcoords="offset points", color=QUIET, ha="right")
    line = {"arrowstyle": "-", "color": IDEAL}
    for rows, off, ha in ((lim, (4, -38), "left"), (unl, (0, -42), "center")):
        k = next(r for r in rows if r["p"] == knee(rows))
        a.annotate(f"knee, p = {k['p']}", (k["p"], k["S"]), off, textcoords="offset points",
                   color=INK, ha=ha, arrowprops=line)
    b.set_ylim(0, 1.12)
    b.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0%}"))
    b.set(ylabel="Efficiency E = S / p", title="Efficiency")
    for r in lim[-3:] + unl[1:]:
        b.annotate(f"{r['E']:.0%}", (r["p"], r["E"]), (-8, -20), textcoords="offset points", ha="right", color=INK)
    fig.legend([blue, orange], ["peers limited to 10 MB/s each", "no upload limit (CPU bound)"],
               loc="lower center", ncol=2, frameon=False)
    fig.tight_layout(rect=(0, .07, 1, 1), w_pad=3)
    fig.savefig(os.path.join(OUT, "scaling.png"), facecolor="white")
    plt.close(fig)


def chunk_chart():
    groups = {}
    for r in read("chunk_size.csv"):
        groups.setdefault(int(r["chunk_kb"]), []).append(r)
    kb = sorted(groups)
    t = [st.median(float(r["seconds"]) for r in groups[k]) for k in kb]
    n = [int(groups[k][0]["chunks"]) for k in kb]
    cpu = [st.median(float(r["cpu_seconds"]) for r in groups[k]) for k in kb]
    fig, ax = plt.subplots(figsize=(9, 3.4))
    ax.bar(range(len(kb)), t, width=.55, color=BLUE)
    for i, v in enumerate(t):
        ax.annotate(f"{v:.2f} s", (i, v), (0, 6), textcoords="offset points", ha="center", color=INK)
    names = [f"{k} KiB" if k < 1024 else f"{k // 1024} MiB" for k in kb]
    ax.set_xticks(range(len(kb)), [f"{a}\n{b} chunks" for a, b in zip(names, n)])
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, max(t) * 1.18)
    ax.set(ylabel="Download time (s)", title="Effect of chunk size, 8 peers")
    finish(fig, "chunk_size.png")
    out = ["### Chunk size (p = 8)", "", "| Chunk | Chunks | T (s) | Downloader CPU (s) |", "|---|---|---|---|"]
    return out + [f"| {a} | {b} | {c:.3f} | {d:.2f} |" for a, b, c, d in zip(names, n, t, cpu)] + [""]


def policy_table():
    out = ["### Fixed split against shared queue (4 peers, peer 4 is four times slower)", "",
           "| Policy | T (s) | Imbalance T_max / T_avg | Chunks per peer |", "|---|---|---|---|"]
    rows = read("policy.csv")
    for pol in ("static", "dynamic"):
        g = [r for r in rows if r["policy"] == pol]
        out.append(f"| {pol} | {st.median(float(r['seconds']) for r in g):.2f} | "
                   f"{st.median(float(r['imbalance']) for r in g):.2f} | {g[0]['chunks_per_peer']} |")
    return out + [""]


def dropout_table():
    out = ["### One of 4 peers fails a third of the way in", "",
           "| Fault | T (s) | Time to notice (ms) | Chunk re-fetched after (ms) | Chunks retried |", "|---|---|---|---|---|"]
    rows = read("dropout.csv")
    for kind in dict.fromkeys(r["fault"] for r in rows):
        g = [r for r in rows if r["fault"] == kind]
        med = lambda c: (f"{st.median(float(r[c]) for r in g if r[c]):.1f}"
                         if any(r[c] for r in g) else "-")
        out.append(f"| {kind} | {st.median(float(r['seconds']) for r in g):.2f} | {med('detect_ms')} | "
                   f"{med('refetch_ms')} | {med('chunks_retried')} |")
    return out + [""]


def timeline_chart():
    rows = read("timeline.csv")
    done = [(float(r["begun"]), float(r["t"]), int(r["bytes"]))
            for r in rows if r["event"] == "done"]
    end = max(t for _, t, _ in done)
    win = end / 40
    xs = [end * i / 400 for i in range(401)]
    ys = []
    for x in xs:                       # bytes moved inside a small moving window,
        a, b = max(0, x - win / 2), min(end, x + win / 2)
        got = sum(n * max(0, min(b, t1) - max(a, t0)) / (t1 - t0)   # each chunk
                  for t0, t1, n in done)      # spread evenly over its transfer
        ys.append(got / (b - a) / 1e6)
    fig, ax = plt.subplots(figsize=(9, 3.4))
    ax.plot(xs, ys, color=BLUE)
    top = max(ys) * 1.3
    # An added peer counts from when the downloader connects to it.
    joins = [float(r["t"]) for r in rows if r["event"] == "join"][2:]
    kill = [float(r["t"]) for r in rows if r["event"] == "kill" and float(r["t"]) < end]
    for t, text in [(t, "peer added") for t in joins] + [(t, "peer killed") for t in kill]:
        ax.axvline(t, color=IDEAL, lw=1.2, ls="--")
        kill_mark = text == "peer killed"     # its label goes low and to the left
        ax.annotate(text, (t, top * .3 if kill_mark else top), (-6 if kill_mark else 5, -14),
                    ha="right" if kill_mark else "left", textcoords="offset points", color=INK)
    ax.set_ylim(0, top)
    ax.set_xlim(0, end)
    ax.set(xlabel="Time since start (s)", ylabel="Total throughput (MB/s)",
           title="Throughput while peers join and one is killed")
    finish(fig, "timeline.png")


def main():
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(RES, "machine.json")) as f:
        info = json.load(f)
    lim_t, lim = scaling_table("scaling_limited.csv")
    unl_t, unl = scaling_table("scaling_unlimited.csv")
    speedup_chart(lim, unl)
    efficiency_chart(lim, unl)
    scaling_chart(lim, unl)
    timeline_chart()
    text = ["# Results", "", "Machine: " + ", ".join(f"{k} = {v}" for k, v in info.items()), ""]
    text += md_scaling("Peers limited to 10 MB/s each", lim_t, lim)
    text += md_scaling("No upload limit", unl_t, unl)
    text += chunk_chart() + policy_table() + dropout_table()
    with open(os.path.join(RES, "tables.md"), "w") as f:
        f.write("\n".join(text))
    print("\n".join(text))


if __name__ == "__main__":
    main()
