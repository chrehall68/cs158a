"""
Plot cwnd(t) for E1, both averaged over trials and for a single trial,
plus BBR's gain cycling.

Usage:
    python analyze_e1.py data/e1                 # every config found in the dir
    python analyze_e1.py data/e1 --out e1.png    # save instead of show

With --out e1.png (the averaged plot), the single-trial plot is saved to
e1_single.png, and the BBR gain cycling plots to e1_bbr_gain.png (full run)
and e1_bbr_gain_zoom.png (a short window).

Files are expected to be named <experiment>_<setting>_<algorithm>_t<trial>_ss.txt
(e.g. e1_b1_reno_t3_ss.txt).
"""

from argparse import ArgumentParser
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from analyze import (
    closest_point,
    extract_info,
    find_trials,
    load_trial,
    pick_trial,
    sample_std,
)


def plot_config(ax, config: str, files: list[Path], dt: float, steady_start: float):
    trials = [load_trial(f) for f in files]
    # to allow us to report means/stds, we trim trials to min length and then
    # sample at discrete time points (since not all trials are sampled at the same by ss)
    t_end = min(tr.t[-1] for tr in trials)
    grid = np.arange(0, t_end, dt)
    stacked = np.stack([closest_point(tr.t, tr.cwnd, grid) for tr in trials])
    mean = stacked.mean(axis=0)
    std = stacked.std(axis=0, ddof=1) if len(trials) > 1 else np.zeros_like(mean)

    for tr in trials:
        ax.plot(tr.t, tr.cwnd, lw=0.6, alpha=0.3, color="gray")
    ax.plot(grid, mean, lw=1.5, color="C0", label=f"mean of {len(trials)} trials")
    ax.fill_between(
        grid, mean - std, mean + std, color="C0", alpha=0.25, label="±1 std"
    )
    ax.set_title(config)
    ax.set_xlabel("Time since data connection opened (s)")
    ax.set_ylabel("cwnd (packets)")
    ax.legend(loc="upper right")

    # Per-trial scalar summary, reported as mean ± std over trials
    per_trial_mean = [tr.cwnd[tr.t >= steady_start].mean() for tr in trials]
    per_trial_max = [tr.cwnd.max() for tr in trials]
    # unacked packets approximate the data in flight, which for BBR is much
    # lower than cwnd (cwnd is only an upper limit there)
    per_trial_unacked = [tr.unacked[tr.t >= steady_start].mean() for tr in trials]
    per_trial_unacked_median = [
        np.median(tr.unacked[tr.t >= steady_start]) for tr in trials
    ]
    sd = sample_std
    print(f"{config}: {len(trials)} trials ({', '.join(f.name for f in files)})")
    print(
        f"  steady-state cwnd (t >= {steady_start:g}s): "
        f"{np.mean(per_trial_mean):.1f} ± {sd(per_trial_mean):.1f} packets"
    )
    print(
        f"  steady-state unacked (t >= {steady_start:g}s): "
        f"mean {np.mean(per_trial_unacked):.1f} ± {sd(per_trial_unacked):.1f} packets, "
        f"median {np.mean(per_trial_unacked_median):.1f} ± "
        f"{sd(per_trial_unacked_median):.1f} packets"
    )
    print(
        f"  peak cwnd: {np.mean(per_trial_max):.1f} ± {sd(per_trial_max):.1f} packets"
    )


def plot_single_trial(groups: dict[str, list[Path]], trial: int):
    """
    cwnd(t) of one trial per config. Unlike the averaged plot, this keeps the
    exact shape of the sawtooth and dips, which don't line up between trials.
    """
    fig, axes = plt.subplots(
        len(groups), 1, figsize=(10, 4 * len(groups)), squeeze=False
    )
    for ax, (config, files) in zip(axes[:, 0], groups.items()):
        tr = load_trial(pick_trial(files, trial))
        ax.plot(tr.t, tr.cwnd, lw=0.8)
        ax.set_title(f"{config}, trial {trial}")
        ax.set_xlabel("Time since data connection opened (s)")
        ax.set_ylabel("cwnd (packets)")
    fig.tight_layout()
    return fig


