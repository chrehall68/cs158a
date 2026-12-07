"""
E2: how the bottleneck buffer size B (in units of BDP) affects queueing delay
and link utilization for Reno, CUBIC and BBR.

Usage:
    python analyze_e2.py data/e2                 # print the table, show the plots
    python analyze_e2.py data/e2 --out e2.png    # save the plots instead of showing

With --out e2.png, the summary plots (queueing delay, utilization, and the
trade-off between them) are saved to e2.png and the RTT over time of a single
trial per configuration is saved to e2_rtt.png. A zoomed view of cwnd and RTT
at the smallest buffer is saved to e2_shallow.png.

Files are expected to be named e2_b<buf>_<algorithm>_t<trial>.json, each with a
matching _ss.txt sampler file (e.g. e2_b4.0_reno_t3.json).
"""

import re
from argparse import ArgumentParser
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from analyze import (
    MTU,
    STEADY_START,
    find_trials,
    json_path,
    load_trial,
    mean_throughput,
    pick_trial,
    retransmits,
    sample_std,
)

CONFIG = re.compile(r"^e2_b(?P<buf>\d+(?:\.\d+)?)_(?P<algorithm>reno|cubic|bbr)$")
ALGORITHMS = ["reno", "cubic", "bbr"]
COLORS = {"reno": "C0", "cubic": "C1", "bbr": "C2"}
# where (in points) each algorithm's buffer size labels go in the trade-off plot,
# so labels of points that nearly coincide don't overlap
LABEL_OFFSETS = {"reno": (-4, 9), "cubic": (6, -13), "bbr": (6, 7)}

# Of each 1514 B on the wire, 1448 B are TCP payload (see the E1 write-up), so
# iperf3 can't report more than this fraction of the link rate
PAYLOAD_FRACTION = 1448 / 1514

# the percentile of the rtt samples that we call the "peak" queueing delay
PEAK_PERCENTILE = 99


@dataclass
class TrialResult:
    throughput: float  # x, in Mbps
    utilization: float  # U = x / C
    mean_delay: float  # mean queueing delay (ms)
    peak_delay: float  # PEAK_PERCENTILE-th percentile queueing delay (ms)
    retransmits: int


def analyze_trial(ss_path: Path, bw: float, rtt_min: float) -> TrialResult:
    trial = load_trial(ss_path)
    # skip the warmup, and the samples taken before the first RTT measurement
    rtt = trial.rtt[(trial.t >= STEADY_START) & ~np.isnan(trial.rtt)]
    delay = rtt - rtt_min
    x = mean_throughput(json_path(ss_path))
    return TrialResult(
        throughput=x,
        utilization=x / bw,
        mean_delay=float(delay.mean()),
        peak_delay=float(np.percentile(delay, PEAK_PERCENTILE)),
        retransmits=retransmits(json_path(ss_path)),
    )


def load_results(
    directory: Path, bw: float, rtt_min: float
) -> dict[float, dict[str, list[TrialResult]]]:
    """results[buf][algorithm] is the list of that configuration's trials"""
    results: dict[float, dict[str, list[TrialResult]]] = {}
    for config, files in find_trials(directory).items():
        match = CONFIG.match(config)
        if match is None:
            print(f"skipping {config} (not an E2 config)")
            continue
        buf = float(match["buf"])
        results.setdefault(buf, {})[match["algorithm"]] = [
            analyze_trial(f, bw, rtt_min) for f in files
        ]
    if not results:
        raise FileNotFoundError(f"no Experiment 2 result files found in {directory}")
    return dict(sorted(results.items()))


def summarize(results, field: str, buf: float, algorithm: str) -> tuple[float, float]:
    """mean and sample std (the error bar) over trials of one TrialResult field"""
    values = [getattr(r, field) for r in results[buf][algorithm]]
    return float(np.mean(values)), sample_std(values)


def format_report(results, bw: float, rtt_min: float) -> str:
    lines = [f"C = {bw:g} Mbps, RTT_min = {rtt_min:g} ms (mean ± std over trials)"]
    for buf, by_algorithm in results.items():
        lines.append(
            f"Buffer {buf:g} BDP, predicted peak queueing delay "
            f"B/C = {buf * rtt_min:.1f} ms"
        )
        for algorithm in ALGORITHMS:
            n = len(by_algorithm[algorithm])

            def fmt(field: str, digits: int) -> str:
                mean, std = summarize(results, field, buf, algorithm)
                return f"{mean:.{digits}f} ± {std:.{digits}f}"

            lines.append(
                f"  {algorithm:6} ({n} trials): "
                f"x = {fmt('throughput', 2)} Mbps, U = {fmt('utilization', 3)}, "
                f"mean delay = {fmt('mean_delay', 1)} ms, "
                f"p{PEAK_PERCENTILE} delay = {fmt('peak_delay', 1)} ms, "
                f"retransmissions = {fmt('retransmits', 0)}"
            )
    return "\n".join(lines)


