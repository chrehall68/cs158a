"""
E6: CUBIC vs Reno sharing a bottleneck as the BDP grows.

Both flows have the same RTT and a 1 x BDP buffer; only the path delay
(--delay, and therefore the BDP) changes between configurations. Reports the
CUBIC/Reno throughput shares and Jain's index per delay (mean ± std over
trials), plots them against BDP, and plots one trial's cwnd(t) per delay to
show the mechanism (Reno's per-RTT growth vs CUBIC's time-based growth).

Usage:
    python analyze_e6.py data/e6
    python analyze_e6.py data/e6 --out e6.png --cwnd-out e6_cwnd.png

Files are expected to be named e6_d<delay ms>_<cubic|reno>_t<trial>_snd<0|1>.json
with a matching _ss.txt sampler file (CUBIC on snd0, Reno on snd1).
"""

import re
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from analyze import (
    extract_info,
    jain_index,
    load_trial,
    mean_throughput,
    sample_std,
)

FILENAME = re.compile(
    r"^e6_d(?P<delay>\d+(?:\.\d+)?)_(?P<algorithm>cubic|reno)_"
    r"t(?P<trial>\d+)_snd(?P<sender>[01])\.json$"
)
EXPECTED_SENDER = {"cubic": "0", "reno": "1"}
MTU = 1500  # bytes, matches dumbbell.py


def bdp_packets(delay_ms: float, bw_mbps: float) -> float:
    """BDP in packets for one-way delay d, since RTT_min = 2d."""
    return bw_mbps * 1e6 * (2 * delay_ms / 1000) / 8 / MTU


def mean_rtt(ss_path: Path) -> float:
    """Average smoothed RTT (ms) of the data connection over the trial."""
    values = [
        float(s["rtt"].split("/")[0]) for s in extract_info(ss_path) if "rtt" in s
    ]
    if not values:
        raise ValueError(f"{ss_path}: no data-socket samples with RTT")
    return float(np.mean(values))


def ss_file(json_path: Path) -> Path:
    return json_path.with_name(f"{json_path.stem}_ss.txt")


def load_trials(directory: Path) -> dict[float, dict[int, dict[str, Path]]]:
    """Group result files as {delay_ms: {trial: {"cubic": path, "reno": path}}}."""
    trials = defaultdict(lambda: defaultdict(dict))
    for path in directory.glob("e6_*.json"):
        match = FILENAME.match(path.name)
        if match is None:
            continue
        algorithm = match["algorithm"]
        if match["sender"] != EXPECTED_SENDER[algorithm]:
            raise ValueError(f"{path.name}: {algorithm} uses unexpected sender")
        delay, trial = float(match["delay"]), int(match["trial"])
        if algorithm in trials[delay][trial]:
            raise ValueError(f"duplicate {algorithm} result, delay {delay:g}, t{trial}")
        trials[delay][trial][algorithm] = path
    if not trials:
        raise FileNotFoundError(f"no Experiment 6 result files found in {directory}")

    for delay, delay_trials in trials.items():
        for trial, pair in delay_trials.items():
            if set(pair) != {"cubic", "reno"}:
                raise ValueError(f"delay {delay:g} ms, t{trial}: need CUBIC and Reno")
    return {d: dict(sorted(t.items())) for d, t in sorted(trials.items())}


def summarize(trials: dict[int, dict[str, Path]]) -> dict[str, list[float]]:
    """Per-trial metrics for one delay; each value is a list over trials."""
    out = defaultdict(list)
    for files in trials.values():
        cubic = mean_throughput(files["cubic"])
        reno = mean_throughput(files["reno"])
        total = cubic + reno
        out["cubic_mbps"].append(cubic)
        out["reno_mbps"].append(reno)
        out["cubic_share"].append(cubic / total)  # x_i / (x_0 + x_1)
        out["jain"].append(jain_index([cubic, reno]))  # n = 2 flows
        out["cubic_rtt"].append(mean_rtt(ss_file(files["cubic"])))
        out["reno_rtt"].append(mean_rtt(ss_file(files["reno"])))
    return out


def fmt(values: list[float], digits: int = 3) -> str:
    return f"{np.mean(values):.{digits}f} ± {sample_std(values):.{digits}f}"