def plot_bbr_gain(filename: Path, start: float = 0.0, window: float = np.inf):
    """
    Shows a single BBR trial's pacing_gain and pacing rate
    over [start, start + window] seconds, by default the whole run
    """
    samples = extract_info(filename)
    t0 = samples[0]["timestamp"]  # same time origin as the cwnd plots
    samples = [
        s
        for s in samples
        if start <= s["timestamp"] - t0 <= start + window and "bbr_pacing_gain" in s
    ]
    if not samples:
        raise ValueError(f"{filename}: no BBR samples in the requested window")
    t = [s["timestamp"] - t0 for s in samples]
    gain = [float(s["bbr_pacing_gain"]) for s in samples]
    rate = [float(s["pacing_rate"].removesuffix("bps")) / 1e6 for s in samples]

    fig, (gain_ax, rate_ax) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    gain_ax.step(t, gain, where="post", lw=0.8)
    gain_ax.set_title(f"BBR ProbeBW gain cycling ({filename.name})")
    gain_ax.set_ylabel("pacing_gain (unitless)")
    rate_ax.step(t, rate, where="post", lw=0.8)
    rate_ax.set_ylabel("Pacing rate (Mbps)")
    rate_ax.set_xlabel("Time since data connection opened (s)")
    fig.tight_layout()
    return fig


def main(
    dir: Path,
    out: Path | None,
    dt: float,
    steady_start: float,
    gain_start: float,
    gain_window: float,
    trial: int,
):
    groups = find_trials(dir)
    if not groups:
        raise SystemExit("no *_ss.txt files found")
    fig, axes = plt.subplots(
        len(groups), 1, figsize=(10, 4 * len(groups)), squeeze=False
    )
    for ax, (config, files) in zip(axes[:, 0], groups.items()):
        plot_config(ax, config, files, dt, steady_start)
    fig.tight_layout()

    # figures keyed by the suffix added to --out's file name
    figures = {"": fig, "_single": plot_single_trial(groups, trial)}
    for config, files in groups.items():
        if config.endswith("_bbr"):
            bbr_file = pick_trial(files, trial)
            figures["_bbr_gain"] = plot_bbr_gain(bbr_file)
            figures["_bbr_gain_zoom"] = plot_bbr_gain(bbr_file, gain_start, gain_window)

    if out:
        for suffix, figure in figures.items():
            path = out.with_name(f"{out.stem}{suffix}{out.suffix}")
            figure.savefig(path, dpi=150)
            print(f"saved {path}")
    else:
        plt.show()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument(
        "dir",
        type=Path,
        help="directories containing *_ss.txt files",
    )
    parser.add_argument(
        "--out", type=Path, help="save the figure here instead of showing it"
    )
    parser.add_argument(
        "--dt",
        type=float,
        default=0.01,
        help="timedelta to use when gridding data to line up samples, in seconds",
    )
    parser.add_argument(
        "--steady-start",
        type=float,
        default=5.0,
        help="ignore samples before this time (s) for the steady-state summary",
    )
    parser.add_argument(
        "--gain-start",
        type=float,
        default=18.0,
        help="start time (s) of the zoomed BBR gain plot",
    )
    parser.add_argument(
        "--gain-window",
        type=float,
        default=2.0,
        help="duration (s) of the zoomed BBR gain plot",
    )
    parser.add_argument(
        "--trial",
        type=int,
        default=1,
        help="trial shown in the single-trial and BBR gain plots",
    )
    args = parser.parse_args()
    main(
        args.dir,
        args.out,
        args.dt,
        args.steady_start,
        args.gain_start,
        args.gain_window,
        args.trial,
    )
