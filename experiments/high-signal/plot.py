"""Render the stock convergence measurements against the frozen gates."""

import argparse
import json
from pathlib import Path

from matplotlib import pyplot as plt
from matplotlib.ticker import ScalarFormatter


def ratio(edge):
    return max(edge[0] / .3, edge[1] / .0004)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("output", type=Path, help="output prefix without extension")
    args = parser.parse_args()
    rows = json.loads(args.summary.read_text())["rows"]
    fig, ax = plt.subplots(figsize=(7.5, 3.9), layout="constrained")
    seen = set()
    for position, row in enumerate(rows):
        initial_edges = [(key, row[key]) for key in ("initial_cell", "initial_cutoff") if key in row]
        source, top = max(initial_edges, key=lambda pair: ratio(pair[1]))
        kind = "Cell-limited at intake" if source == "initial_cell" else "Cutoff-limited at intake"
        color = "#bf4c2f" if source == "initial_cell" else "#905b9a"
        ax.scatter(position-.12, ratio(top), c=color, marker="s", label=kind if kind not in seen else None, zorder=3)
        seen.add(kind)
        final = [ratio(edge) for key, edge in row["after"].items() if key.startswith("final")]
        if final:
            label = "After directional refinement"
            ax.plot([position-.12, position+.12], [ratio(top), max(final)], color="#8a9aa5", lw=1, zorder=2)
            ax.scatter(position+.12, max(final), c="#176b70", marker="o",
                       label=label if label not in seen else None, zorder=3)
            seen.add(label)
    ax.axhline(1, color="#232e3a", lw=1, ls="--", label="Numerical gate")
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(ScalarFormatter())
    ax.set_xticks(range(len(rows)), [row["element"] for row in rows])
    ax.set_ylabel("Largest observed drift / applicable gate")
    ax.set_xlabel("Element varied in the stock ONCVPSP panel")
    ax.set_title("Consumer-side screening of molecular deformation", loc="left", fontsize=11)
    ax.grid(axis="y", alpha=.21, zorder=0)
    ax.legend(frameon=False, fontsize=8)
    for extension in ("pdf", "png"):
        fig.savefig(args.output.with_suffix("." + extension), dpi=200)


if __name__ == "__main__":
    main()
