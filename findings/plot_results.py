#!/usr/bin/env python3
"""Charts every MSPC/timing/thread-count stat from mspc_results.csv for the
WorldgenD scientific-findings doc. Regenerate after adding a new experiment row:

    python3 findings/plot_results.py
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, to_hex

HERE = Path(__file__).parent
CSV_PATH = HERE / "mspc_results.csv"

# Reference palette (dataviz skill), light mode, fixed categorical order.
SURFACE = "#fcfcfb"
INK_PRIMARY = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
GRIDLINE = "#e1e0d9"
BASELINE = "#c3c2b7"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]  # blue, orange, aqua, yellow, magenta

plt.rcParams.update({
    "font.family": ["DejaVu Sans"],
    "text.color": INK_PRIMARY,
    "axes.edgecolor": BASELINE,
    "axes.labelcolor": INK_SECONDARY,
    "xtick.color": INK_MUTED,
    "ytick.color": INK_MUTED,
    "figure.facecolor": SURFACE,
    "axes.facecolor": SURFACE,
    "savefig.facecolor": SURFACE,
})


def load_rows():
    with CSV_PATH.open() as f:
        return list(csv.DictReader(f))


def plot_percentiles(rows, out_path, title="MSPC: how long one chunk takes to generate, across every experiment",
                      subtitle="Lower is better. Log scale — the gap from p99 to max is real, not a rounding artifact."):
    percentile_cols = [
        ("mspc_min", "min"),
        ("mspc_p1", "p1"),
        ("mspc_p25", "p25"),
        ("mspc_p50", "p50"),
        ("mspc_p75", "p75"),
        ("mspc_p99", "p99"),
        ("mspc_max", "max"),
    ]

    fig, ax = plt.subplots(figsize=(11, 6.5))
    n_series = len(rows)
    n_groups = len(percentile_cols)
    group_width = 0.8
    bar_width = group_width / n_series
    x = range(n_groups)

    for i, row in enumerate(rows):
        values = [float(row[col]) for col, _ in percentile_cols]
        offsets = [xi - group_width / 2 + bar_width * i + bar_width / 2 for xi in x]
        ax.bar(
            offsets, values, width=bar_width * 0.92,
            color=SERIES[i % len(SERIES)], label=row["label"], zorder=3,
        )

    ax.set_yscale("log")
    ax.set_ylabel("milliseconds per chunk (log scale)")
    ax.set_xticks(list(x))
    ax.set_xticklabels([label for _, label in percentile_cols])
    fig.suptitle(title, color=INK_PRIMARY, fontsize=14, y=0.99)
    ax.set_title(subtitle, color=INK_SECONDARY, fontsize=9.5, pad=12, loc="left")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    ax.legend(frameon=False, loc="upper left", fontsize=9, labelcolor=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_run_summary(rows, out_path):
    fig, (ax_time, ax_workers) = plt.subplots(1, 2, figsize=(11, 4.5))
    labels = [row["label"] for row in rows]
    colors = [SERIES[i % len(SERIES)] for i in range(len(rows))]

    total_s = [float(row["total_ms"]) / 1000.0 for row in rows]
    bars = ax_time.bar(labels, total_s, color=colors, zorder=3)
    ax_time.set_ylabel("total wall-clock time (s)")
    ax_time.set_title("Total time to fill the mosaic", fontsize=11, color=INK_PRIMARY)
    for bar, val in zip(bars, total_s):
        ax_time.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.0f}s",
                     ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    workers = [int(row["workers_actual"]) for row in rows]
    verified = [row["jcmd_verified"] != "no" for row in rows]
    bars2 = ax_workers.bar(labels, workers, color=colors, zorder=3)
    ax_workers.set_ylabel("worker threads actually used")
    ax_workers.set_title("Pool size actually used (jcmd-confirmed where noted)", fontsize=11, color=INK_PRIMARY)
    for bar, val, ok in zip(bars2, workers, verified):
        mark = "" if ok else " (unverified)"
        ax_workers.text(bar.get_x() + bar.get_width() / 2, val, f"{val}{mark}",
                         ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    for ax in (ax_time, ax_workers):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.spines["bottom"].set_color(BASELINE)
        ax.tick_params(axis="x", labelrotation=20, labelsize=8)
        for tick in ax.get_xticklabels():
            tick.set_ha("right")

    fig.suptitle(
        "Cutting workers 7 -> 4 cost nothing; the flag never moved the count above 7 to begin with",
        fontsize=11, color=INK_SECONDARY, y=1.03,
    )
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_gc_summary(rows, out_path, caption="Same 7 workers, same 16GB pretouched heap, same mosaic — only the collector changes"):
    fig, (ax_time, ax_p50) = plt.subplots(1, 2, figsize=(10, 4.5))
    labels = [row["label"] for row in rows]
    colors = [SERIES[i % len(SERIES)] for i in range(len(rows))]

    total_s = [float(row["total_ms"]) / 1000.0 for row in rows]
    bars = ax_time.bar(labels, total_s, color=colors, zorder=3)
    ax_time.set_ylabel("total wall-clock time (s)")
    ax_time.set_title("Total time to fill the mosaic", fontsize=11, color=INK_PRIMARY)
    for bar, val in zip(bars, total_s):
        ax_time.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.0f}s",
                     ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    p50 = [float(row["mspc_p50"]) for row in rows]
    bars2 = ax_p50.bar(labels, p50, color=colors, zorder=3)
    ax_p50.set_ylabel("MSPC median, p50 (ms/chunk)")
    ax_p50.set_title("Typical per-chunk latency", fontsize=11, color=INK_PRIMARY)
    for bar, val in zip(bars2, p50):
        ax_p50.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.1f}ms",
                    ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    for ax in (ax_time, ax_p50):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.spines["bottom"].set_color(BASELINE)
        ax.tick_params(axis="x", labelrotation=15, labelsize=8.5)
        for tick in ax.get_xticklabels():
            tick.set_ha("right")

    fig.suptitle(
        caption,
        fontsize=10.5, color=INK_SECONDARY, y=1.02,
    )
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_drag_race(rows, out_path, time_title="Total time to generate its own selection",
                    caption=("WorldgenD did 6400 chunks; Paper/Leaf variants did 6561 (Chunky's radius-640 square is inclusive of\n"
                              "the center chunk) — throughput panel normalizes for that, time panel does not")):
    fig, (ax_time, ax_cps) = plt.subplots(1, 2, figsize=(11, 4.5))
    labels = [row["label"] for row in rows]
    colors = [SERIES[i % len(SERIES)] for i in range(len(rows))]

    total_s = [float(row["total_ms"]) / 1000.0 for row in rows]
    bars = ax_time.bar(labels, total_s, color=colors, zorder=3)
    ax_time.set_ylabel("total wall-clock time (s)")
    ax_time.set_title(time_title, fontsize=11, color=INK_PRIMARY)
    for bar, val in zip(bars, total_s):
        ax_time.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.0f}s",
                     ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    cps = [float(row["chunks_per_sec"]) for row in rows]
    bars2 = ax_cps.bar(labels, cps, color=colors, zorder=3)
    ax_cps.set_ylabel("chunks/sec (normalized for chunk-count difference)")
    ax_cps.set_title("Throughput", fontsize=11, color=INK_PRIMARY)
    for bar, val in zip(bars2, cps):
        ax_cps.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.1f}",
                    ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    for ax in (ax_time, ax_cps):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.spines["bottom"].set_color(BASELINE)
        ax.tick_params(axis="x", labelrotation=15, labelsize=8.5)
        for tick in ax.get_xticklabels():
            tick.set_ha("right")

    fig.suptitle(caption, fontsize=9.5, color=INK_SECONDARY, y=1.05)
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_algorithm_progress(out_path):
    with (HERE / "algorithm_progress.csv").open() as f:
        progress_rows = list(csv.DictReader(f))

    # Sequential blue ramp (dataviz skill palette.md): light -> dark tracks
    # "worse -> better" here, since this is an ordered magnitude comparison
    # between implementations, not unrelated categories.
    ramp = ["#9ec5f4", "#2a78d6", "#104281"]

    fig, ax = plt.subplots(figsize=(8, 5.5))
    labels = [r["label"].replace("\\n", "\n") for r in progress_rows]
    values = [float(r["ms_per_chunk"]) for r in progress_rows]
    colors = ramp[: len(progress_rows)]

    bars = ax.bar(labels, values, color=colors, width=0.55, zorder=3)
    for bar, row in zip(bars, progress_rows):
        ax.text(
            bar.get_x() + bar.get_width() / 2, bar.get_height() + max(values) * 0.015,
            f"{row['ms_per_chunk']} ms\n({row['metric']})",
            ha="center", va="bottom", fontsize=9, color=INK_SECONDARY, linespacing=1.4,
        )

    ax.set_ylabel("typical time per chunk (ms) — lower is better")
    ax.set_ylim(0, max(values) * 1.28)
    fig.suptitle("MSPC has been going down as the fill algorithm improved", color=INK_PRIMARY, fontsize=13.5, y=0.985)
    ax.set_title(
        "Not an apples-to-apples metric across every bar — the first is a whole-run average\n"
        "(no per-chunk data existed yet); the mosaic bars are true MSPC medians. Still the\n"
        "right direction of travel: same box, same seed, same job, fewer ms per chunk.",
        color=INK_SECONDARY, fontsize=8.5, pad=10, loc="left",
    )
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_worker_scaling(by_config, out_path):
    groups = [
        ("Mosaic", by_config["mosaic_champion_fresh"], by_config["mosaic_7w"]),
        ("Orion v2", by_config["orion2_champion"], by_config["orion2_7w"]),
        ("Orion v2.1", by_config["orion2_1_4w_fresh"], by_config["orion2_1_7w"]),
    ]

    fig, ax = plt.subplots(figsize=(8, 5.5))
    group_width = 0.6
    bar_width = group_width / 2
    x = range(len(groups))

    for i, (name, row4, row7) in enumerate(groups):
        t4 = float(row4["total_ms"]) / 1000.0
        t7 = float(row7["total_ms"]) / 1000.0
        xi = x[i]
        b4 = ax.bar(xi - bar_width / 2, t4, width=bar_width * 0.92, color=SERIES[0], zorder=3,
                    label="4 workers" if i == 0 else None)
        b7 = ax.bar(xi + bar_width / 2, t7, width=bar_width * 0.92, color=SERIES[1], zorder=3,
                    label="7 workers" if i == 0 else None)
        for bar, val in ((b4, t4), (b7, t7)):
            ax.text(bar[0].get_x() + bar[0].get_width() / 2, val, f"{val:.0f}s",
                    ha="center", va="bottom", fontsize=9, color=INK_SECONDARY)
        pct = (t4 - t7) / t4 * 100
        ax.text(xi, max(t4, t7) * 1.12, f"{pct:+.1f}%", ha="center", va="bottom",
                fontsize=10.5, color=INK_PRIMARY, fontweight="bold")

    ax.set_ylabel("total wall-clock time (s)")
    ax.set_xticks(list(x))
    ax.set_xticklabels([name for name, _, _ in groups], fontsize=11)
    all_ms = [float(r["total_ms"]) for _, row4, row7 in groups for r in (row4, row7)]
    ax.set_ylim(0, max(all_ms) / 1000.0 * 1.25)
    fig.suptitle("Does adding cores (4->7 workers) actually help?", color=INK_PRIMARY, fontsize=14, y=0.99)
    ax.set_title(
        "The mosaic's ~3% is inside this box's own ~9% noise band (#17), matching #13's 'cutting\n"
        "workers costs nothing' finding. v2's 6.3% was the first real gain in this investigation —\n"
        "v2.1's 10.6% (#33) is bigger still, once its own scheduler stopped eating a third of a core.",
        color=INK_SECONDARY, fontsize=9, pad=12, loc="left",
    )
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    ax.legend(frameon=False, loc="upper right", fontsize=9.5, labelcolor=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0, 1, 0.87))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_cpu_breakdown(rows, out_path):
    fig, ax = plt.subplots(figsize=(8.5, 5.5))
    labels = [row["label"] for row in rows]
    issafe = [float(row["issafe_pct"]) for row in rows]
    polltask = [float(row["polltask_pct"]) for row in rows]
    other = [float(row["other_pct"]) for row in rows]

    y = range(len(rows))
    b1 = ax.barh(list(y), issafe, color=SERIES[1], zorder=3, label="isSafe() backlog rescan")
    b2 = ax.barh(list(y), polltask, left=issafe, color=SERIES[0], zorder=3, label="reflective pollTask()")
    left3 = [a + b for a, b in zip(issafe, polltask)]
    ax.barh(list(y), other, left=left3, color=BASELINE, zorder=3, label="everything else (real generation, GC, ...)")

    # Segments under 3% are visually near-zero already; an in-bar label there just overlaps.
    for i, (row, is_v, pt_v) in enumerate(zip(rows, issafe, polltask)):
        if is_v >= 3:
            ax.text(is_v / 2, i, f"{is_v:.1f}%", ha="center", va="center", fontsize=9, color="white", fontweight="bold")
        if pt_v >= 3:
            ax.text(is_v + pt_v / 2, i, f"{pt_v:.1f}%", ha="center", va="center", fontsize=9, color="white", fontweight="bold")
        if is_v < 3 and pt_v < 3:
            ax.text(is_v + pt_v + 1.5, i, f"{is_v + pt_v:.1f}%", ha="left", va="center", fontsize=9, color=INK_SECONDARY)
        ax.text(102, i, f"park={row['park_events']}", ha="left", va="center", fontsize=8.5, color=INK_MUTED)

    ax.set_xlim(0, 118)
    ax.set_yticks(list(y))
    ax.set_yticklabels(labels, fontsize=10)
    ax.set_xlabel("% of all CPU execution samples in the run")
    fig.suptitle("Poll-gating (#28/#29) went nowhere; the spatial index (#30) nearly erases both costs",
                 color=INK_PRIMARY, fontsize=12.5, y=1.0)
    ax.set_title(
        "#28/#29 only ever gated the smaller cost, so the loop stayed scan-bound either way. #30\n"
        "replaced the scan itself — main thread's CPU share drops from ~32% to ~1%.",
        color=INK_SECONDARY, fontsize=8.5, pad=10, loc="left",
    )
    ax.grid(axis="x", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=1, fontsize=8.5, labelcolor=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_scatter_order_comparison(by_config, out_path):
    configs = [
        ("4w, no scatter", "orion2_1_4w_fresh"),
        ("4w, scatter", "orion2_2_4w_scatter"),
        ("7w, no scatter", "orion2_1_7w"),
        ("7w, scatter", "orion2_2_7w_scatter"),
    ]
    labels = [c[0] for c in configs]
    rows = [by_config[c[1]] for c in configs]
    colors = [SERIES[1], SERIES[0], SERIES[1], SERIES[0]]

    fig, (ax_time, ax_p50) = plt.subplots(1, 2, figsize=(11, 4.8))

    total_s = [float(r["total_ms"]) / 1000.0 for r in rows]
    bars = ax_time.bar(labels, total_s, color=colors, zorder=3)
    ax_time.set_ylabel("total wall-clock time (s)")
    ax_time.set_title("Total time — mixed result", fontsize=11, color=INK_PRIMARY)
    for bar, val in zip(bars, total_s):
        ax_time.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.0f}s",
                     ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    p50 = [float(r["mspc_p50"]) for r in rows]
    bars2 = ax_p50.bar(labels, p50, color=colors, zorder=3)
    ax_p50.set_ylabel("MSPC median, p50 (ms/chunk)")
    ax_p50.set_title("Typical per-chunk latency — clear win", fontsize=11, color=INK_PRIMARY)
    for bar, val in zip(bars2, p50):
        ax_p50.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.0f}ms",
                    ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    for ax in (ax_time, ax_p50):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.spines["bottom"].set_color(BASELINE)
        ax.tick_params(axis="x", labelrotation=12, labelsize=9)

    fig.suptitle(
        "#35: scatter-ordered target list — cuts median latency ~45-51%, total time barely moves either way",
        fontsize=10.5, color=INK_SECONDARY, y=1.03,
    )
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_interleaved_comparison(rows, out_path):
    rounds = sorted(set(int(r["round"]) for r in rows))
    by_round_engine = {(int(r["round"]), r["engine"]): float(r["ms_per_chunk"]) for r in rows}
    engines = ["Orion v2.1", "Paper"]
    colors = {"Orion v2.1": SERIES[0], "Paper": SERIES[1]}

    fig, ax = plt.subplots(figsize=(8.5, 5.5))
    group_width = 0.6
    bar_width = group_width / len(engines)
    x = range(len(rounds))

    for i, engine in enumerate(engines):
        values = [by_round_engine[(rnd, engine)] for rnd in rounds]
        offsets = [xi - group_width / 2 + bar_width * i + bar_width / 2 for xi in x]
        bars = ax.bar(offsets, values, width=bar_width * 0.92, color=colors[engine], zorder=3, label=engine)
        for bar, val in zip(bars, values):
            ax.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.2f}",
                    ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)

    ax.set_ylabel("ms/chunk (lower is better)")
    ax.set_ylim(0, max(by_round_engine.values()) * 1.2)
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"Round {r}" for r in rounds])
    fig.suptitle("#32: interleaved rerun — v2.1 vs Paper, alternating A,B,A,B,A,B",
                 color=INK_PRIMARY, fontsize=13, y=0.99)
    ax.set_title(
        "v2.1 wins round 1 by a real margin; rounds 2-3 are statistical ties (<0.4% apart).\n"
        "Averaged: v2.1 23.45ms vs Paper 24.02ms — a 2.4% gap, deep inside the ~9% noise band (#17).",
        color=INK_SECONDARY, fontsize=9, pad=12, loc="left",
    )
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    ax.legend(frameon=False, loc="upper right", fontsize=9.5, labelcolor=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0, 1, 0.87))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion_concurrency_trace(out_path):
    with (HERE / "orion_concurrency_trace.csv").open() as f:
        rows = list(csv.DictReader(f))

    x = [int(r["chunk_index"]) for r in rows]
    y = [float(r["latency_ms"]) for r in rows]

    fig, ax = plt.subplots(figsize=(11, 5))
    ax.plot(x, y, color=SERIES[0], linewidth=1.1, zorder=3)
    ax.set_yscale("log")
    ax.set_xlabel("chunk index (submission order, row-major across a 16x16 region)")
    ax.set_ylabel("per-chunk latency (ms, log scale)")
    fig.suptitle(
        "Where the CPU curve actually came from: Orion's own scheduler never exceeded 1 in flight",
        color=INK_PRIMARY, fontsize=13, y=0.99,
    )
    ax.set_title(
        "Every telemetry sample this whole run reads inFlight=1 — the declining latency is vanilla's own\n"
        "per-chunk neighbor fan-out shrinking as later requests find their radius-8 halo already resident,\n"
        "not Orion's area-lock scheduler doing anything.",
        color=INK_SECONDARY, fontsize=8.5, pad=10, loc="left",
    )
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    fig.tight_layout(rect=(0, 0, 1, 0.86))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_cpu_traces(out_path):
    runs = [
        ("orion2_1_cpu_trace.csv", "Orion v2.1", SERIES[0]),
        ("orion2_2_cpu_trace.csv", "Orion v2.2", SERIES[1]),
        ("orion3_cpu_trace.csv", "Orion v3 (patched)", SERIES[2]),
    ]

    fig, axes = plt.subplots(3, 1, figsize=(11, 9), sharex=True, sharey=True)
    for ax, (fname, label, color) in zip(axes, runs):
        with (HERE / fname).open() as f:
            rows = list(csv.DictReader(f))
        x = [float(r["t_seconds"]) for r in rows]
        y = [float(r["cpu_pct"]) for r in rows]
        ax.plot(x, y, color=color, linewidth=1.0, zorder=3)
        ax.axhline(700, color=BASELINE, linewidth=0.8, linestyle="--", zorder=2)
        ax.set_ylabel("java process CPU%")
        ax.set_title(label, color=INK_SECONDARY, fontsize=10, loc="left", pad=4)
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.spines["bottom"].set_color(BASELINE)

    axes[-1].set_xlabel("wall-clock seconds since launch")
    fig.suptitle(
        "CPU usage over time: Orion v2.1 vs v2.2 vs v3, champion config (7 workers, 8 cores, tile 5)",
        color=INK_PRIMARY, fontsize=13, y=0.995,
    )
    fig.text(
        0.01, 0.965,
        "Per-process %CPU from /proc/<pid>/stat, sampled at 2Hz (benching.md SOP, #51). "
        "Dashed line = 700% (all 7 workers pegged). Tail-off is JVM exit, not workload.",
        color=INK_SECONDARY, fontsize=8.5,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_emspc_integration_progress(out_path):
    with (HERE / "leaderboard_entries.csv").open() as f:
        board_rows = list(csv.DictReader(f))

    def emspc(row):
        return float(row["total_ms"]) / float(row["chunks"])

    def finding_num(row):
        return int(row["finding"].lstrip("#"))

    # Our own arc: one bar per scheduler generation, favoring each one's
    # latest result. Ties on finding number break to whichever row comes
    # later in the file (later within the same finding write-up).
    # "Orion v3" and "Orion v3 (patched)" are the same scheduler in two
    # spellings across findings — only the patched build ever completes.
    stages = [
        ("Mosaic", ["Mosaic"]),
        ("Orion v1", ["Orion v1"]),
        ("Orion v2", ["Orion v2"]),
        ("Orion v2.1", ["Orion v2.1"]),
        ("Orion v2.2", ["Orion v2.2"]),
        ("Orion v3 (patched)", ["Orion v3", "Orion v3 (patched)"]),
        ("Orion v4", ["Orion v4"]),
        ("Orion v5", ["Orion v5"]),
        ("Orion v5.1", ["Orion v5.1"]),
        ("Orion v5.2", ["Orion v5.2"]),
        ("Orion v5.3", ["Orion v5.3"]),
        ("Orion v5.4", ["Orion v5.4"]),
        ("Orion v5.5", ["Orion v5.5"]),
    ]
    progress = []
    for label, engine_names in stages:
        candidates = [(i, r) for i, r in enumerate(board_rows) if r["engine"] in engine_names and r["chunks"] == "6400"]
        idx, latest = max(candidates, key=lambda ir: (finding_num(ir[1]), ir[0]))
        progress.append((label, emspc(latest), finding_num(latest)))

    # Real servers: each one's single best (lowest) eMSPC on record, any run.
    servers = []
    for name in ["Paper", "Leaf"]:
        candidates = [r for r in board_rows if r["engine"] == name]
        best = min(candidates, key=emspc)
        servers.append((name, emspc(best), finding_num(best), int(best["chunks"])))

    # Ordinal blue ramp (dataviz skill palette.md): our own progression is
    # genuinely ordered (older -> newer integration).
    ramp = [
        to_hex(c) for c in
        LinearSegmentedColormap.from_list("ordinal", ["#d5e7fa", "#1455a4"])(np.linspace(0, 1, len(progress)))
    ]
    server_colors = [SERIES[1], SERIES[2]]  # categorical slots (orange, aqua) = Paper, Leaf

    labels = [s for s, _, _ in progress] + [f"{s}\n(best result)" for s, _, _, c in servers]
    values = [v for _, v, _ in progress] + [v for _, v, _, _ in servers]
    findings = [f for _, _, f in progress] + [f for _, _, f, _ in servers]
    colors = ramp + server_colors

    fig, ax = plt.subplots(figsize=(14, 6))
    x = list(range(len(labels)))
    bars = ax.bar(x, values, color=colors, width=0.6, zorder=3)
    ax.axvline(len(progress) - 0.5, color=BASELINE, linewidth=1, linestyle=":", zorder=2)

    for bar, val, fnum in zip(bars, values, findings):
        ax.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.1f}\n#{fnum}",
                 ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY, linespacing=1.3)

    ax.set_ylabel("effective MSPC (total_ms / chunks, ms/chunk) — lower is better")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5, rotation=22, ha="right")
    ax.set_ylim(0, max(values) * 1.22)

    fig.suptitle(
        f"eMSPC has fallen {(1 - progress[-1][1] / progress[0][1]) * 100:.0f}% since the mosaic — {progress[-1][0]} is the newest measured stage",
        color=INK_PRIMARY, fontsize=13, y=0.96,
    )
    ax.set_title(
        "Each WorldgenD bar is that scheduler's latest champion-scale (6400-chunk) result (finding # labeled);\n"
        "Paper/Leaf bars are each server's single best result on record — both from #19's larger 58081-chunk\n"
        "sustained run, not the same scale as the WorldgenD bars. This box's own run-to-run noise is ~9% (#16/#17).",
        color=INK_SECONDARY, fontsize=8.5, pad=10, loc="left",
    )
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)

    legend_handles = [
        plt.Rectangle((0, 0), 1, 1, color=ramp[-1], label="WorldgenD (own schedulers, oldest -> newest)"),
        plt.Rectangle((0, 0), 1, 1, color=server_colors[0], label="Paper (best result on record)"),
        plt.Rectangle((0, 0), 1, 1, color=server_colors[1], label="Leaf (best result on record)"),
    ]
    ax.legend(handles=legend_handles, frameon=False, loc="upper right", fontsize=9, labelcolor=INK_SECONDARY)

    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_orion_v4_arc(orion_rows_by_config, out_path):
    # Orion v4's own arc (#59-#61): baseline -> structure-gen fix -> DFC attempts,
    # each bar one specific champion-scale run, in the order they actually happened.
    stages = [
        ("orion3 baseline\n(no patches)", "orion4_59_baseline_no_patches", "#59"),
        ("orion4\n(structure fix only)", "orion4_59_structure_patch_only", "#59"),
        ("orion4 + DFC\n(hashmap cache)", "orion4_59_with_dfc", "#59"),
        ("orion4 + DFC\n(field cache,\nbespoke classes)", "orion4_60_dfc_field_cache", "#60"),
        ("orion4 + DFC\n(interpreter,\nrun 1)", "orion4_61_dfc_interpreted", "#61"),
        ("orion4 + DFC\n(interpreter,\nrun 2)", "orion4_61_dfc_interpreted_run2", "#61"),
    ]
    labels = [s[0] for s in stages]
    rows = [orion_rows_by_config[s[1]] for s in stages]
    findings = [s[2] for s in stages]
    values = [float(r["total_ms"]) / float(r["chunks"]) for r in rows]

    baseline_emspc = values[1]  # orion4, structure fix only, DFC off — what DFC is measured against

    # Regression bars in warm reds, the fixed/replicated bars back in the ordinal
    # blue ramp #61's own text calls "parity" — color itself tells the arc's shape.
    colors = [BASELINE, SERIES[2], "#c0392b", "#e0685a", SERIES[0], "#5598e7"]

    fig, ax = plt.subplots(figsize=(11, 6))
    x = list(range(len(labels)))
    bars = ax.bar(x, values, color=colors, width=0.62, zorder=3)
    ax.axhline(baseline_emspc, color=INK_MUTED, linewidth=1, linestyle="--", zorder=2)
    ax.text(len(labels) - 0.4, baseline_emspc, f"orion4-no-DFC: {baseline_emspc:.2f}",
            ha="right", va="bottom", fontsize=8.5, color=INK_MUTED)

    for bar, val, fnum in zip(bars, values, findings):
        pct = (val / baseline_emspc - 1) * 100
        pct_label = f"{pct:+.1f}%" if bar is not bars[1] else "baseline"
        ax.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.2f}\n{pct_label}\n{fnum}",
                ha="center", va="bottom", fontsize=8, color=INK_SECONDARY, linespacing=1.35)

    ax.set_ylabel("effective MSPC (total_ms / chunks, ms/chunk) — lower is better")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5)
    ax.set_ylim(0, max(values) * 1.28)

    fig.suptitle(
        "Orion v4's DFC arc: two regressions, then a fix that lands at parity",
        color=INK_PRIMARY, fontsize=13, y=0.97,
    )
    ax.set_title(
        "All champion scale (9216 chunks, 16GB pretouched, ParallelGC, 7 workers), origin-centered. Percentages are\n"
        "vs orion4 with the structure-gen fix alone (DFC off) — the dashed line. Both interpreter runs land inside\n"
        "this box's own ~9% run-to-run noise band (#16/#17): parity, not a confirmed win.",
        color=INK_SECONDARY, fontsize=8.5, pad=10, loc="left",
    )
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)

    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_orion_v5(orion_rows_by_config, out_path):
    # #62: interleaved champion A/B (v4, v5, v4, v5) on the left, one CPU trace per engine on the right.
    runs = [
        ("orion4\nrun 1", "orion5_62_v4_control_r1", SERIES[1]),
        ("orion5\nrun 1", "orion5_62_v5_r1", SERIES[2]),
        ("orion4\nrun 2", "orion5_62_v4_control_r2", SERIES[1]),
        ("orion5\nrun 2", "orion5_62_v5_r2", SERIES[2]),
    ]
    values = [float(orion_rows_by_config[c]["total_ms"]) / float(orion_rows_by_config[c]["chunks"]) for _, c, _ in runs]
    v4_mean = (values[0] + values[2]) / 2

    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 5.6), gridspec_kw={"width_ratios": [1, 1.6]})
    x = list(range(len(runs)))
    bars = left.bar(x, values, color=[r[2] for r in runs], width=0.62, zorder=3)
    for bar, val in zip(bars, values):
        left.text(bar.get_x() + bar.get_width() / 2, val, f"{val:.2f}\n{(val / v4_mean - 1) * 100:+.1f}%",
                  ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)
    left.set_xticks(x)
    left.set_xticklabels([r[0] for r in runs], fontsize=9)
    left.set_ylabel("effective MSPC (total_ms / chunks) — lower is better")
    left.set_ylim(0, max(values) * 1.25)
    left.set_title("Interleaved champion runs, % vs orion4 mean", color=INK_SECONDARY, fontsize=9.5, loc="left")

    for fname, label, color in [("orion4_62_cpu_trace.csv", "orion4", SERIES[1]), ("orion5_62_cpu_trace.csv", "orion5", SERIES[2])]:
        with (HERE / fname).open() as f:
            trace = list(csv.DictReader(f))
        right.plot([float(r["t_seconds"]) for r in trace], [float(r["cpu_pct"]) for r in trace],
                   color=color, linewidth=1.0, label=label, zorder=3)
    right.axhline(800, color=BASELINE, linewidth=0.8, linestyle="--", zorder=2)
    right.set_xlabel("wall-clock seconds since launch (includes ~20s server boot)")
    right.set_ylabel("java process CPU%")
    right.set_title("CPU over time, run 2 of each (dashed = all 8 cores)", color=INK_SECONDARY, fontsize=9.5, loc="left")
    right.legend(frameon=False, fontsize=9)

    for ax in (left, right):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.spines["bottom"].set_color(BASELINE)

    fig.suptitle(
        "Orion v5: parallel chunk steps remove vanilla's serial worldgen lane",
        color=INK_PRIMARY, fontsize=13, y=0.99,
    )
    fig.text(
        0.01, 0.925,
        "9216 chunks (tile 6, origin), 16GB pretouched, ParallelGC, 7 workers. orion4 = reentrancy + structure-gen patches; "
        "orion5 adds -Dorion.patchParallelSteps=true and the v5 admission window.",
        color=INK_SECONDARY, fontsize=8.5,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.91))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_determinism65(orion_rows_by_config, out_path):
    # #65: left = chunks that differ between two runs per mode (log scale, 0 drawn at the floor); right = tile-6 cost.
    with (HERE / "determinism65_pairs.csv").open() as f:
        pairs = list(csv.DictReader(f))
    groups = [
        ("same target, repeat run", "shift100", ["v5", "closure", "region+light", "closure+light"]),
        ("overlapping targets (100 vs 116)", "shift100 vs 116", ["v5", "region+light", "closure+light"]),
    ]
    colors = {"v5": SERIES[1], "closure": SERIES[3], "region+light": SERIES[4], "closure+light": SERIES[2]}

    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 5.6), gridspec_kw={"width_ratios": [1.5, 1]})
    x, labels, floor = 0, [], 0.5
    for group_label, target, modes in groups:
        start = x
        for mode in modes:
            rows = [r for r in pairs if r["target"] == target and r["mode"] == mode]
            pcts = [float(r["pct_elsewhere"]) for r in rows]
            mean = sum(pcts) / len(pcts)
            left.bar(x, max(mean, floor / 10), color=colors[mode], width=0.7, zorder=3)
            text = "0 chunks" if mean == 0 else f"{mean:.2f}%"
            left.text(x, max(mean, floor / 10) * 1.15, text, ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)
            labels.append((x, mode))
            x += 1
        left.text((start + x - 1) / 2, 160, group_label, ha="center", fontsize=9, color=INK_PRIMARY)
        x += 0.8
    left.set_yscale("log")
    left.set_ylim(floor / 10, 250)
    left.set_xticks([p for p, _ in labels])
    left.set_xticklabels([m for _, m in labels], fontsize=8.5)
    left.set_ylabel("% of chunks with any block different (positional hash)")
    left.set_title("Drift between runs, tile 3 (2304 chunks), spawn chunks excluded", color=INK_SECONDARY, fontsize=9.5, loc="left")

    modes = [("v5", "base", SERIES[1]), ("region+light", "region", SERIES[4]), ("closure+light", "closure", SERIES[2])]
    means = []
    for i, (label, key, color) in enumerate(modes):
        vals = [float(orion_rows_by_config[f"det65_t6_{key}_r{r}"]["total_ms"]) / float(orion_rows_by_config[f"det65_t6_{key}_r{r}"]["chunks"])
                for r in (1, 2, 3)]
        mean = sum(vals) / len(vals)
        means.append(mean)
        right.bar(i, mean, color=color, width=0.62, zorder=3)
        right.scatter([i] * len(vals), vals, color=INK_PRIMARY, s=12, zorder=4)
        right.text(i, max(vals) * 1.02, f"{mean:.2f}\n{(mean / means[0] - 1) * 100:+.1f}%", ha="center", va="bottom",
                   fontsize=8.5, color=INK_SECONDARY)
    right.set_xticks(range(len(modes)))
    right.set_xticklabels([m[0] for m in modes], fontsize=9)
    right.set_ylabel("effective MSPC (total_ms / chunks) — lower is better")
    right.set_ylim(0, max(means) * 1.35)
    right.set_title("Cost at tile 6 (9216 chunks), 3 rotating rounds", color=INK_SECONDARY, fontsize=9.5, loc="left")

    for ax in (left, right):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.spines["bottom"].set_color(BASELINE)

    fig.suptitle("#65: deterministic Orion v5 — ordered FEATURES plus an unlit light view", color=INK_PRIMARY, fontsize=13, y=0.99)
    fig.text(
        0.01, 0.925,
        "region = order FEATURES within the fill; closure = also generate lower-key neighbors outside it; +light = WorldGenRegion "
        "answers light reads as an unlit column.",
        color=INK_SECONDARY, fontsize=8.5,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.91))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_dragrace3(rows, out_path, title="#63: drag race vs Orion v5 — interleaved, rotating order, 3 rounds",
                   subtitle=None, reference="Paper"):
    # #63: interleaved, rotating-order drag race. Bars are per-engine means, dots are the individual rounds.
    colors = {
        "Orion v5": "#0f9d8a", "Orion v5.7": "#0f9d8a", "Orion v4": "#c0392b", "Paper": "#eb6834",
        "Paper (7 workers)": "#a8471d", "Leaf": "#e87ba4", "Leaf-on-crack": "#b6547a",
        "Leaf (7 workers)": "#c2577f", "Leaf-on-crack (7 workers)": "#8d3a5c",
    }
    by_engine = {}
    for r in rows:
        if r["total_ms"].isdigit():
            by_engine.setdefault(r["engine"], []).append(float(r["ms_per_chunk"]))
    engines = sorted(by_engine, key=lambda e: sum(by_engine[e]) / len(by_engine[e]))
    means = [sum(by_engine[e]) / len(by_engine[e]) for e in engines]
    paper_mean = sum(by_engine[reference]) / len(by_engine[reference]) if reference in by_engine else None

    fig, ax = plt.subplots(figsize=(10.5, 5.8))
    x = list(range(len(engines)))
    bars = ax.bar(x, means, color=[colors.get(e, BASELINE) for e in engines], width=0.62, zorder=3, alpha=0.9)
    for xi, engine in zip(x, engines):
        vals = by_engine[engine]
        ax.scatter([xi] * len(vals), vals, color=INK_PRIMARY, s=14, zorder=4)
    for bar, mean, engine in zip(bars, means, engines):
        vs = f"\n{(mean / paper_mean - 1) * 100:+.0f}% vs {reference}" if paper_mean and engine != reference else ""
        ax.text(bar.get_x() + bar.get_width() / 2, max(by_engine[engine]), f"{mean:.2f}{vs}",
                ha="center", va="bottom", fontsize=8.5, color=INK_SECONDARY)
    ax.set_xticks(x)
    ax.set_xticklabels(engines, fontsize=9)
    ax.set_ylabel("ms/chunk (total_ms / chunks) — lower is better")
    ax.set_ylim(0, max(max(v) for v in by_engine.values()) * 1.22)
    fig.suptitle(title, color=INK_PRIMARY, fontsize=13, y=0.99)
    ax.set_title(
        subtitle or "Bars = mean of 3 rounds, dots = each round. WorldgenD: 6400 chunks, 7 workers, ParallelGC, no disk writes;\n"
        "servers: Chunky radius 640 (6561 chunks), Aikar G1, Moonrise default 2 workers unless noted, real ticking + saving.",
        color=INK_SECONDARY, fontsize=8.5, pad=10, loc="left",
    )
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion51(out_path):
    import statistics

    results_path = HERE / "orion51_results.csv"
    micro_dir = HERE / "orion51_micro" / "simd66"
    if not results_path.exists() or not micro_dir.exists():
        return
    with results_path.open() as source:
        world = [row for row in csv.DictReader(source) if row["verify"] == "False" and row["tile"] == "5"]
    micro = []
    for path in sorted(micro_dir.glob("*fork*.csv")):
        with path.open() as source:
            micro.extend(dict(row, fork=path.stem.rsplit("fork", 1)[1]) for row in csv.DictReader(source))
    modes = [("vanilla", "Orion v5", SERIES[0]), ("vector", "v5.1 vector", SERIES[2]), ("scalar", "v5.1 scalar", SERIES[1])]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    lengths = [49, 128, 256, 1024]
    for mode, label, color in modes:
        medians = []
        for index, length in enumerate(lengths):
            samples = [float(row["ns_per_element"]) for row in micro if row["mode"] == mode and int(row["length"]) == length]
            medians.append(statistics.median(samples))
            for fork in ("1", "2", "3"):
                values = [float(row["ns_per_element"]) for row in micro
                          if row["mode"] == mode and int(row["length"]) == length and row["fork"] == fork]
                axes[0].scatter(index, statistics.median(values), color=color, alpha=0.35, s=22)
        axes[0].plot(range(len(lengths)), medians, marker="o", color=color, label=label, linewidth=1.3)
    axes[0].set_xticks(range(len(lengths)), [str(length) for length in lengths])
    axes[0].set_xlabel("Density array length")
    axes[0].set_ylabel("Nanoseconds / element (lower is better)")
    axes[0].set_title("Isolated fillArray: median of 3 forks x 5 samples", fontsize=10)
    axes[0].legend(frameon=False, fontsize=9)
    for index, (mode, label, color) in enumerate(modes):
        samples = [row for row in world if row["mode"] == mode]
        for offset, row in enumerate(samples):
            value = float(row["total_ms"]) / int(row["chunks"])
            x = index + (offset - 1) * 0.13
            axes[1].scatter(x, value, color=color, s=40)
            axes[1].annotate(f"{value:.2f}", (x, value), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=8)
    axes[1].set_xticks(range(len(modes)), [label for _, label, _ in modes])
    axes[1].set_ylabel("Effective milliseconds / chunk")
    axes[1].set_title("6,400 chunks: every run, rotated order", fontsize=10)
    axes[1].set_ylim(bottom=0)
    for ax in axes:
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#66: Orion v5.1 SIMD density batches", fontsize=14, x=0.06, ha="left")
    fig.text(0.06, 0.01, "AMD EPYC Milan / Java 25.0.4. World runs: 16 GiB pretouched, ParallelGC, parallelism 7, in-flight 64. No verification overhead.", fontsize=8, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion52_throughput(out_path):
    import statistics

    with (HERE / "orion52_results.csv").open() as source:
        rows = list(csv.DictReader(source))
    modes = [("control", "Orion v5.1", SERIES[0]), ("optimized", "Orion v5.2", SERIES[2])]
    fig, ax = plt.subplots(figsize=(9, 5.2))
    rounds = [1, 2, 3]
    for mode, label, color in modes:
        values = [float(next(row["emspc"] for row in rows if row["mode"] == mode and int(row["round"]) == round_number)) for round_number in rounds]
        ax.plot(rounds, values, color=color, marker="o", linewidth=1.6, markersize=7, label=label, zorder=3)
        for round_number, value in zip(rounds, values):
            ax.annotate(f"{value:.2f}", (round_number, value), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=8.5, color=INK_SECONDARY)
    control = [float(row["emspc"]) for row in rows if row["mode"] == "control"]
    optimized = [float(row["emspc"]) for row in rows if row["mode"] == "optimized"]
    control_median = statistics.median(control)
    optimized_median = statistics.median(optimized)
    ax.axhline(control_median, color=BASELINE, linewidth=1, linestyle="--", zorder=2)
    ax.text(3.05, control_median, f"v5.1 median {control_median:.2f}", va="center", fontsize=8.5, color=INK_MUTED)
    ax.set_xticks(rounds, ["Round 1\nv5.2 first", "Round 2\nv5.1 first", "Round 3\nv5.2 first"])
    ax.set_ylabel("Effective milliseconds / chunk — lower is better")
    ax.set_ylim(min(control + optimized) - 0.18, max(control + optimized) + 0.24)
    ax.legend(frameon=False, loc="upper left")
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.suptitle("#67: Orion v5.2 Perlin port is throughput-neutral at full scale", fontsize=14, x=0.08, ha="left")
    fig.text(0.08, 0.01, f"6,400 chunks per leg, rotated order, 7 workers. Medians: v5.1 {control_median:.3f}, v5.2 {optimized_median:.3f} ms/chunk (-0.4%).\nMixed pairwise results remain inside the ~9% noise band.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.08, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion52_hotpath(out_path):
    with (HERE / "orion52_hot_methods.csv").open() as source:
        rows = list(csv.DictReader(source))
    modes = ["Orion v5.1", "Orion v5.2"]
    components = ["Permutation lookup", "Optimized interpolation", "Noise wrapper"]
    colors = [SERIES[1], SERIES[2], SERIES[0]]
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    bottoms = [0.0, 0.0]
    for component, color in zip(components, colors):
        values = [sum(float(row["percent"]) for row in rows if row["mode"] == mode and row["component"] == component) for mode in modes]
        bars = ax.bar(modes, values, bottom=bottoms, color=color, width=0.58, label=component, zorder=3)
        for bar, value, bottom in zip(bars, values, bottoms):
            if value:
                ax.text(bar.get_x() + bar.get_width() / 2, bottom + value / 2, f"{value:.2f}%", ha="center", va="center", fontsize=9, color="white")
        bottoms = [bottom + value for bottom, value in zip(bottoms, values)]
    for index, total in enumerate(bottoms):
        ax.text(index, total + 0.3, f"{total:.2f}%", ha="center", fontsize=9, color=INK_SECONDARY)
    ax.set_ylabel("JFR execution samples in ImprovedNoise")
    ax.set_ylim(0, max(bottoms) * 1.22)
    ax.legend(frameon=False, loc="upper right")
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.suptitle("#67: direct permutation lookup removes ImprovedNoise.p() from the profile", fontsize=14, x=0.08, ha="left")
    fig.text(0.08, 0.01, "Matched tile-5 JFR runs, recording delayed 10s and stopped at generation completion.\nCombined hot-path share falls 15.66% → 13.71% (-12.5% relative).", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.08, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_c1gc69_throughput(out_path):
    import statistics

    with (HERE / "c1gc69_results.csv").open() as source:
        rows = list(csv.DictReader(source))
    modes = [("orion53", "Orion v5.3", SERIES[0]), ("orion54", "Orion v5.4 (C1GC)", SERIES[2])]
    fig, ax = plt.subplots(figsize=(8, 5.2))
    rounds = [1, 2]
    for mode, label, color in modes:
        values = [float(next(row["emspc"] for row in rows if row["mode"] == mode and int(row["round"]) == round_number)) for round_number in rounds]
        ax.plot(rounds, values, color=color, marker="o", linewidth=1.6, markersize=7, label=label, zorder=3)
        for round_number, value in zip(rounds, values):
            ax.annotate(f"{value:.2f}", (round_number, value), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=8.5, color=INK_SECONDARY)
    v53 = [float(row["emspc"]) for row in rows if row["mode"] == "orion53"]
    v54 = [float(row["emspc"]) for row in rows if row["mode"] == "orion54"]
    v53_mean, v54_mean = statistics.mean(v53), statistics.mean(v54)
    ax.set_xticks(rounds, ["Round 1\nv5.4 first", "Round 2\nv5.3 first"])
    ax.set_ylabel("Effective milliseconds / chunk — lower is better")
    ax.set_ylim(min(v53 + v54) - 0.3, max(v53 + v54) + 0.4)
    ax.legend(frameon=False, loc="upper left")
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.suptitle("#69: C1GC has a real champion-scale cost, no benefit at this scale", fontsize=14, x=0.08, ha="left")
    fig.text(0.08, 0.01, f"6,400 chunks per leg, rotated order, 7 workers, 16GB heap. Means: v5.3 {v53_mean:.3f}, v5.4 {v54_mean:.3f} ms/chunk "
                         f"({(v54_mean - v53_mean) / v53_mean * 100:+.1f}%). Both rounds same direction — outside the ~9% noise band.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.08, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion55_70(out_path):
    import statistics

    with (HERE / "orion55_70_results.csv").open() as source:
        rows = [row for row in csv.DictReader(source) if row["c1gc_code"] == "post_fix"]
    modes = [
        ("v53", "Orion v5.3", SERIES[0]),
        ("v54", "Orion v5.4", SERIES[1]),
        ("v55p0", "v5.5, pressure=0", SERIES[3]),
        ("v55", "Orion v5.5", SERIES[2]),
    ]
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 5.2), gridspec_kw={"width_ratios": [3, 2]})
    for i, (mode, label, color) in enumerate(modes):
        values = [float(row["emspc"]) for row in rows if row["mode"] == mode and row["tile"] == "5"]
        if not values:
            continue
        left.scatter([i] * len(values), values, s=64, color=color, edgecolor="white", linewidth=2, zorder=3)
        mean = statistics.mean(values)
        left.hlines(mean, i - 0.25, i + 0.25, color=color, linewidth=2, zorder=2)
        left.annotate(f"{mean:.2f}", (i + 0.28, mean), va="center", fontsize=8.5, color=INK_SECONDARY)
    left.set_xticks(range(len(modes)), [label for _, label, _ in modes], fontsize=9)
    left.set_ylabel("Effective milliseconds / chunk — lower is better")
    left.set_title("6,400 chunks (dots = runs, bar = mean)", fontsize=10, loc="left", color=INK_SECONDARY)
    big = [(label, color, [float(row["total_ms"]) / 1000 for row in rows if row["mode"] == mode and row["tile"] == "16"])
           for mode, label, color in modes]
    big = [(label, color, values) for label, color, values in big if values]
    for i, (label, color, values) in enumerate(big):
        mean = statistics.mean(values)
        right.bar(i, mean, width=0.55, color=color, zorder=2)
        right.scatter([i] * len(values), values, s=24, color="white", edgecolor=INK_SECONDARY, linewidth=1, zorder=3)
        right.annotate(f"{mean:.0f}s", (i + 0.3, mean), va="center", fontsize=8.5, color=INK_SECONDARY)
    right.set_xticks(range(len(big)), [label for label, _, _ in big], fontsize=9)
    right.set_ylabel("Total seconds — lower is better")
    right.set_title("65,536 chunks (bar = mean, dots = runs)", fontsize=10, loc="left", color=INK_SECONDARY)
    for ax in (left, right):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#70: v5.5 skips C1GC work until the heap needs it", fontsize=14, x=0.06, ha="left")
    fig.text(0.06, 0.01, "Post-race-fix code only. 7 workers, 16GB ParallelGC heap, rotated order. "
                         "v5.5 never arms at 6,400 chunks; pressure=0 forces v5.4-style reclaim. ~9% noise band.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _v57_blocks():
    import re
    blocks = {}
    with (HERE / "orion_results.csv").open(newline="") as source:
        for row in csv.DictReader(source):
            if not row["config"].startswith("v57_") or row["mosaic_tile"] != "5":
                continue
            block = re.sub(r"_(?:[AB]\d+|(?:orion\d+|A56|B57|beard|cand|ctrl|no[a-z]+|5\.\d+)_r\d+|r\d+)$", "", row["config"])
            arm = row["scheduler"]
            ablation = re.search(r"_(no[a-z]+)_r\d+$", row["config"])
            if ablation:
                arm = "orion5.7 " + ablation.group(1)
            blocks.setdefault(block, {}).setdefault(arm, []).append(int(row["total_ms"]))
    return blocks


def plot_orion57_74(out_path):
    import statistics

    blocks = _v57_blocks()
    replications = [
        ("v57_rep1", "replication 1"), ("v57_rep2", "replication 2"),
        ("v57_rep3", "replication 3"), ("v57_ablation", "ablation block"),
        ("v57_inflight32", "in-flight block"), ("v57_beardcull", "Beardifier block"),
    ]
    fig, (left, right) = plt.subplots(1, 2, figsize=(11.5, 5.2), gridspec_kw={"width_ratios": [3, 2]})
    for i, (block, label) in enumerate(replications):
        base = statistics.median(blocks[block]["orion5.6"])
        deltas = [100 * (v / base - 1) for v in blocks[block]["orion5.7"]]
        left.scatter([i] * len(deltas), deltas, s=48, color=SERIES[0], edgecolor="white", linewidth=1.5, zorder=3)
        med = statistics.median(deltas)
        left.hlines(med, i - 0.25, i + 0.25, color=SERIES[0], linewidth=2, zorder=2)
        left.annotate(f"{med:+.1f}%", (i + 0.28, med), va="center", fontsize=8.5, color=INK_SECONDARY)
    left.axhline(0, color=BASELINE, linewidth=1)
    left.axhspan(-3.5, 0, color=GRIDLINE, alpha=0.5, zorder=0)
    left.set_xticks(range(len(replications)), [label for _, label in replications], fontsize=8, rotation=20, ha="right")
    left.set_ylabel("total_ms vs same-block v5.6 median (%) - lower is better")
    left.set_title("Six independent blocks (dots = v5.7 runs, bar = median)", fontsize=10, loc="left", color=INK_SECONDARY)
    abl = blocks["v57_ablation"]
    arms = [("orion5.7", "v5.7 (all on)"), ("orion5.7 noglue", "glue off"), ("orion5.7 nocache", "surface cache off"),
            ("orion5.7 nobatch", "batching off"), ("orion5.7 nolazy", "lazy off"), ("orion5.6", "v5.6")]
    for i, (arm, label) in enumerate(arms):
        values = [v / 1000 for v in abl[arm]]
        color = BASELINE if arm == "orion5.6" else SERIES[0] if arm == "orion5.7" else SERIES[1]
        med = statistics.median(values)
        right.bar(i, med, width=0.6, color=color, zorder=2)
        right.scatter([i] * len(values), values, s=18, color="white", edgecolor=INK_SECONDARY, linewidth=1, zorder=3)
        right.annotate(f"{med:.1f}", (i, med + 0.4), ha="center", fontsize=8, color=INK_SECONDARY)
    right.set_ylim(40, 55)
    right.set_xticks(range(len(arms)), [label for _, label in arms], fontsize=8, rotation=25, ha="right")
    right.set_ylabel("Total seconds - lower is better")
    right.set_title("Leave-one-out ablation (bar = median, dots = runs)", fontsize=10, loc="left", color=INK_SECONDARY)
    for ax in (left, right):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#74: Orion v5.7's cell-batched density fill is ~10-12% faster, bit-exact", fontsize=14, x=0.06, ha="left")
    fig.text(0.06, 0.01, "6,400 chunks, 7 workers, 16GB ParallelGC, rotated order within each block. Shaded band: 0 to -3.5% "
                         "(below the win bar). v5.7 won 30/30 pairs across the six blocks.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion57_nulls75(out_path):
    import statistics

    blocks = _v57_blocks()
    experiments = [
        ("exp-mapall-memo", "mapAll memo", "orion5.6", ["v57_mapallmemo_ab1", "v57_mapallmemo_ab2"]),
        ("exp-structure-lane", "structure lane", "orion5.6", ["v57_structlane"]),
        ("exp-lockfree-structures", "lock-free structures", "orion5.6", ["v57_lockfree", "v57_lockfree_rep"]),
        ("exp-surface-biome", "surface + biome", "orion5.6", ["v57_surfbiome_ab1", "v57_surfbiome_ab2", "v57_surfbiome_rep"]),
        ("exp-inflight32", "v5.7 + in-flight 32", "orion5.7", ["v57_inflight32"]),
        ("exp-beard-cull", "v5.7 + Beardifier cull", "orion5.7", ["v57_beardcull"]),
    ]
    fig, ax = plt.subplots(figsize=(10, 5.2))
    for i, (arm, label, control, names) in enumerate(experiments):
        deltas = []
        for name in names:
            base = statistics.median(blocks[name][control])
            deltas += [100 * (v / base - 1) for v in blocks[name][arm]]
        color = SERIES[1] if control == "orion5.6" else SERIES[2]
        ax.scatter([i] * len(deltas), deltas, s=40, color=color, edgecolor="white", linewidth=1.5, zorder=3)
        med = statistics.median(deltas)
        ax.hlines(med, i - 0.25, i + 0.25, color=color, linewidth=2, zorder=2)
        ax.annotate(f"{med:+.1f}% (n={len(deltas)})", (i + 0.28, med), va="center", fontsize=8.5, color=INK_SECONDARY)
    ax.axhline(0, color=BASELINE, linewidth=1)
    ax.axhline(-3.5, color=INK_MUTED, linewidth=1)
    ax.annotate("win bar", (len(experiments) - 0.5, -3.5), va="bottom", ha="right", fontsize=8, color=INK_MUTED)
    ax.set_xticks(range(len(experiments)), [label for _, label, _, _ in experiments], fontsize=9, rotation=15, ha="right")
    ax.set_ylabel("total_ms vs same-block control median (%) - lower is better")
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.suptitle("#75: six hypotheses that did not clear the bar", fontsize=14, x=0.06, ha="left")
    fig.text(0.06, 0.005, "Orange: control is v5.6. Green: control is v5.7. All bit-exact, pooled over every block that tested it.\n"
                         "The bar is consistency: surface + biome won only 10/16 pairs and failed its independent block.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.08, 1, 0.94))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _orion57_runs():
    with (HERE / "orion57_runs.csv").open(newline="") as source:
        return list(csv.DictReader(source))



def plot_critpath81(dose_path, where_path):
    with (HERE / "critpath81_runs.csv").open(newline="") as source:
        runs = [r for r in csv.DictReader(source) if r["block"].startswith("dose")]
    base = {(r["block"], r["round"]): int(r["total_ms"]) / 1000 for r in runs if r["arm"] == "base"}
    arms = {}
    for r in runs:
        if r["arm"] != "base":
            arms.setdefault(r["arm"], []).append((float(r["injected_cpu_s"]), int(r["total_ms"]) / 1000 - base[(r["block"], r["round"])]))

    fig, ax = plt.subplots(figsize=(9, 5.6))
    xmax = 46
    ax.plot([0, xmax], [0, xmax / 7], color=BASELINE, linewidth=2, linestyle="--", zorder=1)
    ax.text(xmax - 6, xmax / 7 - 1.6, "expected if all 7 workers are fully used\n(1/7 s per CPU-second)", ha="right", va="top", fontsize=9, color=INK_SECONDARY)
    ax.axhline(0, color=GRIDLINE, linewidth=1, zorder=0)
    for arm, pts in arms.items():
        color = SERIES[1] if arm.startswith("structure") else SERIES[0]
        xs, ys = zip(*pts)
        ax.scatter(xs, ys, s=18, color=color, alpha=0.35, linewidth=0, zorder=2)
        mean = float(np.mean(ys))
        se = float(np.std(ys, ddof=1) / np.sqrt(len(ys)))
        ax.errorbar(xs[0], mean, yerr=se, fmt="o", markersize=8, color=color, ecolor=color, elinewidth=2, capsize=0,
                    markeredgecolor=SURFACE, markeredgewidth=2, zorder=3)
    lock_x = float(arms["structure_starts:500"][0][0])
    ax.scatter([lock_x], [lock_x], s=64, facecolor=SURFACE, edgecolor=SERIES[1], linewidth=2, zorder=3)
    ax.annotate("expected for the lock arm if the\nlock were a true bottleneck (+4.9 s)", (lock_x, lock_x), xytext=(10, 5.6), fontsize=9, color=INK_SECONDARY,
                arrowprops=dict(arrowstyle="-", color=INK_MUTED, linewidth=1))
    ax.annotate("0.5 ms inside the\nstructures lock", (lock_x, 1.9), xytext=(lock_x + 3, -2.2), fontsize=9, color=INK_SECONDARY,
                arrowprops=dict(arrowstyle="-", color=INK_MUTED, linewidth=1))
    ax.annotate("1, 2, 3 and 6 ms of extra\nwork per noise step", (21.1, 3.3), xytext=(23, 6.4), fontsize=9, color=INK_SECONDARY,
                arrowprops=dict(arrowstyle="-", color=INK_MUTED, linewidth=1))
    ax.scatter([], [], s=64, color=SERIES[0], label="noise-step injection (arm mean ±1 SE)")
    ax.scatter([], [], s=64, color=SERIES[1], label="structures-lock injection (mean ±1 SE)")
    ax.scatter([], [], s=18, color=INK_MUTED, alpha=0.5, label="single run vs its round's base")
    ax.set_xlim(-1, xmax)
    ax.set_xlabel("Worker CPU-seconds added per run")
    ax.set_ylabel("Seconds added to the run vs same-round base")
    ax.grid(color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(frameon=False, fontsize=9, loc="lower right")
    fig.suptitle("#81: extra worker CPU makes the run longer at the full 1/7 rate", fontsize=13, x=0.08, ha="left")
    fig.text(0.08, 0.01, "Orion v5.7, tile 5, 10 GiB heap, traced. 39 runs in two interleaved blocks (n=3 and n=6 rounds). "
             "Fitted slope 0.135 +/- 0.022 s per CPU-s.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(dose_path, dpi=150)
    plt.close(fig)

    with (HERE / "critpath81_runs.csv").open(newline="") as source:
        bases = [r for r in csv.DictReader(source) if r["block"] == "dose2" and r["arm"] == "base"]
    with (HERE / "critpath81_attribution.csv").open(newline="") as source:
        attribution = [r for r in csv.DictReader(source) if not r["segment"].startswith("target latency")]
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.5, 5.4), gridspec_kw=dict(width_ratios=[1, 1.25]))
    lanes = [("light lane", "light_lane_busy"), ("structures lock held", "structure_lock_busy"),
             ("main thread (poll)", None), ("worldgen lane", "worldgen_lane_busy")]
    values = []
    for name, key in lanes:
        if key:
            values.append(100 * float(np.mean([float(r[key]) for r in bases])))
        else:
            values.append(100 * float(np.mean([float(r["poll_cpu_s"]) / (int(r["total_ms"]) / 1000) for r in bases])))
    y = np.arange(len(lanes))[::-1]
    left.barh(y, values, height=0.55, color=SERIES[0], zorder=2)
    left.axvline(100, color=BASELINE, linewidth=2, linestyle="--")
    left.text(99, y[0] + 0.45, "saturated", ha="right", fontsize=9, color=INK_SECONDARY)
    for yi, v in zip(y, values):
        left.text(v + 1.5, yi, f"{v:.0f}%", va="center", fontsize=9, color=INK_PRIMARY)
    left.set_yticks(y, [n for n, _ in lanes])
    left.set_xlim(0, 105)
    left.set_xlabel("% of run time busy")
    left.set_title("No serial resource is saturated", loc="left", fontsize=11)
    plain = {"area wait": "waiting for neighbors' area locks", "dispatch latency": "waiting to be scheduled",
             "lock wait": "waiting for the structures lock", "exec queue": "waiting for a free worker"}
    names = [plain.get(r["segment"], r["segment"].replace("step work: ", "running: ")) for r in attribution][:10]
    vals = [float(r["mean_ms"]) for r in attribution][:10]
    y = np.arange(len(names))[::-1]
    colors = [SERIES[2] if n.startswith("running") else SERIES[3] for n in names]
    right.barh(y, vals, height=0.6, color=colors, zorder=2)
    for yi, v in zip(y, vals):
        right.text(v + 0.4, yi, f"{v:.1f}", va="center", fontsize=9, color=INK_PRIMARY)
    right.set_yticks(y, names)
    right.set_xlabel("ms on the slowest dependency chain, mean per target chunk")
    right.set_title("Where a target chunk's latency goes", loc="left", fontsize=11)
    from matplotlib.patches import Patch
    right.legend(handles=[Patch(color=SERIES[2], label="running a step"), Patch(color=SERIES[3], label="waiting")],
                 frameon=False, fontsize=9, loc="lower right")
    for ax in (left, right):
        ax.grid(axis="x", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#81: nothing single-threaded is the bottleneck; chunks mostly wait for busy workers", fontsize=13, x=0.06, ha="left")
    fig.text(0.06, 0.01, "dose2 base runs (n=6). Light/worldgen lanes and the lock are timed by OrionTrace; main thread is orion5-poll CPU time.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.92))
    fig.savefig(where_path, dpi=150)
    plt.close(fig)

def plot_orion57_profile(out_path):
    with (HERE / "orion57_profile_summary.csv").open(newline="") as source:
        rows = [row for row in csv.DictReader(source) if row["kind"] != "total"]
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.6))
    for ax, kind, title in ((axes[0], "stage", "By chunk step"), (axes[1], "frame", "By hot frame (inclusive)")):
        subset = sorted((r for r in rows if r["kind"] == kind), key=lambda r: float(r["v56_share_pct"]))
        for i, row in enumerate(subset):
            before, after = float(row["v56_share_pct"]), float(row["v57_share_pct"])
            ax.plot([before, after], [i, i], color=GRIDLINE, linewidth=2, zorder=1)
            ax.scatter(before, i, s=64, color=BASELINE, edgecolor=SURFACE, linewidth=2, zorder=2)
            ax.scatter(after, i, s=64, color=SERIES[0], edgecolor=SURFACE, linewidth=2, zorder=3)
            if abs(after - before) >= 2:
                ax.annotate(f"{after - before:+.1f} pt", (max(before, after) + 0.035 * ax.get_xlim()[1] + 0.4, i), va="center", fontsize=8, color=INK_SECONDARY)
        ax.set_yticks(range(len(subset)), [r["name"] for r in subset], fontsize=9)
        ax.set_xlabel("Share of worker CPU samples (%)")
        ax.set_title(title, fontsize=10, loc="left", color=INK_SECONDARY)
        ax.grid(axis="x", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    axes[0].scatter([], [], s=64, color=BASELINE, label="v5.6")
    axes[0].scatter([], [], s=64, color=SERIES[0], label="v5.7")
    axes[0].legend(frameon=False, loc="lower right", fontsize=9)
    fig.suptitle("#74: where v5.7's worker time went - noise shrinks, the rest grows in share", fontsize=14, x=0.06, ha="left")
    fig.text(0.06, 0.01, "JFR execution samples on Worker-Main threads, one 6,400-chunk run each (20,769 vs 17,400 samples), different sessions. "
                         "v5.6 had 2,069 truncated stacks, so its step shares undercount.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion57_cpu_vs_wall(out_path):
    groups = [("v5.6", BASELINE, lambda a: a == "v5.6"), ("v5.7", SERIES[0], lambda a: a == "v5.7"),
              ("v5.7, one piece off", SERIES[1], lambda a: a.endswith(" off")),
              ("experiment", SERIES[2], lambda a: a.startswith("exp-"))]
    rows = [r for r in _orion57_runs() if r["worker_cpu_s"] and r["block"] != "deterministic overhead"]
    fig, ax = plt.subplots(figsize=(9, 5.6))
    for label, color, test in groups:
        pts = [(float(r["worker_cpu_s"]), int(r["total_ms"]) / 1000) for r in rows if test(r["arm"])]
        if pts:
            ax.scatter(*zip(*pts), s=56, color=color, edgecolor=SURFACE, linewidth=2, label=f"{label} (n={len(pts)})", zorder=3)
    ax.set_xlabel("Worker CPU-seconds per run")
    ax.set_ylabel("Total seconds - lower is better")
    ax.grid(color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.suptitle("#74: v5.7's wall-clock win is a CPU win", fontsize=14, x=0.08, ha="left")
    fig.text(0.08, 0.01, "Every 6,400-chunk standard-mode run with a recorded worker CPU total (replications 1-2, ablation, in-flight and Beardifier blocks).",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion57_inflight(out_path):
    import statistics

    rows = [r for r in _orion57_runs() if r["block"] in ("in-flight sweep", "in-flight block")]
    def depth(r):
        if r["arm"] == "exp-inflight32":
            return 32
        if r["arm"] == "v5.7":
            return 16
        return int(r["arm"].rsplit(" ", 1)[1]) if r["arm"].startswith("v5.7 in-flight") else None
    by = {}
    for r in rows:
        d = depth(r)
        if d:
            by.setdefault(d, []).append(r)
    depths = sorted(by)
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.8))
    for d in depths:
        totals = [int(r["total_ms"]) / 1000 for r in by[d]]
        left.scatter([d] * len(totals), totals, s=40, color=SERIES[0], edgecolor=SURFACE, linewidth=1.5, zorder=3)
        left.hlines(statistics.median(totals), d - 1.5, d + 1.5, color=SERIES[0], linewidth=2, zorder=2)
    for key, color, name in (("p50_ms", SERIES[0], "p50"), ("p99_ms", SERIES[1], "p99")):
        meds = [statistics.median(float(r[key]) for r in by[d]) for d in depths]
        right.plot(depths, meds, color=color, linewidth=2, marker="o", markersize=7, zorder=3)
        right.annotate(name, (depths[-1] + 1, meds[-1]), va="center", fontsize=9, color=INK_SECONDARY)
    left.set_ylim(40, 48)
    left.set_ylabel("Total seconds - lower is better")
    left.set_title("Throughput is flat (dots = runs, bar = median)", fontsize=10, loc="left", color=INK_SECONDARY)
    right.set_ylabel("Per-chunk latency, median of runs (ms)")
    right.set_title("Latency grows with depth", fontsize=10, loc="left", color=INK_SECONDARY)
    for ax in (left, right):
        ax.set_xticks(depths)
        ax.set_xlabel("orion.maxinflight on v5.7")
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#75: in-flight depth on v5.7 is a latency dial, not a throughput lever", fontsize=14, x=0.06, ha="left")
    fig.text(0.06, 0.01, "6,400 chunks. 16/24/48 from a rotated n=3 sweep, 16/32 from the n=5 3-arm block (pooled at 16). "
                         "The retracted n=4 probe is excluded.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion57_pairs(out_path):
    import re

    blocks = ["replication 1", "replication 2", "replication 3", "ablation block", "in-flight block", "Beardifier block"]
    runs = {}
    for r in _orion57_runs():
        if r["block"] in blocks and r["arm"] in ("v5.6", "v5.7"):
            rnd = int(re.search(r"r(\d+)$", r["run"]).group(1))
            runs.setdefault((r["block"], rnd), {})[r["arm"]] = int(r["total_ms"])
    grid = np.full((len(blocks), 5), np.nan)
    for (block, rnd), arms in runs.items():
        if len(arms) == 2 and rnd <= 5:
            grid[blocks.index(block), rnd - 1] = 100 * (arms["v5.7"] / arms["v5.6"] - 1)
    ramp = LinearSegmentedColormap.from_list("blue", ["#dbe9fa", SERIES[0], "#0b3a75"])
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    im = ax.imshow(-grid, cmap=ramp, vmin=0, vmax=16, aspect="auto")
    for i in range(len(blocks)):
        for j in range(5):
            if not np.isnan(grid[i, j]):
                ax.text(j, i, f"{grid[i, j]:+.1f}%", ha="center", va="center", fontsize=9,
                        color=SURFACE if -grid[i, j] > 8 else INK_PRIMARY)
    ax.set_xticks(range(5), [f"pair {k}" for k in range(1, 6)], fontsize=9)
    ax.set_yticks(range(len(blocks)), blocks, fontsize=9)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_xticks(np.arange(-0.5, 5), minor=True)
    ax.set_yticks(np.arange(-0.5, len(blocks)), minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2)
    bar = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    bar.set_label("v5.7 faster than its paired v5.6 run (%)", fontsize=9)
    bar.outline.set_visible(False)
    fig.suptitle("#74: all 30 rotated pairs, v5.7 vs v5.6", fontsize=14, x=0.04, ha="left")
    fig.text(0.04, 0.01, f"Each cell: one v5.7 run vs the v5.6 run of the same round in the same block. "
             f"Range {np.nanmax(grid):+.1f}% to {np.nanmin(grid):+.1f}%; no pair crosses zero.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion57_65k(out_path):
    with (HERE / "orion57_65k.csv").open(newline="") as source:
        rows = list(csv.DictReader(source))
    colors = {"v5.6": BASELINE, "v5.7": SERIES[0]}
    labels = [f"run {r['run']}\n{r['version']}" for r in rows]
    fig, (left, right) = plt.subplots(1, 2, figsize=(11.5, 5), gridspec_kw={"width_ratios": [3, 2]})
    for i, r in enumerate(rows):
        total = int(r["total_ms"]) / 1000
        gc = float(r["full_gc_pause_s"]) + float(r["young_gc_pause_s"])
        left.bar(i, total - gc, width=0.6, color=colors[r["version"]], zorder=2)
        left.bar(i, gc, width=0.6, bottom=total - gc + 1.5, color=SERIES[1], zorder=2)
        left.annotate(f"{total:.0f}s\n{int(r['total_ms']) / 65536:.2f} eMSPC", (i, total + 4), ha="center", fontsize=8.5, color=INK_SECONDARY)
    from matplotlib.patches import Patch
    handles = [Patch(color=BASELINE, label="v5.6, outside GC pauses"), Patch(color=SERIES[0], label="v5.7, outside GC pauses"),
               Patch(color=SERIES[1], label="GC pauses (young + full)")]
    left.set_xticks(range(len(rows)), labels, fontsize=9)
    left.set_ylim(0, 600)
    left.set_ylabel("Total seconds - lower is better")
    left.set_title("Run order A-B-B-A; the GC slice is the same in both versions", fontsize=10, loc="left", color=INK_SECONDARY)
    left.legend(handles=handles, frameon=False, fontsize=8.5, loc="lower center", ncol=3, bbox_to_anchor=(0.5, -0.27))
    for key, color, name in (("p50_ms", SERIES[0], "p50"), ("p99_ms", SERIES[1], "p99")):
        for version, x in (("v5.6", 0), ("v5.7", 1)):
            vals = [float(r[key]) for r in rows if r["version"] == version]
            right.scatter([x] * len(vals), vals, s=48, color=color, edgecolor=SURFACE, linewidth=1.5, zorder=3)
        means = [sum(float(r[key]) for r in rows if r["version"] == v) / 2 for v in ("v5.6", "v5.7")]
        right.plot([0, 1], means, color=color, linewidth=2, zorder=2)
        right.annotate(f"{name} {100 * (means[1] / means[0] - 1):+.0f}%", (1.08, means[1]), va="center", fontsize=9, color=INK_SECONDARY)
    right.set_xticks([0, 1], ["v5.6", "v5.7"])
    right.set_xlim(-0.3, 1.5)
    right.set_ylim(0, 1050)
    right.set_ylabel("Per-chunk latency (ms)")
    right.set_title("Latency (dots = runs, line = mean)", fontsize=10, loc="left", color=INK_SECONDARY)
    for ax in (left, right):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#74: v5.7 at 65,536 chunks is 7.6% faster; fixed GC cost dilutes the 10-12% compute win", fontsize=13, x=0.05, ha="left")
    fig.text(0.05, 0.01, "Tile 16, 7 workers, 16GB ParallelGC, C1GC armed in every run (62,464 chunks persisted). n=2 per arm: supporting evidence.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.04, 1, 0.93))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion58(heap_path, throughput_path):
    with (HERE / "orion58_heap.csv").open(newline="") as source:
        gcs = [r for r in csv.DictReader(source) if r["label"].endswith("_r1")]
    with (HERE / "orion58_runs.csv").open(newline="") as source:
        runs = list(csv.DictReader(source))
    arms = [("v57", "v5.7", BASELINE, INK_SECONDARY), ("v58", "v5.8", SERIES[0], SERIES[0])]

    fig, ax = plt.subplots(figsize=(9.5, 5.2))
    for arm, name, color, ink in arms:
        mine = [r for r in gcs if r["arm"] == arm]
        ax.plot([float(r["uptime_s"]) for r in mine], [int(r["after_mb"]) / 1024 for r in mine], color=color, linewidth=2, zorder=2)
        full = [r for r in mine if r["kind"] == "full" and float(r["uptime_s"]) > 30]
        ax.scatter([float(r["uptime_s"]) for r in full], [int(r["after_mb"]) / 1024 for r in full], s=26, color=color,
                   edgecolor=SURFACE, linewidth=1, zorder=3)
        last = mine[-1]
        pause = sum(float(r["pause_ms"]) for r in mine if r["kind"] == "full") / 1000
        ax.annotate(f"{name}: {len(full)} full GCs, {pause:.0f} s paused" if pause >= 10 else f"{name}: {len(full)} full GCs, {pause:.1f} s paused",
                    (float(last["uptime_s"]), int(last["after_mb"]) / 1024), xytext=(-6, 10 if arm == "v57" else -42),
                    textcoords="offset points", ha="right", fontsize=9.5, color=ink)
    ax.axhline(16, color=GRIDLINE, linewidth=1.5, linestyle="--", zorder=1)
    ax.text(4, 16.25, "16 GiB heap limit", fontsize=9, color=INK_MUTED)
    ax.set_ylim(0, 18)
    ax.set_xlabel("Seconds since JVM start")
    ax.set_ylabel("Heap in use after each GC (GiB)")
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.suptitle("#82: v5.7's heap fills and stalls in full GCs; v5.8's stays low", fontsize=13, x=0.08, ha="left")
    fig.text(0.08, 0.01, "65,536 chunks, pair 1, 16 GiB heap, ParallelGC, 7 workers. Dots are full GCs. "
             "Between full GCs the line includes garbage not yet collected.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(heap_path, dpi=150)
    plt.close(fig)

    fig, (short, large) = plt.subplots(1, 2, figsize=(11.5, 4.8), gridspec_kw={"width_ratios": [1.6, 1]})
    for arm, name, color, ink in arms:
        mine = sorted((r for r in runs if r["block"] == "short" and r["arm"] == arm), key=lambda r: int(r["round"]))
        short.plot([int(r["round"]) for r in mine], [float(r["emspc"]) for r in mine], color=color, marker="o", linewidth=2, label=name, zorder=3)
    short.set_xticks(range(1, 13))
    short.set_ylim(0, 8)
    short.set_xlabel("Pair")
    short.set_ylabel("eMSPC (ms/chunk) - lower is better")
    short.set_title("6,400 chunks: a tie (v5.8 +0.5% median, 5 of 12 faster)", fontsize=10.5, loc="left")
    short.legend(frameon=False, fontsize=9, loc="lower right")
    width = 0.36
    for offset, (arm, name, color, ink) in zip((-width / 2, width / 2), arms):
        mine = sorted((r for r in runs if r["block"] == "large" and r["arm"] == arm), key=lambda r: int(r["round"]))
        xs = [int(r["round"]) + offset for r in mine]
        cps = [1000 * int(r["chunks"]) / int(r["total_ms"]) for r in mine]
        large.bar(xs, cps, width=width - 0.03, color=color, zorder=2)
        for x, value in zip(xs, cps):
            large.text(x, value + 3, f"{value:.1f}", ha="center", fontsize=9.5, color=ink)
    large.set_xticks([1, 2], ["pair 1", "pair 2"])
    large.set_ylim(0, 195)
    large.set_ylabel("Chunks per second - higher is better")
    large.set_title("65,536 chunks: v5.8 +15% and +17%", fontsize=10.5, loc="left")
    for ax in (short, large):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#82: Orion v5.8 vs v5.7, interleaved pairs", fontsize=13, x=0.06, ha="left")
    fig.text(0.06, 0.01, "16 GiB heap, ParallelGC, 7 workers, seed 69, same session. Grey is v5.7, blue is v5.8.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.92))
    fig.savefig(throughput_path, dpi=150)
    plt.close(fig)


def plot_orion59(ladder_path, profile_path, throughput_path):
    with (HERE / "orion59_runs.csv").open(newline="") as source:
        runs = [r for r in csv.DictReader(source) if r["chunks"] == "65536"]
    ladder = ["v5.8", "v5.8 + area lock", "+ surface/biome", "+ lock-free starts", "v5.9, window 16", "v5.9"]
    labels = ["v5.8", "+ area lock", "+ surface/biome\nshortcuts", "+ lock-free\nstructure starts",
              "+ scan skip,\nqueue fix", "v5.9\n(32 in flight)"]
    base = float(np.median([int(r["total_ms"]) / 1000 for r in runs if r["build"] == "v5.8"]))
    fig, ax = plt.subplots(figsize=(10.5, 5.2))
    for i, build in enumerate(ladder):
        times = [int(r["total_ms"]) / 1000 for r in runs if r["build"] == build]
        median = float(np.median(times))
        color = BASELINE if i == 0 else SERIES[0]
        ax.bar(i, median, width=0.6, color=color, zorder=2)
        ax.scatter([i + 0.18] * len(times), times, s=14, color=INK_SECONDARY, zorder=3)
        note = f"{median:.0f} s" if i == 0 else f"{median:.0f} s\n{100 * (median / base - 1):+.1f}%"
        ax.text(i, median + 8, note, ha="center", va="bottom", fontsize=9.5, color=INK_PRIMARY)
    ax.set_xticks(range(len(ladder)), labels, fontsize=9)
    ax.set_ylim(0, base * 1.22)
    ax.set_ylabel("Run time (s) - lower is better")
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.suptitle("#83: what each v5.9 piece takes off a 65,536-chunk run", fontsize=13, x=0.07, ha="left")
    fig.text(0.07, 0.01, "Bars are medians, dots are single runs. 16 GiB heap, ParallelGC, 7 workers, seed 69, one session. "
             "16 chunks in flight except the last bar.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.04, 1, 0.93))
    fig.savefig(ladder_path, dpi=150)
    plt.close(fig)

    with (HERE / "orion59_runs.csv").open(newline="") as source:
        every = [dict(r, build="v5.8" if r["build"] == "v5.8 + poll-thread fix" else r["build"]) for r in csv.DictReader(source)]
    arms = (("v5.8", BASELINE, INK_SECONDARY), ("v5.9", SERIES[0], SERIES[0]))
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.8), gridspec_kw={"width_ratios": [1.6, 1, 1]})
    short = axes[0]
    for build, color, _ in arms:
        mine = sorted((r for r in every if r["block"] == "fin5" and r["build"] == build), key=lambda r: int(r["round"]))
        short.plot([int(r["round"]) for r in mine], [float(r["emspc"]) for r in mine], color=color, marker="o", linewidth=2, label=build, zorder=3)
    short.set_ylim(0, 8)
    short.set_xlabel("Pair")
    short.set_ylabel("eMSPC (ms/chunk) - lower is better")
    short.set_title("6,400 chunks: v5.9 wins 6 of 6", fontsize=10.5, loc="left")
    short.legend(frameon=False, fontsize=9, loc="lower right")
    for ax, block, title in ((axes[1], "fin16", "65,536 chunks"), (axes[2], "big", "262,144 chunks (v5.8 with the hang fix)")):
        x = 0
        for build, color, ink in arms:
            for r in sorted((r for r in every if r["block"] == block and r["build"] == build), key=lambda r: int(r["round"])):
                ax.bar(x, float(r["emspc"]), width=0.7, color=color, zorder=2)
                ax.text(x, float(r["emspc"]) + 0.1, f"{float(r['emspc']):.2f}", ha="center", fontsize=9, color=ink)
                x += 1
        ax.set_xticks([])
        ax.set_ylim(0, 8)
        ax.set_title(title, fontsize=10.5, loc="left")
    for ax in axes:
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#83: Orion v5.9 vs v5.8, interleaved", fontsize=13, x=0.05, ha="left")
    fig.text(0.05, 0.01, "16 GiB heap, ParallelGC, 7 workers, seed 69, same session. Grey is v5.8 (16 in flight), blue is v5.9 (32 in flight). "
             "Bars are single runs.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.05, 1, 0.92))
    fig.savefig(throughput_path, dpi=150)
    plt.close(fig)

    with (HERE / "orion59_profile.csv").open(newline="") as source:
        rows = list(csv.DictReader(source))
    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    for build, color in (("v5.8", BASELINE), ("v5.9", SERIES[0])):
        labels_for = sorted({r["label"] for r in rows if r["build"] == build})
        final = [l for l in labels_for if l.startswith("fin16")] or labels_for
        for label in final:
            mine = [r for r in rows if r["label"] == label]
            ax.plot([int(r["percent_done"]) for r in mine], [float(r["cps"]) for r in mine], color=color, linewidth=2,
                    label=build if label == final[0] else None, zorder=3)
    ax.set_xlabel("Percent of the run done")
    ax.set_ylabel("Chunks per second - higher is better")
    ax.set_ylim(0, None)
    ax.legend(frameon=False, loc="lower right")
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.suptitle("#83: v5.9 is faster through the whole run, most of all early on", fontsize=13, x=0.07, ha="left")
    fig.text(0.07, 0.01, "Throughput for each 5% of a 65,536-chunk run. The 5-35% dip is the terrain in this part of the square, not memory.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.04, 1, 0.93))
    fig.savefig(profile_path, dpi=150)
    plt.close(fig)


def plot_replication80(out_path):
    with (HERE / "replication_20261031.csv").open(newline="") as source:
        rows = list(csv.DictReader(source))
    colors = {"orion5.6": BASELINE, "orion5.7": SERIES[0]}
    fig, (short, large) = plt.subplots(1, 2, figsize=(11.5, 4.8))
    for scheduler, color in colors.items():
        runs = sorted((r for r in rows if r["scheduler"] == scheduler and r["mosaic_tile"] == "5"),
                      key=lambda r: int(r["round"]))
        short.plot([int(r["round"]) for r in runs], [float(r["emspc"]) for r in runs],
                   color=color, marker="o", linewidth=2, label=scheduler.replace("orion", "v"), zorder=3)
    short.set_xticks(range(1, 6), [f"pair {i}" for i in range(1, 6)])
    short.set_ylim(0, 9)
    short.set_ylabel("eMSPC (ms/chunk) - lower is better")
    short.set_title("6,400 chunks: v5.7 wins 5/5 alternating AB/BA pairs", fontsize=10, loc="left")
    short.legend(frameon=False, loc="lower right")
    sustained = [r for r in rows if r["mosaic_tile"] == "16"]
    for i, row in enumerate(sustained):
        cps = float(row["cps"])
        large.bar(i, cps, width=0.55, color=colors[row["scheduler"]], zorder=3)
        large.annotate(f"{cps:.2f} CPS\n{float(row['emspc']):.3f} eMSPC", (i, cps + 4),
                       ha="center", fontsize=9, color=INK_SECONDARY)
    large.set_xticks(range(len(sustained)), [r["scheduler"].replace("orion", "v") for r in sustained])
    large.set_ylim(0, 190)
    large.set_ylabel("Chunks per second - higher is better")
    large.set_title("65,536 chunks: one pair, supporting evidence", fontsize=10, loc="left")
    for ax in (short, large):
        ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle("#80: v5.6/v5.7 replication, 2026-10-31", fontsize=14, x=0.05, ha="left")
    fig.text(0.05, 0.01, "16 GiB pretouched ParallelGC, 7 configured workers, maxinflight=16, pressure=0.3, seed 69.\n"
             "C1GC inactive at 6,400 chunks; both large runs arm at 13,760 completions and persist 62,464 chunks.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.09, 1, 0.92))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_orion_v5_evolution(out_path):
    with (HERE / "leaderboard_entries.csv").open(newline="") as f:
        lb = list(csv.DictReader(f))
    with (HERE / "orion_results.csv").open(newline="") as f:
        res = list(csv.DictReader(f))
    # The v5.9 points in #83 are 26.1.1 runs. Keep the new 26.3 controls separate.
    new_labels = {r["label"] for r in res if r["config"].startswith("o510_")}
    lb = [r for r in lb if r["run_label"] not in new_labels]
    with (HERE / "orion52_results.csv").open(newline="") as f:
        r52 = list(csv.DictReader(f))
    with (HERE / "orion59_runs.csv").open(newline="") as f:
        r59 = list(csv.DictReader(f))

    def med(vals):
        return float(np.median(vals)) if vals else None

    def lb_emspc(pred):
        return med([float(r["total_ms"]) / float(r["chunks"]) for r in lb if pred(r)])

    def res_lat(sched, chunks):
        rows = [
            r for r in res
            if r["scheduler"] == sched and int(r["chunks"]) == chunks
            and not r["config"].startswith("o510_")
            and "ablat" not in r["label"].lower() and "window 64" not in r["label"].lower()
        ]
        if sched == "orion5.9" and chunks == 65536:
            rows = [r for r in rows if not r["config"].startswith("mc263_")]
        return med([float(r["mspc_p50"]) for r in rows]), med([float(r["mspc_p99"]) for r in rows])

    stages = [
        {
            "key": "v5.0", "label": "v5.0\n(#62)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5" and r["chunks"] == "6400"),
            "e16": None, "e32": None,
            "lat": res_lat("orion5", 6400), "lat_scale": "6.4k",
            "note": "Parallel steps; OOM/hang at 65k",
        },
        {
            "key": "v5.1", "label": "v5.1\n(#66)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.1" and r["chunks"] == "6400"),
            "e16": None, "e32": None,
            "lat": res_lat("orion5.1", 6400), "lat_scale": "6.4k",
            "note": "SIMD density batches; OOM/hang at 65k",
        },
        {
            "key": "v5.2", "label": "v5.2\n(#67)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.2" and r["chunks"] == "6400"),
            "e16": None, "e32": None,
            "lat": (
                med([float(r["mspc_p50"]) for r in r52 if r["mode"] == "optimized"]),
                med([float(r["mspc_p99"]) for r in r52 if r["mode"] == "optimized"]),
            ),
            "lat_scale": "6.4k",
            "note": "Perlin kernel; OOM/hang at 65k",
        },
        {
            "key": "v5.3", "label": "v5.3\n(#68)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.3" and r["chunks"] == "6400"),
            "e16": None, "e32": None,
            "lat": res_lat("orion5.3", 6400), "lat_scale": "6.4k",
            "note": "4 alloc fixes (-28% YGC); OOM/hang at 65k",
        },
        {
            "key": "v5.4", "label": "v5.4\n(#69)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.4" and r["chunks"] == "6400"),
            "e16": lb_emspc(lambda r: r["engine"] == "Orion v5.4" and r["chunks"] == "65536"),
            "e32": None,
            "lat": res_lat("orion5.4", 65536), "lat_scale": "65.5k",
            "note": "C1GC + batched settle: survives 65k",
        },
        {
            "key": "v5.5", "label": "v5.5\n(#70)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.5" and r["chunks"] == "6400"),
            "e16": lb_emspc(lambda r: r["engine"] == "Orion v5.5" and r["chunks"] == "65536"),
            "e32": None,
            "lat": res_lat("orion5.5", 65536), "lat_scale": "65.5k",
            "note": "Usage gate + poll drain + LZ4 (0 fastutil races)",
        },
        {
            "key": "v5.6", "label": "v5.6\n(#73)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.6" and r["chunks"] == "6400"),
            "e16": lb_emspc(lambda r: r["engine"] == "Orion v5.6" and r["chunks"] == "65536"),
            "e32": None,
            "lat": res_lat("orion5.6", 65536), "lat_scale": "65.5k",
            "note": "16-in-flight + 0.3 gate: p50 -76%, p99 -70%",
        },
        {
            "key": "v5.7", "label": "v5.7\n(#74)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.7" and r["chunks"] == "6400"),
            "e16": lb_emspc(lambda r: r["engine"] == "Orion v5.7" and r["chunks"] == "65536"),
            "e32": None,
            "lat": res_lat("orion5.7", 65536), "lat_scale": "65.5k",
            "note": "Cell-batched density fill (bit-exact 30/30)",
        },
        {
            "key": "v5.8", "label": "v5.8\n(#82)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.8" and r["chunks"] == "6400"),
            "e16": lb_emspc(lambda r: r["engine"] == "Orion v5.8" and r["chunks"] == "65536"),
            "e32": lb_emspc(lambda r: "v5.8 + poll-thread fix" in r["run_label"] and r["chunks"] == "262144"),
            "lat": res_lat("orion5.8", 65536), "lat_scale": "65.5k",
            "note": "Server-task drain: 65k live 11.7->1.9 GB; reaches 262k",
        },
        {
            "key": "v5.9 (26.1.1)", "label": "v5.9\n26.1.1\n(#83)",
            "e5": lb_emspc(lambda r: r["engine"] == "Orion v5.9" and r["chunks"] == "6400"),
            "e16": lb_emspc(lambda r: r["engine"] == "Orion v5.9" and r["chunks"] == "65536"),
            "e32": lb_emspc(lambda r: r["engine"] == "Orion v5.9" and r["chunks"] == "262144"),
            "lat": (
                med([float(r["mspc_p50"]) for r in r59 if r["block"] == "fin16" and r["build"] == "v5.9"]),
                med([float(r["mspc_p99"]) for r in r59 if r["block"] == "fin16" and r["build"] == "v5.9"]),
            ),
            "lat_scale": "65.5k",
            "note": "Greedy lock + queue resort + poll thread: 0 stalls @ 262k",
        },
        {
            "key": "v5.9 (26.3)*", "label": "v5.9\n26.3*\n(#87)",
            "e5": lb_emspc(lambda r: r["engine"] == "Experiment" and "26.3 ported orion5.9" in r["run_label"] and r["chunks"] == "6400"),
            "e16": lb_emspc(lambda r: r["engine"] == "Experiment" and "26.3 ported orion5.9" in r["run_label"] and r["chunks"] == "65536"),
            "e32": None,
            "lat": (
                med([float(r["mspc_p50"]) for r in res if r["config"] == "mc263_o59_port_t16"]),
                med([float(r["mspc_p99"]) for r in res if r["config"] == "mc263_o59_port_t16"]),
            ),
            "lat_scale": "65.5k",
            "note": "26.3 port + MaterialSystem: 0/256 diffs, C1GC+LZ4, reload ok",
        },
    ]

    fig, (ax_e, ax_l, ax_n) = plt.subplots(
        1, 3, figsize=(16.5, 6.2), gridspec_kw={"width_ratios": [1.35, 0.9, 0.95]},
    )

    # Panel 1: eMSPC across v5.x (6,400 / 65,536 / 262,144 chunks)
    x = np.arange(len(stages))
    w = 0.36
    for i, s in enumerate(stages):
        b5 = ax_e.bar(i - w / 2, s["e5"], width=w, color=SERIES[0], zorder=3,
                      label="6,400 chunks (tile 5, median)" if i == 0 else None)
        ax_e.text(i - w / 2, s["e5"] + 0.14, f"{s['e5']:.2f}", ha="center", va="bottom",
                  fontsize=7.3, color=INK_PRIMARY, rotation=90)
        if s["e16"] is not None:
            c16 = SERIES[2] if i < len(stages) - 1 else "#0e8a5c"
            ax_e.bar(i + w / 2, s["e16"], width=w, color=c16, zorder=3,
                     label="65,536 chunks (tile 16, median)" if i == 4 else None)
            ax_e.text(i + w / 2, s["e16"] + 0.14, f"{s['e16']:.2f}", ha="center", va="bottom",
                      fontsize=7.3, color=INK_PRIMARY, rotation=90)
        else:
            ax_e.scatter([i + w / 2], [0.45], marker="x", s=45, color="#c0392b", linewidths=1.8, zorder=4,
                         label="65,536 chunks: OOM / hang (pre-C1GC)" if i == 0 else None)
        if s["e32"] is not None:
            ax_e.scatter([i + w / 2], [s["e32"]], marker="D", s=42, color=SERIES[1], edgecolor=SURFACE,
                         linewidth=0.8, zorder=5,
                         label="262,144 chunks (tile 32, n=1)" if i == 8 else None)

    ax_e.axvline(len(stages) - 1.5, color=BASELINE, linestyle="--", linewidth=1.1, zorder=2)
    ax_e.text(len(stages) - 1.65, 10.7, "MC 26.1.1", ha="right", va="top", fontsize=8, color=INK_MUTED)
    ax_e.text(len(stages) - 1.35, 10.7, "MC 26.3*", ha="left", va="top", fontsize=8, color=INK_MUTED)
    ax_e.set_xticks(x)
    ax_e.set_xticklabels([s["label"] for s in stages], fontsize=7.8)
    ax_e.set_ylim(0, 13.0)
    ax_e.set_ylabel("Effective MSPC (ms/chunk) — lower is better", fontsize=9)
    ax_e.set_title("A. Effective MSPC across Orion v5.x", loc="left", fontsize=10.5, color=INK_PRIMARY, pad=8)
    ax_e.legend(frameon=False, fontsize=7.5, loc="upper left", ncol=2, columnspacing=1.0)
    ax_e.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)
    for sp in ("top", "right"):
        ax_e.spines[sp].set_visible(False)

    # Panel 2: p50 -> p99 latency range (log scale), top-to-bottom
    y = np.arange(len(stages))
    for i, s in enumerate(stages):
        p50, p99 = s["lat"]
        col = BASELINE if s["e16"] is None else (SERIES[2] if i < len(stages) - 1 else SERIES[1])
        ax_l.plot([p50, p99], [i, i], color=col, linewidth=3.0, zorder=2)
        ax_l.scatter([p50], [i], color=SERIES[0], s=36, zorder=4, label="p50 latency" if i == 0 else None)
        ax_l.scatter([p99], [i], color="#c0392b", s=36, zorder=4, label="p99 latency" if i == 0 else None)
        ax_l.text(p50 * 0.90, i, f"{p50:.0f}", ha="right", va="center", fontsize=7.5, color=INK_SECONDARY)
        ax_l.text(p99 * 1.12, i, f"{p99:.0f} ({s['lat_scale']})", ha="left", va="center", fontsize=7.5, color=INK_SECONDARY)

    ax_l.set_xscale("log")
    ax_l.set_xlim(25, 18000)
    ax_l.xaxis.set_major_formatter(mticker.ScalarFormatter())
    ax_l.set_xticks([50, 100, 250, 500, 1000, 2500, 5000])
    ax_l.set_yticks(y)
    ax_l.set_yticklabels([s["key"] for s in stages], fontsize=8.2)
    ax_l.invert_yaxis()
    ax_l.set_xlabel("Chunk latency p50 -> p99 (ms, log scale)", fontsize=9)
    ax_l.set_title("B. Tail latency (ms)", loc="left", fontsize=10.5, color=INK_PRIMARY, pad=8)
    ax_l.legend(frameon=False, fontsize=7.8, loc="upper left")
    ax_l.grid(axis="x", color=GRIDLINE, linewidth=0.8, zorder=0)
    for sp in ("top", "right"):
        ax_l.spines[sp].set_visible(False)

    # Panel 3: Reliability & memory milestone column aligned row-for-row with Panel B
    ax_n.set_xlim(0, 1)
    ax_n.set_ylim(len(stages) - 0.5, -0.5)
    ax_n.axis("off")
    ax_n.set_title("C. Reliability & scale milestones", loc="left", fontsize=10.5, color=INK_PRIMARY, pad=8)
    for i, s in enumerate(stages):
        bg = "#f3f2ee" if i % 2 == 0 else SURFACE
        ax_n.axhspan(i - 0.44, i + 0.44, color=bg, zorder=0)
        weight = "bold" if s["key"] in ("v5.4", "v5.6", "v5.8", "v5.9 (26.1.1)", "v5.9 (26.3)*") else "normal"
        color = INK_PRIMARY if weight == "bold" else INK_SECONDARY
        ax_n.text(0.02, i, s["note"], ha="left", va="center", fontsize=8.0, fontweight=weight, color=color)

    fig.suptitle(
        "Orion v5.x evolution: eMSPC fell 48% (8.81 -> 4.58 ms/chunk on 26.1.1; 4.22 on 26.3*) while scaling to 262k chunks",
        fontsize=12.5, x=0.03, ha="left", color=INK_PRIMARY, y=0.97,
    )
    fig.text(
        0.03, 0.012,
        "Left: median eMSPC across leaderboard runs (16 GiB ParallelGC, 7 workers, seed 69). "
        "*MC 26.3 has updated worldgen content and native TERRAIN/DensityVolume (~9% run-to-run box noise).",
        fontsize=8.2, color=INK_SECONDARY,
    )
    fig.tight_layout(rect=(0.0, 0.04, 1.0, 0.92))
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_profile88(throughput_path, stage_path):
    with (HERE / "profile88_ab_runs.csv").open(newline="") as f:
        ab = list(csv.DictReader(f))
    with (HERE / "profile88_jfr_stages.csv").open(newline="") as f:
        stages = list(csv.DictReader(f))
    with (HERE / "profile88_jfr_hotframes.csv").open(newline="") as f:
        frames = list(csv.DictReader(f))

    # Chart 1: Interleaved A/B CPS + worker/fill CPU-seconds (Tile 5 & Tile 16)
    fig, (ax_cps, ax_cpu) = plt.subplots(1, 2, figsize=(12.2, 4.9))
    groups = [("Tile 5 (6,400, n=3)", "5"), ("Tile 16 (65,536, n=1)", "16")]
    x = np.arange(len(groups))
    w = 0.34
    for idx, (ver, color, label) in enumerate((("26.1.1", BASELINE, "MC 26.1.1"), ("26.3", SERIES[0], "MC 26.3"))):
        means, offsets = [], (idx - 0.5) * w
        for gi, (_, tile) in enumerate(groups):
            vals = [float(r["cps"]) for r in ab if r["tile"] == tile and r["version"] == ver]
            means.append(np.mean(vals))
            if len(vals) > 1:
                ax_cps.scatter([gi + offsets] * len(vals), vals, color=INK_PRIMARY, s=18, zorder=5)
        bars = ax_cps.bar(x + offsets, means, width=w, color=color, label=label, zorder=3)
        for gi, (bar, m) in enumerate(zip(bars, means)):
            vals = [float(r["cps"]) for r in ab if r["tile"] == groups[gi][1] and r["version"] == ver]
            y_text = max(vals) + 5 if len(vals) > 1 else m + 5
            ax_cps.text(bar.get_x() + bar.get_width() / 2, y_text, f"{m:.1f}", ha="center", va="bottom",
                        fontsize=8.5, color=INK_PRIMARY)
    ax_cps.set_xticks(x, [g[0] for g in groups])
    ax_cps.set_ylim(0, 275)
    ax_cps.set_ylabel("Chunks per second — higher is better")
    ax_cps.set_title("A. Same-session interleaved throughput (CPS)", loc="left", fontsize=10.5)
    ax_cps.legend(frameon=False, loc="upper left")
    ax_cps.grid(axis="y", color=GRIDLINE, linewidth=0.8, zorder=0)

    # Panel B: Tile 16 CPU breakdown by thread group
    cpu_cats = [("worker_cpu_s", "Workers"), ("gc_cpu_s", "GC"), ("io_cpu_s", "IO/C1GC"),
                ("jit_cpu_s", "JIT"), ("poll_cpu_s", "Poll")]
    y = np.arange(len(cpu_cats))
    h = 0.34
    t16 = {r["version"]: r for r in ab if r["tile"] == "16"}
    for idx, (ver, color, label) in enumerate((("26.1.1", BASELINE, "MC 26.1.1"), ("26.3", SERIES[0], "MC 26.3"))):
        vals = [float(t16[ver][col]) for col, _ in cpu_cats]
        bars = ax_cpu.barh(y + (idx - 0.5) * h, vals, height=h, color=color, label=label, zorder=3)
        for bar, val in zip(bars, vals):
            ax_cpu.text(val + 18, bar.get_y() + bar.get_height() / 2, f"{val:.0f}s", va="center",
                        fontsize=8.2, color=INK_SECONDARY)
    ax_cpu.set_yticks(y, [c[1] for c in cpu_cats])
    ax_cpu.invert_yaxis()
    ax_cpu.set_xlim(0, 2250)
    ax_cpu.set_xlabel("Measured CPU-seconds during fill (Tile 16)")
    ax_cpu.set_title("B. Tile 16 CPU-seconds by thread group (-11.5% worker CPU)", loc="left", fontsize=10.5)
    ax_cpu.legend(frameon=False, loc="lower right")
    ax_cpu.grid(axis="x", color=GRIDLINE, linewidth=0.8, zorder=0)

    for ax in (ax_cps, ax_cpu):
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    fig.suptitle("#88: MC 26.3 runs 10-11% faster than 26.1.1 because workers do ~11% less CPU work",
                 fontsize=12.5, x=0.04, ha="left")
    fig.text(0.04, 0.01, "Orion v5.9, 16 GiB pretouched ParallelGC, 7 workers, 32 in flight, seed 69, Corretto 25.0.4.1.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.04, 1, 0.92))
    fig.savefig(throughput_path, dpi=150)
    plt.close(fig)

    # Chart 2: Tile 5 subsystem worker CPU-s (26.1.1 vs 26.3) + Tile 16 26.3 top leaf frames
    fig, (ax_sub, ax_hot) = plt.subplots(1, 2, figsize=(13.2, 5.4), gridspec_kw={"width_ratios": [1.0, 1.05]})
    sub_order = [
        "Density / Noise eval", "Surface / Material", "Terrain container / Heightmap",
        "Features", "Aquifer", "Biomes", "other", "Light", "Scheduler / FJP", "Carvers", "Structures",
    ]
    by_lv = {(r["label"], r["subsystem"]): float(r["est_worker_cpu_s"]) for r in stages}
    ys = np.arange(len(sub_order))
    v2611 = [by_lv.get(("jfr_t5_mc2611", s), 0.0) for s in sub_order]
    v263 = [by_lv.get(("jfr_t5_mc263", s), 0.0) for s in sub_order]
    ax_sub.barh(ys - 0.18, v2611, height=0.34, color=BASELINE, label="MC 26.1.1 (215.3s)", zorder=3)
    ax_sub.barh(ys + 0.18, v263, height=0.34, color=SERIES[0], label="MC 26.3 (186.4s)", zorder=3)
    for i, (a, b) in enumerate(zip(v2611, v263)):
        diff = b - a
        sign = "+" if diff >= 0 else ""
        ax_sub.text(max(a, b) + 1.0, i, f"{b:.1f}s ({sign}{diff:.1f}s)", va="center", fontsize=7.6, color=INK_SECONDARY)
    ax_sub.set_yticks(ys, sub_order, fontsize=8.2)
    ax_sub.invert_yaxis()
    ax_sub.set_xlim(0, 98)
    ax_sub.set_xlabel("Estimated worker CPU-seconds (Tile 5 JFR share x worker CPU)")
    ax_sub.set_title("A. Tile 5 worker CPU budget: 26.1.1 vs 26.3", loc="left", fontsize=10.5)
    ax_sub.legend(frameon=False, loc="lower right")
    ax_sub.grid(axis="x", color=GRIDLINE, linewidth=0.8, zorder=0)

    top_leaf = [r for r in frames if r["label"] == "jfr_t16_mc263" and r["kind"] == "leaf"][:14]
    yh = np.arange(len(top_leaf))
    hvals = [float(r["est_worker_cpu_s"]) for r in top_leaf]
    hnames = [".".join(r["method"].split(".")[-2:]) for r in top_leaf]
    ax_hot.barh(yh, hvals, height=0.62, color=SERIES[1], zorder=3)
    for i, (val, r) in enumerate(zip(hvals, top_leaf)):
        ax_hot.text(val + 3.0, i, f"{val:.0f}s ({float(r['share_pct']):.1f}%)", va="center", fontsize=7.6, color=INK_SECONDARY)
    ax_hot.set_yticks(yh)
    ax_hot.set_yticklabels(hnames, fontsize=8.0, parse_math=False)
    ax_hot.invert_yaxis()
    ax_hot.set_xlim(0, 315)
    ax_hot.set_xlabel("Estimated worker CPU-seconds (Tile 16, 1,692.8s total)")
    ax_hot.set_title("B. 26.3 Tile 16 top worker leaf frames (next targets)", loc="left", fontsize=10.5)
    ax_hot.grid(axis="x", color=GRIDLINE, linewidth=0.8, zorder=0)

    for ax in (ax_sub, ax_hot):
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    fig.suptitle("#88: Where the 26.3 savings came from — and where 26.3's remaining CPU sits",
                 fontsize=12.5, x=0.03, ha="left")
    fig.text(0.03, 0.01, "Note: OreVeinRule moved from 26.1.1 Noise into 26.3 MaterialSystem (+6.2s Surface/Material, -19.8s Density/Noise).",
             fontsize=8.3, color=INK_SECONDARY)
    fig.tight_layout(rect=(0, 0.04, 1, 0.92))
    fig.savefig(stage_path, dpi=150)
    plt.close(fig)


def _orion510_rows(name):
    with (HERE / f"orion510_{name}.csv").open(newline="") as f:
        return list(csv.DictReader(f))


def _orion510_axes(ax):
    ax.grid(axis="y", color=GRIDLINE, lw=0.7, zorder=0)
    ax.set_axisbelow(True)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(length=0, pad=6, labelsize=9)
    ax.yaxis.label.set_size(9)
    ax.xaxis.label.set_size(9)


def plot_orion510_pressure(path):
    progress = _orion510_rows("progress")
    seconds = _orion510_rows("seconds")
    fig, (chunks, cpu) = plt.subplots(1, 2, figsize=(12.2, 4.75))
    for ax in (chunks, cpu):
        _orion510_axes(ax)
    for arm, name, color in (("base", "30% threshold", SERIES[1]), ("early", "Immediate", SERIES[0])):
        for n in (1, 2):
            rows = [r for r in progress if r["label"] == f"pressure_t16_r{n}_{arm}"]
            rows = [r for r in rows if 24_000 < int(r["completed"]) < 35_000]
            chunks.plot([int(r["completed"]) for r in rows], [int(r["interval_ms"]) / 1e3 for r in rows],
                        color=color, lw=1.65, marker="o" if n == 1 else "s", markersize=3.8,
                        alpha=1 if n == 1 else 0.63, label=name if n == 1 else None)
    chunks.set(ylim=(0, 25), xlabel="Completed chunks", ylabel="Seconds per 655 chunks")
    chunks.xaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
    chunks.set_title("Two pairs at the same coordinates", loc="left", pad=11, fontsize=11)
    chunks.legend(frameon=False, fontsize=9, loc="upper right")
    chunks.text(29_000, 21.4, "22.0–22.7 s", ha="right", color=SERIES[1], fontsize=9.5)
    chunks.text(30_500, 4.3, "2.4–2.5 s", ha="left", color=SERIES[0], fontsize=9.5)

    profile = "baseline_jfr_t16"
    timing = {int(r["completed"]): int(r["elapsed_ms"]) / 1e3 for r in progress if r["label"] == profile}
    trace = [r for r in seconds if r["label"] == profile and 98 <= int(r["second"]) <= 161]
    cpu.axvspan(timing[28_820], timing[29_475], facecolor=SERIES[1], alpha=0.10)
    for key, name, color in (("worker", "Worldgen workers", SERIES[0]), ("io", "I/O and C1GC", SERIES[1])):
        cpu.plot([int(r["second"]) for r in trace], [int(r[key]) for r in trace], label=name, color=color, lw=1.7)
    cpu.set(xlabel="Seconds since fill started", ylabel="JFR execution samples per second", ylim=(0, 560))
    cpu.set_title("Activity as the 30% threshold trips", loc="left", pad=11, fontsize=11)
    cpu.legend(frameon=False, fontsize=9, ncol=2, loc="upper center")
    fig.suptitle("#90   Late reclamation pauses generation near chunk 29,000", x=0.03, ha="left", fontsize=14)
    fig.text(0.03, 0.034, "Minecraft 26.3   /   Orion 5.9   /   65,536 chunks   /   7 workers   /   16 GiB ParallelGC"
             "      •      The shaded interval covers 28,820 to 29,475 completions in a separate recording.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(0.01, 0.071, 0.99, 0.92), w_pad=2.3)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_terrain(path):
    rows = {r["label"]: r for r in _orion510_rows("runs")}
    groups = [
        ("ablate", "full", "First snapshot", [
            ("noVolume", "Volume noise"), ("noMaterial", "Material rules"),
            ("noHeight", "Heightmap skip"), ("noSolid", "Single-block write"),
            ("noAquifer", "Aquifer scratch")]),
        ("isolate", "all", "Second snapshot", [
            ("noGrid", "Aquifer distances"), ("noClimate", "Climate index"),
            ("noPool", "Buffer return"), ("noOre", "Ore scratch")]),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(11.6, 4.8), sharex=True)
    for ax, (tag, reference, title, tests) in zip(axes, groups):
        _orion510_axes(ax)
        ax.grid(False, axis="y")
        ax.grid(axis="x", color=GRIDLINE, lw=0.7)
        ax.axvline(0, color=INK_SECONDARY, lw=0.85)
        ax.set(yticks=range(len(tests)), yticklabels=[name for _, name in tests],
               xlabel="Worker CPU seconds saved", xlim=(-55, 95), ylim=(4.5, -0.5))
        ax.tick_params(axis="y", colors=INK_SECONDARY)
        ax.set_title(title, loc="left", fontsize=11, pad=13)
        for i, (arm, _) in enumerate(tests):
            values = []
            for n in (1, 2):
                prefix = f"{tag}_t16_r{n}_"
                values.append(float(rows[prefix + arm]["worker_cpu_s"])
                              - float(rows[prefix + reference]["worker_cpu_s"]))
            ax.plot(values, [i, i], color=BASELINE, lw=1.5, zorder=2)
            for j, (x, marker) in enumerate(zip(values, ("o", "s"))):
                ax.scatter(x, i, color=SERIES[j], marker=marker, s=47, edgecolors=SURFACE,
                           linewidths=.9, zorder=3, label=f"Round {j+1}" if i == 0 else None)
    axes[1].legend(loc="lower right", frameon=False, ncol=2, fontsize=9, columnspacing=1)
    fig.suptitle("#91   Which changes saved CPU in both rounds?", x=.028, ha="left", fontsize=14)
    fig.text(.028, .89, "Each point compares the same build with one switch off and on. Negative values mean the change cost CPU.",
             fontsize=9.5, color=INK_SECONDARY)
    fig.text(.028, .024, "Minecraft 26.3   /   65,536 chunks   /   7 configured workers   /   C1GC pressure 0   /   Reversed order in round 2. "
             "The two snapshots have different controls.", fontsize=8.6, color=INK_SECONDARY)
    fig.tight_layout(rect=(.014, .065, .99, .87), w_pad=2.5)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_sweep(path):
    tests = [
        ("core", "5.10 control"), ("shape", "Cells and structures"), ("spans", "Air and rock runs"),
        ("points", "Single-point Perlin"), ("region", "Native region cache"), ("simd", "Eight-lane noise"),
        ("strata", "Cells, structures and runs"), ("full", "All five experiments"),
    ]
    runs = {r["label"]: r for r in _orion510_rows("runs") if r["label"].startswith("sweep_t16_")}
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 5.25), sharey=True)
    for ax, field, scale, title in [
        (axes[0], "cps", 1, "Chunks per second"),
        (axes[1], "jvm_worker_bytes", 1e9, "Worker allocation, GB"),
    ]:
        _orion510_axes(ax)
        ax.grid(False, axis="y")
        ax.grid(axis="x", color=GRIDLINE, lw=.7)
        ax.set_title(title, loc="left", fontsize=11, pad=10)
        ax.set(yticks=range(len(tests)), yticklabels=[label for _, label in tests], ylim=(7.5, -.5))
        ax.tick_params(axis="y", colors=INK_SECONDARY)
        ax.axhspan(5.55, 6.45, color=SERIES[0], alpha=.09, lw=0)
        for i, (name, _) in enumerate(tests):
            values = [float(runs[f"sweep_t16_r{r}_{name}"][field]) / scale for r in (1, 2)]
            for r, (v, offset, marker) in enumerate(zip(values, (-.125, .125), ("o", "s"))):
                ax.scatter(v, i + offset, color=SERIES[r], marker=marker, s=36, linewidths=.65,
                           edgecolors=SURFACE, zorder=3, label=f"Round {r+1}" if i == 0 else None)
        if field == "cps":
            ax.margins(x=.1)
        else:
            ax.set_xlim(left=0)
    fig.suptitle("#91   What changed when the experiments ran together?", x=.023, y=.988, ha="left", fontsize=14)
    fig.legend(*axes[0].get_legend_handles_labels(), ncol=2, loc="upper left", bbox_to_anchor=(.015, .928),
               fontsize=9, frameon=False)
    fig.text(.023, .027, "65,536 chunks per JVM   /   The highlighted combination uses the first two changes. "
             "Both rounds used the same 5.10 build with immediate reclamation.", fontsize=8.7, color=INK_SECONDARY)
    fig.tight_layout(rect=(.01, .065, .99, .86), w_pad=2.2)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_edge_light(path):
    rows = _orion510_rows("edge_light")
    samples = [r for r in rows if int(r["chunks"]) == 256]
    before = [r for r in samples if not int(r["boundaryLights"] or 0)]
    after = [r for r in samples if int(r["boundaryLights"] or 0)]
    reference, = {int(r["skylight"]) for r in rows if int(r["chunks"]) == 1024}
    labels = {r["label"] for r in before}
    counts = np.zeros((16, 16))
    for r in _orion510_rows("edge_positions"):
        if r["label"] in labels:
            counts[int(r["z"]) + 306, int(r["x"]) + 306] += int(r["light_diff"])
    changed = np.count_nonzero(counts)
    fig, (square, level) = plt.subplots(1, 2, figsize=(11.6, 4.85), width_ratios=(1, 1.45))
    fig.suptitle("#93   Light entering from outside the requested square", x=.023, y=.985,
                 ha="left", fontsize=14)
    square.set_title(f"Without the ring    /    {changed} chunks differ", loc="left", pad=12, fontsize=10.5)
    colors = LinearSegmentedColormap.from_list("light", ["#e5ebf2", SERIES[1]])
    square.imshow(counts, cmap=colors, vmin=0, vmax=len(before), interpolation="none")
    ticks = [0, 5, 10, 15]
    for axis in (square.xaxis, square.yaxis):
        axis.set_ticks(ticks, labels=[str(i - 306) for i in ticks])
        axis.set_ticks(np.arange(-.5, 16), minor=True)
    square.tick_params(which="both", length=0, pad=5, labelsize=8.5)
    square.grid(False)
    square.grid(which="minor", color="white", lw=1.25)
    square.spines[:].set_visible(False)
    square.set_xlabel("Chunk X", fontsize=9)
    square.set_ylabel("Chunk Z", fontsize=9)
    square.scatter(15, 2, s=42, color=INK_PRIMARY, edgecolor="white", linewidth=1.2, zorder=4)
    _orion510_axes(level)
    level.set_title("Sky light at one opening on the marked chunk's east edge", loc="left",
                    pad=12, fontsize=10.5)
    level.set_ylim(0, 15.5)
    level.set_yticks([0, 3, 5, 8, 10, 13, 15])
    level.set_ylabel("Stored sky light level")
    level.axhline(reference, color=INK_SECONDARY, ls="--", lw=1.2)
    level.text(0, reference + .55, f"Interior of the larger square   /   {reference}",
               color=INK_SECONDARY, fontsize=9)
    for offset, group, color in [(0, before, SERIES[1]), (len(before) + 2, after, SERIES[0])]:
        level.scatter(np.arange(len(group)) + offset, [int(r["skylight"]) for r in group],
                      color=color, s=39, edgecolor="white", linewidth=.7, zorder=4)
    level.set_xticks([(len(before) - 1) / 2, len(before) + 2 + (len(after) - 1) / 2],
                     [f"Without ring   /   {len(before)} runs", f"With ring   /   {len(after)} runs"])
    level.axvline(len(before) + .5, color=GRIDLINE, lw=1)
    fig.text(.023, .025, "Orange squares mark saved light differences from the larger world. "
             "Each dot is one fresh JVM at block (−4641, 60, −4852), seed 69.", fontsize=8.7, color=INK_SECONDARY)
    fig.tight_layout(rect=(.01, .07, .99, .965), w_pad=2.2)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_boundary(path):
    runs = {r["label"]: r for r in _orion510_rows("runs")}
    fig, (size, writes) = plt.subplots(1, 2, figsize=(11.9, 4.55), width_ratios=(1.15, 1))
    for ax in size, writes:
        _orion510_axes(ax)
    size.axhline(0, color=INK_SECONDARY, lw=.9)
    size.set(xticks=range(3), xticklabels=["25,600", "30,976", "36,864"], ylim=(-13, 14),
             xlabel="Target chunks", ylabel="Time saved by starting immediately")
    size.set_title("5.10    /    Immediate vs 30% old-gen trigger", loc="left", pad=13, fontsize=10.5)
    size.yaxis.set_major_formatter(mticker.PercentFormatter(xmax=100, decimals=0))
    for i, tile in enumerate((10, 11, 12)):
        for n, offset in ((1, -.16), (2, .16)):
            group = f"boundary_t{tile}_r{n}_"
            left, right = (int(runs[group + arm]["total_ms"]) for arm in ("defer", "early"))
            gain = 100 * (1 - right / left)
            size.bar(i + offset, gain, .28, color=SERIES[0] if gain > 0 else SERIES[1],
                     alpha=1 if n == 1 else .7)
            size.text(i + offset, gain + (1 if gain > 0 else -1.1), f"{gain:+.1f}%",
                      ha="center", va="center", fontsize=9)
    writes.set_title("5.9    /    Storage flush requests at 65,536", loc="left", pad=13, fontsize=10.5)
    writes.set(xticks=[0, 1], xticklabels=["DSYNC off", "DSYNC on"], ylabel="Requests on vda",
               ylim=(0, 275_000), xlim=(-.55, 1.55))
    writes.yaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
    for i, arm in enumerate(("async", "sync")):
        for n, offset in ((1, -.16), (2, .16)):
            count = int(runs[f"disk_t16_r{n}_{arm}"]["disk_flushes"])
            writes.bar(i + offset, count, .28, color=SERIES[i], alpha=1 if n == 1 else .7)
            writes.text(i + offset, count + 6700, f"{count:,}", fontsize=9, ha="center")
    fig.suptitle("#94   When to reclaim chunks and what synchronous writes cost",
                 fontsize=14, x=.027, ha="left")
    fig.text(.027, .881, "Each group shows rounds 1 and 2. The 30% trigger fired only at 36,864 chunks in the size sweep.",
             fontsize=9.5, color=INK_SECONDARY)
    fig.text(.027, .028, "Minecraft 26.3   /   16 GiB ParallelGC   /   7 workers   /   Before the poller fix. "
             "Device counts cover the entire VM during generation and flush.", fontsize=8.6, color=INK_SECONDARY)
    fig.tight_layout(rect=(.014, .075, .99, .86), w_pad=2.3)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_threshold(path):
    names = {"overworld": "Overworld", "the_nether": "Nether", "the_end": "End"}
    pairs = {}
    for row in _orion510_rows("runs"):
        if row["build"] != "confirmation" or not row["label"].startswith("threshold_"):
            continue
        case = (row["dimension"], int(row["chunks"]))
        rep, arm = row["label"].rsplit("_", 2)[1:]
        pairs.setdefault(case, {}).setdefault(rep, {})[arm] = row
    cases = sorted(pairs, key=lambda c: (list(names).index(c[0]), c[1]))
    fig, (timing, trigger) = plt.subplots(1, 2, figsize=(12, 2.35 + .48 * len(cases)),
                                          gridspec_kw={"width_ratios": [1.5, 1]}, sharey=True)
    for ax in (timing, trigger):
        _orion510_axes(ax)
        ax.grid(False, axis="y")
        ax.grid(True, axis="x", color=GRIDLINE, linewidth=.7)
        ax.xaxis.set_major_formatter(mticker.PercentFormatter(100, decimals=0))
    timing.set_title("Time saved by starting C1GC immediately", loc="left", pad=10, fontsize=11)
    trigger.set_title("When the 30% trigger fired", loc="left", pad=10, fontsize=11)
    timing.axvline(0, color=INK_SECONDARY, lw=1)
    timing.set_yticks(range(len(cases)), [f"{names[dim]}    {n:,}" for dim, n in cases])
    timing.set_ylim(len(cases) - .45, -.55)
    timing.xaxis.set_major_locator(mticker.MaxNLocator(7, integer=True))
    timing.set_xlabel("Share of elapsed time with the 30% trigger", labelpad=9)
    timing.margins(x=.12)
    trigger.set_xticks([0, 25, 50, 75, 100])
    trigger.set_xlim(-2, 122)
    trigger.set_xlabel("Share of target chunks completed", labelpad=9)
    for i, case in enumerate(cases):
        if i and case[0] != cases[i - 1][0]:
            for ax in (timing, trigger):
                ax.axhline(i - .5, color=GRIDLINE, linewidth=1)
        no_trigger = 0
        for rep, arms in sorted(pairs[case].items()):
            y = i - .13 if rep == "r1" else i + .13
            color = SERIES[0 if rep == "r1" else 1]
            late, early = arms["defer"], arms["early"]
            delta = 100 * (1 - int(early["total_ms"]) / int(late["total_ms"]))
            timing.plot([0, delta], [y, y], color=color, lw=1.8)
            timing.scatter(delta, y, color=color, s=30, zorder=3)
            start = int(late["armed_at"])
            if start >= 0:
                trigger.scatter(100 * start / case[1], y, color=color, s=30, zorder=3)
            else:
                no_trigger += 1
                missing_y = y
        if no_trigger:
            trigger.text(103, i if no_trigger == 2 else missing_y, "Never", fontsize=8.5,
                         va="center", color=INK_SECONDARY)
    fig.suptitle("#94   The cost of early reclamation depends on the dimension and size",
                 x=.025, y=.985, ha="left", fontsize=14)
    fig.text(.025, .89, "Minecraft 26.3   /   16 GiB ParallelGC with compact headers   /   "
             "Positive values favor starting immediately.", fontsize=9.5, color=INK_SECONDARY)
    for x, color, name in [(.785, SERIES[0], "Round 1"), (.88, SERIES[1], "Round 2")]:
        fig.text(x, .89, name, color=color, fontsize=9.5, weight="bold")
    fig.tight_layout(rect=(.014, .026, .99, .86), w_pad=2.6)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_release(path):
    pairs = [r for r in _orion510_rows("pairs")
             if r["base"].startswith(("final_t", "distance_t64_")) and r["build"] == "release"]
    by_size = {n: sorted((r for r in pairs if int(r["chunks"]) == n), key=lambda r: r["base"])
               for n in (6400, 65536, 262144, 1048576)}
    rates = [1000 * int(r["chunks"]) / int(r[k]) for r in pairs for k in ("base_ms", "candidate_ms")]
    low = max(25, int((min(rates) - 8) // 25) * 25)
    high = int((max(rates) + 32) // 25) * 25
    ticks = list(range(low, high + 1, 25))
    widths = [max(4, len(rows)) for rows in by_size.values()]
    fig, axes = plt.subplots(1, len(by_size), figsize=(13.4, 5.65), sharey=True, width_ratios=widths)
    for ax, (size, rows) in zip(axes, by_size.items()):
        _orion510_axes(ax)
        ax.set(ylim=(low, high), yticks=ticks, xlim=(.4, len(rows) + .6),
               xticks=range(1, len(rows) + 1))
        ax.set_title(f"{size:,} chunks", fontsize=11, pad=13)
        for n, row in enumerate(rows, start=1):
            values = [1000 * size / int(row[k]) for k in ("base_ms", "candidate_ms")]
            ax.plot([n, n], values, lw=1.5, color=BASELINE, zorder=2)
            for y, name, marker, color in zip(values, ("Orion 5.9", "Orion 5.10"), ("o", "s"), (SERIES[1], SERIES[0])):
                ax.scatter(n, y, marker=marker, color=color, s=56, zorder=3, edgecolors=SURFACE,
                           linewidths=.8, label=name if n == 1 else None)
    axes[0].set_ylabel("Chunks per second", labelpad=10)
    other = axes[-1].secondary_yaxis("right")
    other.set_yticks(ticks, [f"{1000 / t:.2f}" for t in ticks])
    other.set_ylabel("eMSPC", labelpad=10, fontsize=9)
    other.spines["right"].set_visible(False)
    other.tick_params(length=0, pad=8, labelsize=9)
    fig.suptitle("#92 and #96   Minecraft 26.3 throughput by run size", x=.028, y=.975, ha="left", fontsize=14)
    fig.text(.028, .882, "Each line connects two fresh JVMs. Orion 5.9 ran first in odd rounds and second in even rounds.",
             fontsize=9.5, color=INK_SECONDARY)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper right", bbox_to_anchor=(.978, .985),
               ncol=2, frameon=False, columnspacing=1, fontsize=10)
    fig.text(.5, .09, "Round within each size", ha="center", fontsize=9.5, color=INK_SECONDARY)
    fig.text(.028, .028, "Overworld   /   Seed 69   /   7 workers   /   32 in flight   /   16 GiB ParallelGC   /   "
             "Generation and C1GC flush included. World export and profiling off.", fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(.01, .12, .99, .86), w_pad=1.6)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_allocations(path):
    arms = [("stock", "5.9  ·  30%"), ("stream", "5.9  ·  Early"),
            ("copy", "5.10, full map  ·  30%"), ("copyEarly", "5.10, full map  ·  Early"),
            ("pagesLate", "5.10, pages  ·  30%"), ("pages", "5.10, pages  ·  Early")]
    records = {r["label"]: r for r in _orion510_rows("runs")
               if r["mode"] == "light" and r["label"].startswith("maps_t16_")}
    limit = int(max(int(r["jvm_worker_bytes"]) for r in records.values()) / 1e11 + 1.8) * 100
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.15), sharey=True)
    y = [6, 5, 3.5, 2.5, 1, 0]
    for n, ax in enumerate(axes, start=1):
        _orion510_axes(ax)
        ax.grid(False, axis="y")
        ax.grid(True, axis="x", color=GRIDLINE, lw=.7)
        ax.set_xlim(0, limit)
        ax.set_xticks(range(0, limit + 1, 200))
        ax.set_yticks(y, [label for _, label in arms], color=INK_SECONDARY)
        ax.set_title(f"Round {n}", loc="left", fontsize=10.5, pad=9)
        ax.set_xlabel("GB allocated by generation workers", labelpad=9)
        for j, (arm, _) in enumerate(arms):
            row = records[f"maps_t16_r{n}_{arm}"]
            total = int(row["jvm_worker_bytes"])
            clones = int(row["map_clone_bytes"])
            values = [int(row["sky_bytes"]), int(row["block_bytes"]),
                      int(row["top_bytes"]) + int(row["page_bytes"]), total - clones]
            offset = 0
            for count, color, name in zip(values, [*SERIES[:3], BASELINE],
                                          ["Sky light map", "Block light map", "Sky column tops and pages",
                                           "Other worker allocations"]):
                ax.barh(y[j], count / 1e9, left=offset / 1e9, color=color, height=.69,
                        label=name if not j else None)
                offset += count
            ax.text(total / 1e9 + 10, y[j], f"{total / 1e9:.1f}", va="center", fontsize=8.7)
    fig.suptitle("#91   Where the workers allocated memory", x=.025, ha="left", y=.99, fontsize=14)
    fig.legend(*axes[0].get_legend_handles_labels(), ncol=4, loc="upper left",
               bbox_to_anchor=(.018, .939), fontsize=9, columnspacing=2.2, frameon=False)
    fig.text(.025, .027, "65,536 chunks   /   Early starts C1GC at pressure 0. "
             "The colored areas count bytes inside map clones. Totals include memory reused after GC.",
             fontsize=8.6, color=INK_SECONDARY)
    fig.tight_layout(rect=(.01, .074, .99, .88), w_pad=2.5)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_headers(path):
    rows = [r for r in _orion510_rows("headers") if r["build"] in ("headers", "resident")]
    metrics = [("jvm_total_bytes_saved_pct", "ab", "Less JVM allocation"),
               ("non_filler_bytes_saved_pct", "resident", "Less live heap after GC"),
               ("rate_gain_pct", "ab", "More chunks per second")]
    groups = [(n, engine) for n in (6400, 65536) for engine in ("orion5.9", "orion5.10")]
    fig, axes = plt.subplots(1, 3, figsize=(12.4, 4.5), sharey=True)
    levels = [4, 3, 1, 0]
    for ax, (key, mode, title) in zip(axes, metrics):
        _orion510_axes(ax)
        ax.grid(False, axis="y")
        ax.grid(True, axis="x", color=GRIDLINE, linewidth=.7)
        ax.axvline(0, color=BASELINE, lw=1.25)
        ax.set_yticks(levels, [f"{n:,}   /   {engine.removeprefix('orion')}" for n, engine in groups])
        ax.set_ylim(-.75, 4.75)
        ax.xaxis.set_major_formatter(mticker.PercentFormatter(100, decimals=0))
        ax.xaxis.set_major_locator(mticker.MaxNLocator(5, integer=True))
        ax.set_title(title, loc="left", fontsize=10.8, pad=10)
        for y, (n, engine) in zip(levels, groups):
            data = [float(r[key]) for r in rows if r["mode"] == mode and int(r["chunks"]) == n
                    and r["scheduler"] == engine]
            color = SERIES[0 if engine == "orion5.10" else 1]
            for i, value in enumerate(data):
                yy = y + .31 * ((len(data) - 1) / 2 - i)
                ax.plot([0, value], [yy, yy], lw=1.4, color=color, alpha=.65)
                ax.scatter(value, yy, marker="s" if engine == "orion5.10" else "o",
                           color=color, edgecolors=SURFACE, linewidths=.7, s=46, zorder=3)
        ax.margins(x=.14)
    fig.suptitle("#99   Compact object headers on OpenJDK 25, before the sky column change",
                 x=.027, y=.985, ha="left", fontsize=14)
    fig.text(.027, .86, "Chunks   /   Orion version            Each dot compares two JVMs. "
             "Positive percentages favor compact headers.", fontsize=9.5, color=INK_SECONDARY)
    fig.text(.027, .04, "16 GiB ParallelGC   /   Two pairs per setting, one for live heap at 65,536 chunks. "
             "Live heap keeps the server reachable and excludes JVM filler arrays.", color=INK_SECONDARY, fontsize=8.8)
    fig.tight_layout(rect=(.01, .09, .995, .83), w_pad=2)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _orion510_ticket_heap(ax, readings):
    live = {(int(r["chunks"]), r["stage"]): int(r["non_filler_bytes"]) / 2**20
            for r in readings if r["stage"] != "drain"}
    sizes = sorted(n for n, step in live if step == "settled")
    peak = max(live.values())
    for i, n in enumerate(sizes):
        before, after = live[n, "settled"], live[n, "released"]
        ax.barh(i, after, .29, color=SERIES[0])
        ax.barh(i, before - after, .29, left=after, color="#f5a25b")
        ax.text(0, i - .25, f"{n:,} chunks", ha="left", va="bottom", fontsize=10)
        ax.text(peak, i - .25, f"{before:,.0f} → {after:,.0f} MiB", ha="right", va="bottom", fontsize=10)
        ax.text(0, i + .22, f"{before - after:,.0f} MiB freed  ({100 * (1 - after / before):.1f}%)",
                fontsize=9, va="top", color=INK_SECONDARY)
    ax.set(ylim=(len(sizes) - .44, -.6), xlim=(0, peak))
    ax.set_axis_off()
    ax.set_title("Live heap after full GC, excluding filler", loc="left", fontsize=10.4, pad=12)


def plot_orion510_tickets(path, release=False):
    from matplotlib.colors import ListedColormap
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    build = "origin" if release else "tickets"
    rows = [r for r in _orion510_rows("ticket_positions") if r["build"] == build]
    readings = _orion510_rows("tickets")
    measured = {r["label"]: r for r in readings if r["stage"] == "drain"}
    colors = [SURFACE, "#9ac6f3", "#f5a25b", SERIES[0]]
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 6.6))
    for tile, ax in zip((64,) if release else (16, 32), axes):
        selected = [r for r in rows if int(r["tile"]) == tile]
        result = measured[selected[0]["label"]]
        side = tile * 16
        half = side // 2
        edge = max(half + 16, 10 + max(abs(int(r[key])) for r in selected for key in ("x", "z")))
        land = np.zeros((2 * edge, 2 * edge), dtype=np.uint8)
        for row in selected:
            x, z = int(row["x"]) + edge, int(row["z"]) + edge
            r = 44 - int(row["level"])
            land[z-r:z+r+1, x-r:x+r+1] = 2
        end = edge + half
        land[edge-half-11:end+11, end-23:end+11] = 1
        land[edge-half:end, end-12:end] = 3
        count = int(np.count_nonzero(land == 2))
        if (count != int(result["extra_projection"]) or
                np.count_nonzero(land) + int(result["additional44"]) != int(result["updating"])):
            raise ValueError("Ticket projection disagrees with the recorded holder count")
        extent = (-edge - .5, edge - .5, edge - .5, -edge - .5)
        ax.imshow(land, cmap=ListedColormap(colors), vmin=0, vmax=3, extent=extent,
                  origin="upper", interpolation="nearest")
        ax.add_patch(plt.Rectangle((-half - .5, -half - .5), side, side, fill=False,
                                   edgecolor=INK_SECONDARY, lw=.95))
        ax.scatter([int(r["x"]) for r in selected], [int(r["z"]) for r in selected],
                   color=INK_PRIMARY, s=3 if release else 8, edgecolors="none")
        ax.set_title(f"{side:,} × {side:,} chunks    /    {len(selected)} tickets add {count:,} holders",
                     loc="left", fontsize=10.4, pad=12)
        ticks = [-half, -half // 2, 0, half // 2, half - 1]
        ax.set(xticks=ticks, yticks=ticks, xlabel="Chunk x", ylabel="Chunk z")
        ax.tick_params(length=0, labelsize=8.5, pad=4)
        ax.spines[:].set_visible(False)
    title = "Which chunks stay loaded after the write drain?"
    caption = ("Minecraft 26.3   /   Orion 5.10   /   Seed 69   /   Outlines show the requested squares. "
               "Each dot can keep a 17 × 17 square loaded. Overlaps count once.")
    if release:
        _orion510_ticket_heap(axes[1], readings)
        title = "How much memory do the extra tickets keep in use?"
        caption = ("Minecraft 26.3   /   Orion 5.10 diagnostic   /   Seed 69   /   Bars compare settled heap before "
                   "and after ticket removal. The experiment ran after generation.")
    fig.suptitle("#96   " + title, x=.027, y=.98, ha="left", fontsize=14)
    handles = [Patch(facecolor=colors[i], label=label) for i, label in
               [(3, "Last 12 columns"), (1, "Their dependencies"), (2, "Extra holders")]]
    handles.append(Line2D([], [], marker="o", color=INK_PRIMARY, markersize=4, lw=0, label="Level-36 ticket"))
    if release:
        handles[0].set_label("Last 12 columns / remaining heap")
        handles[2].set_label("Extra holders / freed heap")
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(.021, .935), ncol=4,
               frameon=False, fontsize=9.5)
    fig.text(.027, .024, caption, fontsize=8.6, color=INK_SECONDARY)
    fig.tight_layout(rect=(.018, .104, .985, .87), w_pad=1)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_admission(path):
    rows = [r for r in _orion510_rows("runs") if r["label"].startswith("admission_")
            and r["build"] == "release" and r["mode"] == "ab"]
    if not rows:
        return
    fig, axes = plt.subplots(1, 3, figsize=(12.2, 4.45))
    panels = [("cps", "Throughput", "Chunks per second"),
              ("mspc_p50", "Median chunk latency", "Milliseconds"),
              ("mspc_p99", "99th percentile latency", "Milliseconds")]
    for ax, (key, title, unit) in zip(axes, panels):
        _orion510_axes(ax)
        ax.set_title(title, loc="left", fontsize=11, pad=10)
        ax.set(xlabel="Chunks in flight", ylabel=unit, xticks=(16, 24, 32, 48))
        ax.axvline(32, color=BASELINE, lw=1.1, ls=":", alpha=.8)
        for index, mark in enumerate(("o", "s", "^", "D"), 1):
            samples = sorted((r for r in rows if r["label"].startswith(f"admission_{index}_")),
                             key=lambda r: int(r["window"]))
            ax.plot([int(s["window"]) for s in samples], [float(s[key]) for s in samples],
                    marker=mark, color=SERIES[index - 1], linewidth=1.3, markersize=5,
                    label=f"Round {index}", alpha=.88)
    fig.suptitle("#97   Orion 5.10 throughput and request latency", x=.027, y=.98, ha="left", fontsize=14)
    fig.legend(*axes[0].get_legend_handles_labels(), ncol=4, loc="upper right",
               bbox_to_anchor=(.99, 1), fontsize=9, frameon=False, columnspacing=1.2)
    fig.text(.027, .035, "Minecraft 26.3   /   65,536 chunks   /   7 workers   /   16 GiB ParallelGC   /   "
             "The dotted line marks the default window of 32.", color=INK_SECONDARY, fontsize=9)
    fig.tight_layout(rect=(.005, .085, .995, .895), w_pad=1.6)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_versions(path):
    runs = {r["label"]: r for r in _orion510_rows("runs")
            if r["label"].startswith(("controlServer_", "volumeServer_"))}
    pairs = [(tag, n) for tag in ("controlServer", "volumeServer") for n in range(1, 5)]
    groups = [[runs[f"{tag}_t16_r{n}_{arm}"] for arm in ("base", "candidate")] for tag, n in pairs]
    ticks = [8, 7, 6, 5, 3, 2, 1, 0]
    labels = [f"{group[0]['version']}    /    {n}" for group, (_, n) in zip(groups, pairs)]
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.0), sharey=True)
    for ax, metric, title in zip(axes, ("cps", "jvm_worker_bytes"),
                                 ("Chunks per second", "Worker allocation, GB")):
        _orion510_axes(ax)
        ax.grid(False, axis="y")
        ax.grid(True, axis="x", color=GRIDLINE, lw=.7)
        ax.set_yticks(ticks, labels)
        ax.set_title(title, loc="left", fontsize=11, pad=10)
        ax.axhline(4, lw=1, color=GRIDLINE)
        for y, group in zip(ticks, groups):
            values = [float(r[metric]) / (1e9 if metric == "jvm_worker_bytes" else 1) for r in group]
            ax.plot(values, [y, y], color=BASELINE, lw=1.3, zorder=2)
            for x, offset, color, name, shape in zip(values, (.12, -.12), (SERIES[1], SERIES[0]),
                                                     ("Orion 5.9", "Orion 5.10"), ("o", "s")):
                ax.scatter(x, y + offset, s=46, color=color, edgecolors=SURFACE, linewidths=.7,
                           marker=shape, zorder=3, label=name if y == ticks[0] else None)
        ax.margins(x=.08, y=.07)
    axes[0].set_ylabel("Minecraft version   /   Round", labelpad=10)
    axes[1].set_xlim(left=0)
    fig.suptitle("#98   Same launcher settings, different Minecraft generation paths",
                 x=.027, y=.98, ha="left", fontsize=14)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper right", bbox_to_anchor=(.99, .99),
               ncol=2, frameon=False, columnspacing=1.2, fontsize=10)
    fig.text(.027, .03, "65,536 Overworld chunks   /   7 workers   /   32 in flight   /   "
             "16 GiB ParallelGC   /   Compact headers enabled for both engines.", color=INK_SECONDARY, fontsize=9)
    fig.tight_layout(rect=(.01, .075, .995, .90), w_pad=2)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_orion510_sustained(path, tag="final", tile=32, finding=92):
    chunks = (16 * tile) ** 2
    progress = _orion510_rows("progress")
    pauses = _orion510_rows("gc")
    pairs = [r for r in _orion510_rows("pairs")
             if r["base"].startswith(f"{tag}_t{tile}_") and r["build"] == "release"]
    if not pairs:
        return
    fig, (speed, heap) = plt.subplots(1, 2, figsize=(12, 4.8))
    for ax in (speed, heap):
        _orion510_axes(ax)
    for i, pair in enumerate(pairs):
        for arm, name, color in (("base", "5.9", SERIES[1]), ("candidate", "5.10", SERIES[0])):
            key = pair[arm]
            steps = [r for r in progress if r["label"] == key]
            # Exclude the partial final interval, whose denominator is much smaller.
            batch = int(steps[0]["completed"])
            steps = [r for r in steps if int(r["completed"]) % batch == 0]
            style = ("-", "--", ":", "-.")[i % 4]
            label = f"Orion {name}, pair {i + 1}"
            speed.plot([int(r["completed"]) for r in steps],
                       [1_000 * batch / int(r["interval_ms"]) for r in steps],
                       color=color, ls=style, lw=1.3, alpha=.88, label=label)
            full = [r for r in pauses if r["label"] == key and r["kind"] == "Full"]
            heap.plot([int(r["elapsed_ms"]) / 1_000 for r in full],
                      [int(r["after_mib"]) / 1024 for r in full],
                      color=color, ls=style, lw=1.3, marker="o", markersize=4.5)
    speed.set(xlabel="Completed chunks", ylabel="Chunks per second", xlim=(0, chunks))
    speed.xaxis.set_major_locator(mticker.MaxNLocator(5))
    speed.xaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
    speed.set_title(f"Throughput per {batch:,} completed chunks", loc="left", fontsize=11, pad=12)
    heap.set_title("Heap in use after each full GC", loc="left", fontsize=11, pad=12)
    heap.set(xlabel="Seconds since generation started", ylabel="GiB", xlim=(0, None), ylim=(0, None))
    heap.xaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
    fig.suptitle(f"#{finding}   Sustained generation at {chunks:,} chunks", x=.027, y=.98, ha="left", fontsize=14)
    fig.legend(*speed.get_legend_handles_labels(), ncol=2, loc="upper right",
               bbox_to_anchor=(.99, 1), fontsize=8.8, frameon=False, columnspacing=1.2)
    fig.text(.027, .028, "Minecraft 26.3   /   16 GiB ParallelGC   /   Each line is one JVM. "
             "Startup and the partial last interval are excluded. Heap readings include the whole JVM.",
             fontsize=8.5, color=INK_SECONDARY)
    fig.tight_layout(rect=(.01, .083, .99, .855), w_pad=2)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    rows = load_rows()
    plot_percentiles(rows, HERE / "mspc_percentiles.png")
    plot_run_summary(rows, HERE / "run_summary.png")
    plot_algorithm_progress(HERE / "mspc_progress.png")

    with (HERE / "gc_results.csv").open() as f:
        gc_rows = list(csv.DictReader(f))
    plot_percentiles(
        gc_rows, HERE / "gc_percentiles.png",
        title="MSPC across garbage collectors (fixed 16GB pretouched heap, 7 workers)",
        subtitle="Lower is better. Same mosaic, same heap settings — only the collector changes.",
    )
    plot_gc_summary(gc_rows, HERE / "gc_summary.png")

    with (HERE / "gc_4w_results.csv").open() as f:
        gc_4w_rows = list(csv.DictReader(f))
    plot_percentiles(
        gc_4w_rows, HERE / "gc_4w_percentiles.png",
        title="MSPC across garbage collectors, crossed with 4 workers (fixed 16GB pretouched heap)",
        subtitle="Lower is better. Same mosaic, same heap, same worker count — only the collector changes.",
    )
    plot_gc_summary(
        gc_4w_rows, HERE / "gc_4w_summary.png",
        caption="4 workers this time (not 7), same 16GB pretouched heap, same mosaic — only the collector changes",
    )

    with (HERE / "orion_results.csv").open() as f:
        wc_rows = [r for r in csv.DictReader(f) if r["config"].startswith("orion3_54_wc")]
    plot_percentiles(
        wc_rows, HERE / "orion3_waitceiling_percentiles.png",
        title="MSPC across claimOrWait's wait ceiling (#54)",
        subtitle="Lower is better. Same champion config, only orion.waitceilingms changes — a tail-latency dial, not a throughput lever.",
    )

    with (HERE / "jfr_ab_results.csv").open() as f:
        jfr_rows = list(csv.DictReader(f))
    plot_percentiles(
        jfr_rows, HERE / "jfr_ab_percentiles.png",
        title="MSPC across the JFR-guided reflection A/B (ParallelGC, 4 workers)",
        subtitle="Lower is better. Same config throughout — only the reflection call strategy changes.",
    )
    plot_gc_summary(
        jfr_rows, HERE / "jfr_ab_summary.png",
        caption="MethodHandle conversion regressed; caching a plain Method did not",
    )

    with (HERE / "pgc_tuning_results.csv").open() as f:
        pgc_rows = list(csv.DictReader(f))
    plot_gc_summary(
        pgc_rows, HERE / "pgc_tuning_summary.png",
        caption="Bars are in run order — the tuned sample sits between two untouched baseline samples",
    )

    with (HERE / "drag_race_results.csv").open() as f:
        drag_race_rows = list(csv.DictReader(f))
    plot_drag_race(drag_race_rows, HERE / "drag_race_summary.png")

    with (HERE / "dragrace2_results.csv").open() as f:
        dragrace2_rows = list(csv.DictReader(f))
    plot_drag_race(
        dragrace2_rows, HERE / "dragrace2_summary.png",
        caption=(
            "#31: same-session rerun with Orion v2.1 in place of headless WorldgenD — WorldgenD did 6400\n"
            "chunks, Paper/Leaf/Leaf-crack did 6561 (Chunky radius-640 inclusive-center square), same as #18"
        ),
    )

    with (HERE / "interleaved_results.csv").open() as f:
        interleaved_rows = list(csv.DictReader(f))
    plot_interleaved_comparison(interleaved_rows, HERE / "interleaved_summary.png")

    with (HERE / "sustained_results.csv").open() as f:
        sustained_rows = list(csv.DictReader(f))
    plot_drag_race(
        sustained_rows, HERE / "sustained_summary.png",
        time_title="Total time to generate its own (much bigger) selection",
        caption=(
            "WorldgenD ran at two scales (6400 and 25600 chunks) to confirm its own throughput doesn't\n"
            "change with size; Paper/Leaf ran once each at 58081 chunks (Chunky radius 1920, tripled from #18)"
        ),
    )

    with (HERE / "orion_results.csv").open() as f:
        all_orion_rows = list(csv.DictReader(f))
    orion_rows_by_config = {r["config"]: r for r in all_orion_rows}
    # Champion comparison charts stay fixed to the original 5 configs — the #27/#28
    # backoff rows are a different story (did a fix help?), charted separately below.
    champion_configs = ["mosaic_champion_fresh", "orion_champion", "orion2_champion", "mosaic_7w", "orion2_7w"]
    orion_rows = [orion_rows_by_config[c] for c in champion_configs]
    plot_percentiles(
        orion_rows, HERE / "orion_percentiles.png",
        title="MSPC: mosaic vs Orion v1 vs Orion v2, champion scale (6400 chunks)",
        subtitle="Lower is better per-chunk — but see orion_summary.png: v2's higher MSPC buys a lower total time.",
    )
    plot_gc_summary(
        orion_rows, HERE / "orion_summary.png",
        caption="v1 loses on both; v2 trades latency for ~24-27% less total time — and unlike the mosaic, v2 actually gets faster from 4->7 workers",
    )

    backoff_configs = ["orion2_champion_fresh", "orion2_backoff", "orion2_backoff_completions", "orion2_1_champion"]
    backoff_rows = [orion_rows_by_config[c] for c in backoff_configs]
    plot_gc_summary(
        backoff_rows, HERE / "orion2_backoff_summary.png",
        caption="#28/#29 (poll-gating) went nowhere; #30 (spatial index, targeting the actual dominant cost) is a real ~10.5% win",
    )

    with (HERE / "orion2_jfr_breakdown.csv").open() as f:
        breakdown_rows = list(csv.DictReader(f))
    plot_cpu_breakdown(breakdown_rows, HERE / "orion2_cpu_breakdown.png")

    with (HERE / "orion_call_timing.csv").open() as f:
        call_rows = list(csv.DictReader(f))
    plot_percentiles(
        call_rows, HERE / "orion_call_timing_percentiles.png",
        title="getChunkFuture.call() itself blocks — identical in mosaic and Orion",
        subtitle="Lower is better. Same reflective call, same JVM, same tile=1 config — this is what's actually serializing dispatch.",
    )

    plot_orion_concurrency_trace(HERE / "orion_concurrency_trace.png")
    plot_worker_scaling(orion_rows_by_config, HERE / "orion_worker_scaling.png")
    plot_scatter_order_comparison(orion_rows_by_config, HERE / "orion2_2_scatter_order.png")

    tile6_configs = ["orion2_1_7w_tile6", "orion2_2_7w_tile6"]
    tile6_rows = [orion_rows_by_config[c] for c in tile6_configs]
    plot_percentiles(
        tile6_rows, HERE / "orion_tile6_percentiles.png",
        title="MSPC: v2.1 vs v2.2 at tile 6 (9216 chunks, 7 workers, #39)",
        subtitle="Lower is better. Same-tile rerun of #35's comparison — scatter-order still trades a lower p25/p50/max for a higher p99.",
    )
    plot_gc_summary(
        tile6_rows, HERE / "orion_tile6_summary.png",
        caption="#39: same tile (6) for both — v2.1 and v2.2 are a ~2% wash on total time, v2.2 still wins median latency",
    )

    plot_cpu_traces(HERE / "orion_cpu_traces.png")

    plot_emspc_integration_progress(HERE / "emspc_integration_progress.png")

    plot_orion_v4_arc(orion_rows_by_config, HERE / "orion4_dfc_arc.png")

    plot_orion_v5(orion_rows_by_config, HERE / "orion5_parallel_steps.png")

    with (HERE / "dragrace3_results.csv").open() as f:
        plot_dragrace3(list(csv.DictReader(f)), HERE / "dragrace3_summary.png")

    with (HERE / "dragrace4_results.csv").open() as f:
        plot_dragrace3(
            list(csv.DictReader(f)), HERE / "dragrace4_summary.png",
            title="#64: every Moonrise server at 7 workers vs Orion v5 — interleaved, rotating order, 3 rounds",
            subtitle=("Bars = mean of 3 rounds, dots = each round. All servers: chunk-system.worker-threads=7 (log-confirmed), Chunky radius 640\n"
                      "(6561 chunks), Aikar G1, ticking + saving. Orion v5: 6400 chunks, 7 workers, ParallelGC, no disk writes."),
            reference="Paper (7 workers)",
        )

    with (HERE / "dragrace5_results.csv").open() as f:
        plot_dragrace3(
            list(csv.DictReader(f)), HERE / "dragrace5_summary.png",
            title="#78: Orion v5.7 vs every Moonrise server at 7 workers, interleaved, rotating order, 5 rounds",
            subtitle=("Bars = mean of 5 rounds, dots = each round. All servers: chunk-system.worker-threads=7 (log-confirmed), Chunky radius 640\n"
                      "(6561 chunks), Aikar G1, ticking + saving. Orion v5.7: 6400 chunks, 7 workers, ParallelGC, no disk writes. All on Corretto 25."),
            reference="Paper (7 workers)",
        )

    plot_determinism65(orion_rows_by_config, HERE / "determinism65.png")

    plot_orion51(HERE / "orion51_simd.png")

    plot_orion52_throughput(HERE / "orion52_throughput.png")
    plot_orion52_hotpath(HERE / "orion52_hotpath.png")

    plot_c1gc69_throughput(HERE / "c1gc69_throughput.png")
    plot_orion55_70(HERE / "orion55_70_throughput.png")
    plot_orion57_74(HERE / "orion57_74_throughput.png")
    plot_orion57_nulls75(HERE / "orion57_nulls75.png")
    plot_critpath81(HERE / "critpath81_dose.png", HERE / "critpath81_where.png")
    plot_orion57_profile(HERE / "orion57_profile.png")
    plot_orion57_cpu_vs_wall(HERE / "orion57_cpu_vs_wall.png")
    plot_orion57_inflight(HERE / "orion57_inflight.png")
    plot_orion57_pairs(HERE / "orion57_pairs.png")
    plot_orion57_65k(HERE / "orion57_65k.png")
    plot_replication80(HERE / "replication_20261031.png")
    plot_orion58(HERE / "orion58_heap.png", HERE / "orion58_throughput.png")
    plot_orion59(HERE / "orion59_ladder.png", HERE / "orion59_profile.png", HERE / "orion59_throughput.png")
    plot_orion_v5_evolution(HERE / "orion_v5_evolution.png")
    plot_profile88(HERE / "profile88_throughput_cpu.png", HERE / "profile88_stage_budget.png")

    plot_orion510_pressure(HERE / "orion510_pressure.png")
    plot_orion510_terrain(HERE / "orion510_terrain.png")
    plot_orion510_sweep(HERE / "orion510_sweep.png")
    plot_orion510_allocations(HERE / "orion510_allocations.png")
    plot_orion510_release(HERE / "orion510_release.png")
    plot_orion510_sustained(HERE / "orion510_sustained.png")
    plot_orion510_sustained(HERE / "orion510_million.png", tag="distance", tile=64, finding=96)
    plot_orion510_tickets(HERE / "orion510_tickets.png")
    plot_orion510_tickets(HERE / "orion510_retention.png", release=True)
    plot_orion510_admission(HERE / "orion510_admission.png")
    plot_orion510_versions(HERE / "orion510_versions.png")
    plot_orion510_headers(HERE / "orion510_headers.png")
    plot_orion510_edge_light(HERE / "orion510_edge_light.png")
    plot_orion510_boundary(HERE / "orion510_boundary.png")
    plot_orion510_threshold(HERE / "orion510_threshold.png")

    print(f"Wrote charts to {HERE}")


if __name__ == "__main__":
    main()
