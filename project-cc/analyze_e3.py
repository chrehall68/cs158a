"""
E3: two flows of the same algorithm with different RTTs (snd0 has an RTT_min
of 20 ms and snd1 of 80 ms). Reports each trial's throughput ratio x_0 / x_1
against the measured RTT ratio RTT_1 / RTT_0, and Jain's fairness index.

Usage:
    python analyze_e3.py data/e3                 # print the table, show the plots
    python analyze_e3.py data/e3 --out e3.png    # save the plots instead of showing

Files are expected to be named e3_d<delay1>_<algorithm>_t<trial>_snd<sender>.json,
each with a matching _ss.txt sampler file (e.g. e3_d40_reno_t3_snd0.json).

Loss events (only meaningful for the loss-based algorithms) are counted as drops
of a flow's cwnd by at least 25% within 0.1 s, which is crude. They are used to
compare the flows' per-packet loss probability p_i = events_i / packets_i, so
p_0 / p_1 = (events_0 / x_0) / (events_1 / x_1).
"""

import re
from argparse import ArgumentParser
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from analyze import (
    STEADY_START,
    interval_throughput,
    jain_index,
    load_trial,
    mean_throughput,
    sample_std,
)

ALGORITHMS = ["reno", "cubic", "bbr"]
COLORS = {"reno": "C0", "cubic": "C1", "bbr": "C2"}
WINDOW = 10  # intervals per sliding window for Jain's index (10 * 0.5 s = 5 s)
LOSS_DROP = 0.75  # a loss event is cwnd falling to this fraction of itself...
LOSS_DROP_WITHIN = 0.1  # ...within this many seconds
LOSS_DEBOUNCE = 0.3  # a drop is part of the previous loss event if this close (s)
SYNC_WINDOW = 0.5  # loss events of the two flows this close (s) are "together"
TRIAL_FILE = re.compile(
    r"^e3_d(?P<delay>\d+)_(?P<algorithm>\w+)_t(?P<trial>\d+)_snd0\.json$"
)


@dataclass
class TrialResult:
    x0: float  # steady-state throughput of flow 0 (Mbps)
    x1: float  # steady-state throughput of flow 1 (Mbps)
    rtt0: float  # mean rtt of flow 0 (ms)
    rtt1: float  # mean rtt of flow 1 (ms)
    jain: float  # Jain's index of (x0, x1)
    window_times: np.ndarray  # end time (s) of each sliding window
    window_jain: np.ndarray  # Jain's index over each sliding window
    events0: int  # loss events of flow 0
    events1: int  # loss events of flow 1
    shared_events: float  # share of flow 1's loss events that flow 0 has one near

    @property
    def throughput_ratio(self) -> float:
        return self.x0 / self.x1

    @property
    def rtt_ratio(self) -> float:
        return self.rtt1 / self.rtt0

    @property
    def loss_ratio(self) -> float:
        """p_0 / p_1, the ratio of the flows' per-packet loss probabilities"""
        return (self.events0 / self.x0) / (self.events1 / self.x1)


def loss_event_times(ss_path: Path) -> np.ndarray:
    """times (s) of the loss events after the warmup, from cwnd drops"""
    trial = load_trial(ss_path)
    events: list[float] = []
    for i, (t, cwnd) in enumerate(zip(trial.t, trial.cwnd)):
        if t < STEADY_START or (events and t - events[-1] <= LOSS_DEBOUNCE):
            continue
        after = trial.cwnd[(trial.t > t) & (trial.t <= t + LOSS_DROP_WITHIN)]
        if len(after) and after.min() <= LOSS_DROP * cwnd:
            events.append(float(t))
    return np.array(events)


def mean_rtt(ss_path: Path) -> float:
    trial = load_trial(ss_path)
    rtt = trial.rtt[(trial.t >= STEADY_START) & ~np.isnan(trial.rtt)]
    return float(rtt.mean())


def sliding_jain(x0: np.ndarray, x1: np.ndarray) -> np.ndarray:
    """Jain's index of the two flows' mean throughput over each window of intervals"""
    n = min(len(x0), len(x1))
    return np.array(
        [
            jain_index([x0[i : i + WINDOW].mean(), x1[i : i + WINDOW].mean()])
            for i in range(n - WINDOW + 1)
        ]
    )


def analyze_trial(snd0_json: Path) -> TrialResult:
    snd1_json = snd0_json.with_name(snd0_json.name.replace("_snd0", "_snd1"))
    ends, x0_intervals = interval_throughput(snd0_json)
    _, x1_intervals = interval_throughput(snd1_json)
    x0, x1 = mean_throughput(snd0_json), mean_throughput(snd1_json)
    ss0 = snd0_json.with_name(snd0_json.stem + "_ss.txt")
    ss1 = snd1_json.with_name(snd1_json.stem + "_ss.txt")
    events0, events1 = loss_event_times(ss0), loss_event_times(ss1)
    return TrialResult(
        x0=x0,
        x1=x1,
        rtt0=mean_rtt(ss0),
        rtt1=mean_rtt(ss1),
        jain=jain_index([x0, x1]),
        window_times=ends[WINDOW - 1 :],
        window_jain=sliding_jain(x0_intervals, x1_intervals),
        events0=len(events0),
        events1=len(events1),
        shared_events=float(
            np.mean([np.abs(events0 - t).min() <= SYNC_WINDOW for t in events1])
        )
        if len(events0) and len(events1)
        else float("nan"),
    )