def plot_summary(results, bw: float, rtt_min: float):
    bufs = list(results)
    fig, (delay_ax, util_ax, tradeoff_ax) = plt.subplots(1, 3, figsize=(17, 5))

    for algorithm in ALGORITHMS:
        color = COLORS[algorithm]
        for field, linestyle, label in (
            ("mean_delay", "-", f"{algorithm}, mean"),
            ("peak_delay", ":", f"{algorithm}, p{PEAK_PERCENTILE}"),
        ):
            stats = [summarize(results, field, b, algorithm) for b in bufs]
            delay_ax.errorbar(
                bufs,
                [m for m, _ in stats],
                yerr=[s for _, s in stats],
                color=color,
                linestyle=linestyle,
                marker="o",
                capsize=3,
                label=label,
            )

        stats = [summarize(results, "utilization", b, algorithm) for b in bufs]
        util_ax.errorbar(
            bufs,
            [m for m, _ in stats],
            yerr=[s for _, s in stats],
            color=color,
            marker="o",
            capsize=3,
            label=algorithm,
        )

        # one point per buffer size: the cost (delay) against the benefit (U)
        delays = [summarize(results, "mean_delay", b, algorithm) for b in bufs]
        tradeoff_ax.errorbar(
            [m for m, _ in delays],
            [m for m, _ in stats],
            xerr=[s for _, s in delays],
            yerr=[s for _, s in stats],
            color=color,
            marker="o",
            capsize=3,
            label=algorithm,
        )
        for b, (delay, _), (util, _) in zip(bufs, delays, stats):
            tradeoff_ax.annotate(
                f"{b:g}",
                (delay, util),
                textcoords="offset points",
                xytext=LABEL_OFFSETS[algorithm],
                color=color,
            )

    delay_ax.plot(
        bufs,
        [b * rtt_min for b in bufs],
        color="black",
        linestyle="--",
        label="predicted peak, B/C",
    )
    delay_ax.set_xscale("log")
    delay_ax.set_yscale("log")
    delay_ax.set_xlabel("Buffer size B (BDP)")
    delay_ax.set_ylabel("Queueing delay (ms)")
    delay_ax.set_title("Queueing delay")
    delay_ax.legend(fontsize=8)

    util_ax.axhline(
        PAYLOAD_FRACTION,
        color="black",
        linestyle="--",
        label="payload ceiling (1448/1514)",
    )
    util_ax.set_xscale("log")
    util_ax.set_ylim(0, 1.05)
    util_ax.set_xlabel("Buffer size B (BDP)")
    util_ax.set_ylabel(f"Utilization U = x / C (C = {bw:g} Mbps)")
    util_ax.set_title("Link utilization")
    util_ax.legend()

    tradeoff_ax.set_xscale("log")
    tradeoff_ax.set_ylim(0, 1.05)
    tradeoff_ax.set_xlabel("Mean queueing delay (ms)")
    tradeoff_ax.set_ylabel("Utilization U = x / C")
    tradeoff_ax.set_title("Trade-off (labels are the buffer size in BDP)")
    tradeoff_ax.legend()

    for ax in (delay_ax, util_ax):
        ax.set_xticks(bufs, [f"{b:g}" for b in bufs])
        ax.minorticks_off()
    fig.tight_layout()
    return fig


def plot_rtt_over_time(directory: Path, bufs: list[float], rtt_min: float, trial: int):
    """
    rtt(t) of one trial of every configuration, against RTT_min and the
    RTT_min + B/C that a full buffer would give. Unlike the summary plots,
    this shows how the delay rises and falls with the sawtooth.
    """
    groups = find_trials(directory)
    fig, axes = plt.subplots(
        len(ALGORITHMS),
        len(bufs),
        figsize=(5 * len(bufs), 3 * len(ALGORITHMS)),
        sharey="col",
        squeeze=False,
    )
    for row, algorithm in enumerate(ALGORITHMS):
        for col, buf in enumerate(bufs):
            ax = axes[row, col]
            files = groups[f"e2_b{buf:.1f}_{algorithm}"]
            tr = load_trial(pick_trial(files, trial))
            ax.plot(tr.t, tr.rtt, lw=0.6, label="rtt (ss, smoothed)")
            ax.axhline(rtt_min, color="gray", linestyle=":", label="RTT_min")
            ax.axhline(
                rtt_min * (1 + buf),
                color="black",
                linestyle="--",
                label="RTT_min + B/C",
            )
            ax.set_title(f"{algorithm}, {buf:g} BDP, trial {trial}")
            ax.set_xlabel("Time since data connection opened (s)")
            ax.set_ylabel("RTT (ms)")
            if row == 0 and col == 0:
                ax.legend(fontsize=8)
    fig.tight_layout()
    return fig


