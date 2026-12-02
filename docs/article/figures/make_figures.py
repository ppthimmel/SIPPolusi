"""Regenerate the article's data figures from the results committed in this repository.

Run from any directory:  python docs/article/figures/make_figures.py
Needs numpy and matplotlib. Writes route_tradeoff.pdf next to this file.
"""
from __future__ import annotations

import gzip
import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCENARIOS = ROOT / "docs/experiments/TI-AI-11/morl-comparison/scenarios.jsonl.gz"

INK = "#0b0b0b"
MUTED = "#52514e"
GRID = "#d9d8d3"
DEPLOYED = "#2a78d6"
ORANGE = "#eb6834"
AQUA = "#1baf7a"

plt.rcParams.update({
    "font.family": "STIXGeneral",
    "mathtext.fontset": "stix",
    "font.size": 8,
    "axes.labelsize": 8,
    "axes.titlesize": 8.5,
    "xtick.labelsize": 7.5,
    "ytick.labelsize": 7.5,
    "legend.fontsize": 7.5,
    "pdf.fonttype": 42,
    "axes.edgecolor": MUTED,
    "axes.labelcolor": INK,
    "xtick.color": MUTED,
    "ytick.color": INK,
    "axes.linewidth": 0.6,
})


def route_curves(rows, method):
    """Mean paired % change of (time, exposure) against the fastest route, per preference."""
    groups = defaultdict(list)
    for row in rows:
        route = row["optimal"] if method == "optimal" else row["methods"][method]["route"]
        if route and route.get("reached"):
            fastest = row["fastest"]
            groups[round(row["alpha"], 1)].append((100 * (route["time_s"] / fastest["time_s"] - 1),
                                                   100 * (route["exposure"] / fastest["exposure"] - 1)))
    alphas = sorted(groups)
    return alphas, np.array([np.mean(groups[a], axis=0) for a in alphas])


def wrong_way(alphas, values, rises, floor=0.01):
    """Parts of a curve that break its expected trend by at least `floor` percentage points.

    A larger alpha puts less weight on clean air, so exposure should rise with alpha and added time should fall.
    A point breaks the trend when exposure is lower at some larger alpha, or time is lower at some smaller alpha.
    """
    grid = np.linspace(0, 1, 1001)
    line = np.interp(grid, alphas, values)
    best = np.minimum.accumulate(line[::-1])[::-1] if rises else np.minimum.accumulate(line)
    excess = line - best
    inside = excess > 1e-6
    edges = np.flatnonzero(np.diff(np.r_[0, inside.astype(int), 0]))
    return [(grid[i:j], line[i:j]) for i, j in zip(edges[::2], edges[1::2]) if excess[i:j].max() >= floor]


def route_tradeoff():
    with gzip.open(SCENARIOS, "rt", encoding="utf-8") as handle:
        records = [json.loads(line) for line in handle]
    series = [
        ("optimal", "Exact optimum", INK, "s", "--"),
        ("regret_prior", "Regret prior (untrained)", AQUA, "^", "-"),
        ("scalarized", "Preference-conditioned policy", DEPLOYED, "o", "-"),
        ("fixed_preference_set", "Fixed-preference set", ORANGE, "D", "-"),
    ]
    # One row: each measure for IDW and then perturbed fields; every panel is drawn against the preference alpha.
    panels = [("Exposure change (%)", 1, "real", "IDW fields"),
              ("Exposure change (%)", 1, "perturbed", "Perturbed fields"),
              ("Added travel time (%)", 0, "real", "IDW fields"),
              ("Added travel time (%)", 0, "perturbed", "Perturbed fields")]
    fig, axes = plt.subplots(1, 4, figsize=(7.16, 2.2), sharex=True)
    for letter, ax, (measure, index, fields, field_name) in zip("abcd", axes, panels):
        rows = [r for r in records if r["stratum"] == "trained-range" and r["fields"] == fields]
        ax.axhline(0, color=MUTED, lw=0.6, zorder=1)
        values = []
        for method, label, color, marker, style in series:
            alphas, curve = route_curves(rows, method)
            values.extend(curve[:, index])
            if method == "fixed_preference_set":
                for grid, line in wrong_way(alphas, curve[:, index], rises=index == 1):
                    ax.fill_between(grid, 0, line, color=color, alpha=0.25, lw=0, zorder=1.5)
            exact = method == "optimal"  # on top, so the learned curves do not hide it
            ax.plot(alphas, curve[:, index], color=color, ls=style, lw=1.4 if exact else 1.2, marker=marker,
                    ms=2.4 if exact else 3.1, mec="white", mew=0.35, label=label, zorder=4 if exact else 3)
        ax.margins(x=0.04, y=0.1)
        ax.set_xticks([0, 0.25, 0.5, 0.75, 1], ["0", "0.25", "0.5", "0.75", "1"])
        ax.yaxis.set_major_locator(plt.MaxNLocator(5, steps=[1, 2, 2.5, 5, 10]))
        low, high = (f"{v:.1f}".replace("-0.0", "0.0").replace("-", "\u2212") for v in (min(values), max(values)))
        ax.set_title(f"({letter}) {measure}\n{field_name}: {low} to {high}%", loc="left", color=INK, fontsize=8)
        ax.grid(color=GRID, lw=0.4)
        ax.set_axisbelow(True)
        ax.tick_params(length=2, width=0.5, colors=MUTED, labelsize=7)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    handles, labels = axes[0].get_legend_handles_labels()
    handles.append(plt.Rectangle((0, 0), 1, 1, color=ORANGE, alpha=0.25, lw=0))
    labels.append("Against expected trend")
    fig.legend(handles, labels, loc="lower center", ncol=5, frameon=False, handlelength=2.1, columnspacing=1.1,
               borderaxespad=0.1)
    fig.text(0.5, 0.1, r"Preference $\alpha$ (0 = cleanest, 1 = fastest)", ha="center", va="bottom", fontsize=8,
             color=INK)
    fig.tight_layout(rect=(0, 0.155, 1, 1), w_pad=0.9, pad=0.3)
    fig.savefig(HERE / "route_tradeoff.pdf")
    plt.close(fig)


if __name__ == "__main__":
    route_tradeoff()