def load_results(directory: Path) -> dict[str, list[TrialResult]]:
    results: dict[str, list[TrialResult]] = {}
    for path in sorted(directory.glob("e3_*_snd0.json")):
        match = TRIAL_FILE.match(path.name)
        if match is None:
            print(f"skipping {path.name}")
            continue
        results.setdefault(match["algorithm"], []).append(analyze_trial(path))
    if not results:
        raise FileNotFoundError(f"no Experiment 3 result files found in {directory}")
    return {a: results[a] for a in ALGORITHMS if a in results}


def stats(trials: list[TrialResult], field: str) -> tuple[float, float]:
    values = [getattr(t, field) for t in trials]
    return float(np.mean(values)), sample_std(values)


def format_report(results: dict[str, list[TrialResult]]) -> str:
    lines = ["mean ± std over trials"]
    for algorithm, trials in results.items():

        def fmt(field: str, digits: int) -> str:
            mean, std = stats(trials, field)
            return f"{mean:.{digits}f} ± {std:.{digits}f}"

        squared = [t.rtt_ratio**2 for t in trials]
        lines.append(
            f"{algorithm:6} ({len(trials)} trials): "
            f"x_0 = {fmt('x0', 1)}, x_1 = {fmt('x1', 1)} Mbps; "
            f"x_0/x_1 = {fmt('throughput_ratio', 2)}; "
            f"RTT_0 = {fmt('rtt0', 1)}, RTT_1 = {fmt('rtt1', 1)} ms; "
            f"RTT_1/RTT_0 = {fmt('rtt_ratio', 2)}, squared = "
            f"{np.mean(squared):.2f} ± {sample_std(squared):.2f}; "
            f"Jain = {fmt('jain', 3)}"
        )
        lines.append(
            f"       loss events: snd0 = {fmt('events0', 0)}, snd1 = {fmt('events1', 0)}; "
            f"snd1 events with a snd0 event within {SYNC_WINDOW:g} s: "
            f"{fmt('shared_events', 2)}; p_0/p_1 = {fmt('loss_ratio', 2)}"
        )
    return "\n".join(lines)


def plot(results: dict[str, list[TrialResult]]):
    fig, (ratio_ax, jain_ax) = plt.subplots(1, 2, figsize=(14, 5))

    # left: how the measured throughput ratio compares to the RTT ratio model
    positions = np.arange(len(results))
    for i, (algorithm, trials) in enumerate(results.items()):
        mean, std = stats(trials, "throughput_ratio")
        ratio_ax.bar(i, mean, yerr=std, capsize=4, color=COLORS[algorithm])
        rtt_mean, rtt_std = stats(trials, "rtt_ratio")
        squared = [t.rtt_ratio**2 for t in trials]
        ratio_ax.errorbar(
            i - 0.15,
            rtt_mean,
            yerr=rtt_std,
            color="black",
            marker="_",
            markersize=22,
            capsize=3,
            label="RTT_1 / RTT_0" if i == 0 else None,
        )
        ratio_ax.errorbar(
            i + 0.15,
            np.mean(squared),
            yerr=sample_std(squared),
            color="gray",
            marker="_",
            markersize=22,
            capsize=3,
            label="(RTT_1 / RTT_0)²" if i == 0 else None,
        )
    ratio_ax.axhline(1, color="black", linestyle=":", linewidth=0.8)
    ratio_ax.set_xticks(positions, list(results))
    ratio_ax.set_ylabel("Throughput ratio x_0 / x_1")
    ratio_ax.set_title("Throughput ratio (bars) vs. RTT ratio")
    ratio_ax.legend()

    # right: Jain's index over a sliding 5 s window, mean ± std over trials
    for algorithm, trials in results.items():
        n = min(len(t.window_jain) for t in trials)
        stacked = np.stack([t.window_jain[:n] for t in trials])
        mean, std = stacked.mean(axis=0), stacked.std(axis=0, ddof=1)
        times = trials[0].window_times[:n]
        jain_ax.plot(times, mean, color=COLORS[algorithm], label=algorithm)
        jain_ax.fill_between(
            times, mean - std, mean + std, color=COLORS[algorithm], alpha=0.25
        )
    jain_ax.axhline(0.5, color="black", linestyle=":", linewidth=0.8)
    jain_ax.set_xlabel("Time at the end of the 5 s window (s)")
    jain_ax.set_ylabel("Jain's fairness index J")
    jain_ax.set_ylim(0.45, 1.02)
    jain_ax.set_title("Jain's index over a sliding 5 s window")
    jain_ax.legend()
    fig.tight_layout()
    return fig


def main(directory: Path, out: Path | None):
    results = load_results(directory)
    print(format_report(results))
    fig = plot(results)
    if out:
        fig.savefig(out, dpi=150)
        print(f"saved {out}")
    else:
        plt.show()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("dir", type=Path, help="directory containing e3 files")
    parser.add_argument(
        "--out", type=Path, help="save the figure here instead of showing it"
    )
    args = parser.parse_args()
    main(args.dir, args.out)
