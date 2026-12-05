"""
Plot E5 steady-state throughput against random loss probability.

Usage:
    python analyze_e5.py data/e5
    python analyze_e5.py data/e5 --out e5.png   # save instead of show

Files are expected to be named e5_l<loss>_<algorithm>_t<trial>.json with a matching _ss.txt sampler file.
"""

import json
import re
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from analyze_e1 import extract_info

FILENAME = re.compile(
    r"^e5_l(?P<loss>\d+(?:\.\d+)?)_"
    r"(?P<algorithm>reno|cubic|bbr)_t(?P<trial>\d+)\.json$"
)
LOSSES = {0.01, 0.1, 0.5, 1.0, 2.0}
ALGORITHMS = {"reno", "cubic", "bbr"}


def mean_throughput(path: Path) -> float: # return mean throughput in Mbps, skipping intervals that start before 5 s (slow start)
    with path.open() as f:
        result = json.load(f)
    # each JSON interval has a summed rate in bits/s; E5 uses steady-state rates.
    rates = [
        interval["sum"]["bits_per_second"] / 1e6
        for interval in result["intervals"]
        if interval["sum"]["start"] >= 5.0
    ]
    if not rates:
        raise ValueError(f"{path}: no intervals start at or after 5 seconds")
    return np.mean(rates)


def mean_rtt(ss_path: Path) -> float: # return mean rtt in ms
    samples = extract_info(ss_path)
    values = [
        float(sample["rtt"].split("/")[0])
        for sample in samples
        if "rtt" in sample
    ]
    if not values:
        raise ValueError(f"{ss_path}: no data-socket samples with RTT")
    return float(np.mean(values))


def load_trials(directory: Path) -> dict[float, dict[str, dict[int, Path]]]: # group JSON trial files by loss probability and congestion control
    trials = defaultdict(lambda: defaultdict(dict))
    for path in directory.glob("e5_*.json"):
        match = FILENAME.match(path.name)
        if match is None:
            continue

        loss = float(match["loss"])
        algorithm = match["algorithm"]
        trial = int(match["trial"])
        if trial in trials[loss][algorithm]:
            raise ValueError(f"duplicate {algorithm} result at loss {loss:g}%, trial {trial}")
        trials[loss][algorithm][trial] = path    
    if not trials:
        raise FileNotFoundError(f"no Experiment 5 result files found in {directory}")

    # Expected format checking
    if set(trials) != LOSSES:
        raise ValueError(f"expected loss percentages {sorted(LOSSES)}, found {sorted(trials)}")
    for loss, algorithms in trials.items():
        if set(algorithms) != ALGORITHMS:
            raise ValueError(
                f"loss {loss:g}%: expected Reno, CUBIC, and BBR result files"
            )
        for algorithm, files in algorithms.items():
            if sorted(files) != [1, 2, 3, 4, 5]:
                raise ValueError(
                    f"loss {loss:g}%, {algorithm}: expected trials t1 through t5"
                )
    return dict(sorted(trials.items()))


def mathis_model(loss_percent: float, rtt_ms: float, bw: float) -> float: # return Mathis model prediction, capped at C
    MSS_bits = 1448 * 8 # MSS = 1448 bytes (the mss: field in the ss samples) -> 1448 * 8 bits
    p = loss_percent / 100
    rtt_seconds = rtt_ms / 1000

    # x ≈ (MSS / RTT) · √(3 / (2p))
    prediction = (MSS_bits / rtt_seconds) * np.sqrt(3 / (2 * p)) / 1e6 # in Mbps
    return min(float(prediction), bw)


def plot_config(ax, config: str, probabilities: list[float], throughputs: list[list[float]], mathis: list[list[float]]):
    for values, color, linestyle, prefix, std_label in (
        (throughputs, "C0", "-", "", "±1 std"),
        (mathis, "C1", "--", "Mathis model ", "Mathis ±1 std"),
    ):
        # to report means/stds for each loss rate, we group measurements by trial
        # across the loss probabilities
        trials = [
            (probabilities, [loss_values[i] for loss_values in values])
            for i in range(len(values[0]))
        ]
        stacked = np.stack([c for _, c in trials])
        mean = stacked.mean(axis=0)
        std = stacked.std(axis=0, ddof=1) if len(trials) > 1 else np.zeros_like(mean)

        for t, c in trials:
            ax.plot(t, c, lw=0.6, alpha=0.3, color="gray", linestyle=linestyle)
        ax.plot(
            probabilities,
            mean,
            lw=1.5,
            color=color,
            linestyle=linestyle,
            label=f"{prefix}mean of {len(trials)} trials",
        )
        ax.fill_between(
            probabilities,
            mean - std,
            mean + std,
            color=color,
            alpha=0.25,
            label=std_label,
        )
    ax.set_title(config)
    ax.set_xlabel("Random loss probability, p")
    ax.set_ylabel("Throughput (Mbps)")
    ax.legend(loc="upper right")

    # Plot throughput vs. p on log–log axes
    ax.set_xscale("log")
    ax.set_yscale("log")


def main(directory: Path, bw: float, out: Path | None):
    trials = load_trials(directory)
    losses = list(trials)
    # Convert loss percentages to probabilities for Mathis
    probabilities = [loss / 100 for loss in losses]
    fig, axes = plt.subplots(
        len(ALGORITHMS), 1, figsize=(10, 4 * len(ALGORITHMS)), squeeze=False
    )
    for ax, algorithm in zip(axes[:, 0], sorted(ALGORITHMS)):
        throughputs = []
        mathis = []
        # Collect throughput and Mathis predictions for each algorithm and trial.
        for loss in losses:
            trial_throughputs = []
            trial_predictions = []
            for trial in range(1, 6):
                filename = trials[loss][algorithm][trial]
                trial_throughputs.append(mean_throughput(filename))
                ss_filename = filename.with_name(f"{filename.stem}_ss.txt")
                # RTT = the average rtt from that trial’s ss samples.
                rtt_ms = mean_rtt(ss_filename)
                trial_predictions.append(mathis_model(loss, rtt_ms, bw))
            throughputs.append(trial_throughputs)
            mathis.append(trial_predictions)
        # Plot five-trial means and ±1 std bands for throughput and Mathis.
        plot_config(
            ax, algorithm, probabilities, throughputs, mathis
        )
    fig.tight_layout()
    # Save the figure when --out is provided; otherwise display it interactively.
    if out:
        fig.savefig(out, dpi=150)
        print(f"saved {out}")
    else:
        plt.show()

if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument(
        "dir",
        type=Path,
        help="directories containing e5 files",
    )
    parser.add_argument("--bw", type=float, default=50.0, help="link capacity in Mbps")
    parser.add_argument("--out", type=Path, help="save the figure here instead of showing it")
    args = parser.parse_args()
    main(args.dir, args.bw, args.out)