def plot_shallow_buffer(
    directory: Path,
    buf: float,
    bw: float,
    rtt_min: float,
    trial: int,
    start: float,
    window: float,
):
    """
    cwnd and rtt side by side, zoomed in, for Reno and CUBIC at a shallow buffer.
    rtt only responds to the part of cwnd above the BDP (the part that fits in
    the queue), which is why the rtt traces at this buffer size don't look like
    the cwnd sawtooth.
    """
    groups = find_trials(directory)
    bdp = bw * 1e6 * rtt_min / 1000 / 8 / MTU  # packets
    limit = bdp + max(1, round(buf * bdp))  # the largest cwnd the path can hold
    algorithms = ["reno", "cubic"]
    fig, axes = plt.subplots(
        len(algorithms), 2, figsize=(14, 3.5 * len(algorithms)), squeeze=False
    )
    for row, algorithm in enumerate(algorithms):
        tr = load_trial(pick_trial(groups[f"e2_b{buf:.1f}_{algorithm}"], trial))
        zoom = (tr.t >= start) & (tr.t <= start + window)
        cwnd_ax, rtt_ax = axes[row]
        cwnd_ax.plot(tr.t[zoom], tr.cwnd[zoom], lw=0.8)
        cwnd_ax.axhline(bdp, color="gray", linestyle=":", label="BDP")
        cwnd_ax.axhline(limit, color="black", linestyle="--", label="BDP + B")
        cwnd_ax.set_ylabel("cwnd (packets)")
        cwnd_ax.set_title(f"{algorithm}, {buf:g} BDP, trial {trial}: cwnd")
        rtt_ax.plot(tr.t[zoom], tr.rtt[zoom], lw=0.8)
        rtt_ax.axhline(rtt_min, color="gray", linestyle=":", label="RTT_min")
        rtt_ax.axhline(
            rtt_min * (1 + buf), color="black", linestyle="--", label="RTT_min + B/C"
        )
        rtt_ax.set_ylabel("RTT (ms)")
        rtt_ax.set_title(f"{algorithm}, {buf:g} BDP, trial {trial}: RTT")
        for ax in (cwnd_ax, rtt_ax):
            ax.set_xlabel("Time since data connection opened (s)")
            ax.legend(fontsize=8, loc="center right")
    fig.tight_layout()
    return fig


def main(
    directory: Path,
    out: Path | None,
    bw: float,
    rtt_min: float,
    trial: int,
    zoom_start: float,
    zoom_window: float,
):
    results = load_results(directory, bw, rtt_min)
    for buf, by_algorithm in results.items():
        if set(by_algorithm) != set(ALGORITHMS):
            raise ValueError(
                f"buffer {buf:g}: expected {ALGORITHMS}, found {sorted(by_algorithm)}"
            )
    print(format_report(results, bw, rtt_min))

    # figures keyed by the suffix added to --out's file name
    figures = {
        "": plot_summary(results, bw, rtt_min),
        "_rtt": plot_rtt_over_time(directory, list(results), rtt_min, trial),
        "_shallow": plot_shallow_buffer(
            directory, min(results), bw, rtt_min, trial, zoom_start, zoom_window
        ),
    }
    if out:
        for suffix, figure in figures.items():
            path = out.with_name(f"{out.stem}{suffix}{out.suffix}")
            figure.savefig(path, dpi=150)
            print(f"saved {path}")
    else:
        plt.show()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("dir", type=Path, help="directory containing e2 files")
    parser.add_argument(
        "--out", type=Path, help="save the figures here instead of showing them"
    )
    parser.add_argument(
        "--bw", type=float, default=50.0, help="link capacity C in Mbps"
    )
    parser.add_argument(
        "--rtt-min",
        type=float,
        default=20.0,
        help="propagation RTT in ms, which is 2 * --delay of the experiment",
    )
    parser.add_argument(
        "--trial", type=int, default=1, help="trial shown in the RTT over time plot"
    )
    parser.add_argument(
        "--zoom-start",
        type=float,
        default=20.0,
        help="start time (s) of the zoomed shallow buffer plot",
    )
    parser.add_argument(
        "--zoom-window",
        type=float,
        default=6.0,
        help="duration (s) of the zoomed shallow buffer plot",
    )
    args = parser.parse_args()
    main(
        args.dir,
        args.out,
        args.bw,
        args.rtt_min,
        args.trial,
        args.zoom_start,
        args.zoom_window,
    )