def report(results: dict[float, dict[str, list[float]]], bw: float) -> str:
    lines = []
    for delay, r in results.items():
        lines.append(
            f"delay {delay:g} ms (RTT_min {2 * delay:g} ms, "
            f"BDP {bdp_packets(delay, bw):.0f} pkts, {len(r['jain'])} trials)"
        )
        lines.append(f"  CUBIC throughput: {fmt(r['cubic_mbps'], 2)} Mbps")
        lines.append(f"  Reno throughput:  {fmt(r['reno_mbps'], 2)} Mbps")
        lines.append(f"  CUBIC share:      {fmt(r['cubic_share'])}")
        lines.append(f"  Jain's index:     {fmt(r['jain'])}")
        lines.append(f"  CUBIC avg RTT:    {fmt(r['cubic_rtt'], 1)} ms")
        lines.append(f"  Reno avg RTT:     {fmt(r['reno_rtt'], 1)} ms")
    return "\n".join(lines)


def plot_shares(results: dict[float, dict[str, list[float]]], bw: float, out: Path | None):
    delays = list(results)
    bdps = [bdp_packets(d, bw) for d in delays]
    fig, (ax_share, ax_jain) = plt.subplots(1, 2, figsize=(12, 4.5))

    for ax, key, ylabel, ref, ref_label in (
        (ax_share, "cubic_share", "CUBIC throughput share x_cubic / (x_cubic + x_reno)", 0.5, "fair share (0.5)"),
        (ax_jain, "jain", "Jain's fairness index J", 1.0, "perfectly fair (J = 1)"),
    ):
        means = [np.mean(results[d][key]) for d in delays]
        stds = [sample_std(results[d][key]) for d in delays]
        ax.errorbar(bdps, means, yerr=stds, marker="o", capsize=4, label="mean ± 1 std (5 trials)")
        ax.axhline(ref, ls="--", color="gray", label=ref_label)
        ax.set_xscale("log")
        ax.set_xticks(bdps)
        ax.set_xticklabels([f"{b:.0f}\n(RTT_min {2 * d:g} ms)" for b, d in zip(bdps, delays)])
        ax.minorticks_off()
        ax.set_xlabel("BDP (packets)")
        ax.set_ylabel(ylabel)
        ax.legend()
    ax_share.set_ylim(0, 1)
    ax_jain.set_ylim(0.5, 1.02)  # 1/n = 0.5 is the minimum for two flows
    fig.suptitle(f"E6: CUBIC (snd0) vs Reno (snd1), {bw:g} Mbps, buffer = 1 x BDP")
    fig.tight_layout()
    save_or_show(fig, out)


def plot_cwnd(trials: dict[float, dict[int, dict[str, Path]]], bw: float, out: Path | None):
    """cwnd(t) of both flows from the first trial at each delay."""
    fig, axes = plt.subplots(len(trials), 1, figsize=(10, 3.5 * len(trials)), squeeze=False)
    for ax, (delay, delay_trials) in zip(axes[:, 0], trials.items()):
        first = min(delay_trials)
        for algorithm, color in (("cubic", "C0"), ("reno", "C1")):
            trial = load_trial(ss_file(delay_trials[first][algorithm]))
            ax.plot(trial.t, trial.cwnd, lw=0.8, color=color, label=algorithm)
        ax.set_title(
            f"delay {delay:g} ms (RTT_min {2 * delay:g} ms, "
            f"BDP {bdp_packets(delay, bw):.0f} pkts), trial {first}"
        )
        ax.set_xlabel("Time since data connection opened (s)")
        ax.set_ylabel("cwnd (packets)")
        ax.legend(loc="upper right")
    fig.tight_layout()
    save_or_show(fig, out)


def save_or_show(fig, out: Path | None):
    if out:
        fig.savefig(out, dpi=150)
        print(f"saved {out}")
    else:
        plt.show()


def main(directory: Path, bw: float, out: Path | None, cwnd_out: Path | None):
    trials = load_trials(directory)
    results = {delay: summarize(t) for delay, t in trials.items()}
    print(report(results, bw))
    plot_shares(results, bw, out)
    plot_cwnd(trials, bw, cwnd_out)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("dir", type=Path, help="directory containing e6 files")
    parser.add_argument("--bw", type=float, default=50.0, help="bottleneck capacity in Mbps")
    parser.add_argument("--out", type=Path, help="save the share/Jain figure here")
    parser.add_argument("--cwnd-out", type=Path, help="save the cwnd(t) figure here")
    args = parser.parse_args()
    main(args.dir, args.bw, args.out, args.cwnd_out)
