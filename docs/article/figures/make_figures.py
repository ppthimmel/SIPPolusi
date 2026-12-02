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


def route_tradeoff():
    with gzip.open(SCENARIOS, "rt", encoding="utf-8") as handle:
        records = [json.loads(line) for line in handle]
    series = [
        ("optimal", "Exact optimum", INK, "s", "--"),
        ("regret_prior", "Regret prior (untrained)", AQUA, "^", "-"),
        ("scalarized", "Preference-conditioned policy", DEPLOYED, "o", "-"),
        ("fixed_preference_set", "Fixed-preference set", ORANGE, "D", "-"),
    ]
    # One column per kind of field, one row per measure; every panel is drawn against the preference alpha.
    columns = [("real", "IDW fields"), ("perturbed", "perturbed fields")]
    measures = [(1, "Exposure change", "Exposure change (%)"),
                (0, "Added travel time", "Added time (%)")]
    fig, axes = plt.subplots(2, 2, figsize=(7.16, 3.0), sharex=True)
    for col, (fields, field_name) in enumerate(columns):
        rows = [r for r in records if r["stratum"] == "trained-range" and r["fields"] == fields]
        curves = {method: route_curves(rows, method) for method, *_ in series}
        for row, (index, measure, ylabel) in enumerate(measures):
            ax = axes[row, col]
            ax.axhline(0, color=MUTED, lw=0.6, zorder=1)
            for method, label, color, marker, style in series:
                alphas, curve = curves[method]
                exact = method == "optimal"  # on top, so the learned curves do not hide it
                ax.plot(alphas, curve[:, index], color=color, ls=style, lw=1.5 if exact else 1.3, marker=marker,
                        ms=2.9 if exact else 3.6, mec="white", mew=0.4, label=label, zorder=4 if exact else 3)
            ax.margins(x=0.03, y=0.12)
            ax.set_xticks(np.linspace(0, 1, 6))
            ax.yaxis.set_major_locator(plt.MaxNLocator(5))
            values = np.concatenate([curve[:, index] for _, curve in curves.values()])
            low, high = (f"{v:.1f}".replace("-0.0", "0.0").replace("-", "\u2212") for v in (values.min(), values.max()))
            ax.set_title(f"({'abcd'[2 * row + col]}) {measure}, {field_name} ({low} to {high}%)", loc="left", color=INK)
            if col == 0:
                ax.set_ylabel(ylabel)
            if row == 1:
                ax.set_xlabel(r"Preference $\alpha$ (0 = cleanest, 1 = fastest)")
            ax.grid(color=GRID, lw=0.4)
            ax.set_axisbelow(True)
            ax.tick_params(length=2, width=0.5, colors=MUTED)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
    fig.align_ylabels(axes[:, 0])
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=False, handlelength=2.4, columnspacing=1.4)
    fig.tight_layout(rect=(0, 0.065, 1, 1), w_pad=1.5, h_pad=0.9, pad=0.3)
    fig.savefig(HERE / "route_tradeoff.pdf")
    plt.close(fig)


if __name__ == "__main__":
    route_tradeoff()
