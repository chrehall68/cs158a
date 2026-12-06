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

import re
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

SS_NAME = re.compile(r"^(?P<config>.+)_t(?P<trial>\d+)_ss\.txt$")


def is_float(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def parse_socket_info(info_line: str) -> dict:
    def inner(tokens: list[str], f):
        for token in tokens:
            # split on the first ":" only, since bbr:(bw:..,mrtt:..) nests more
            kv = token.split(":", 1)
            if len(kv) == 2:
                f(kv[0], kv[1])

    parts = info_line.strip().split()
    out = {"type": parts[0]}

    def bbr_fn(k, v):
        out[f"bbr_{k}"] = v

    def outer_fn(k, v):
        if k == "bbr":
            # need special case for bbr
            bbr_parts = v.strip("()").split(",")
            inner(bbr_parts, bbr_fn)
        else:
            out[k] = v

    inner(parts[1:], outer_fn)
    # unlike the other fields, ss prints "pacing_rate <value>bps" with a space
    if "pacing_rate" in parts:
        out["pacing_rate"] = parts[parts.index("pacing_rate") + 1]
    return out


def extract_info(filename: Path) -> list[dict]:
    # returns one dict per sample that has the iperf3 data connection open.
    with open(filename, "r") as f:
        lines = f.readlines()
    print("reading", filename)

    samples = []
    i = 0
    while i < len(lines):
        # each sample is a timestamp line, the ss header, then an
        # (state line, detail line) pair per socket.
        timestamp = float(lines[i])
        i += 1
        if i >= len(lines):
            break  # `timeout` killed the sampler between `date` and `ss`
        assert lines[i].startswith("State"), f"{filename}:{i + 1}: expected ss header"
        i += 1
        body = []
        while i < len(lines) and not is_float(lines[i]):
            body.append(lines[i])
            i += 1
        # take all details
        sockets = [parse_socket_info(body[j]) for j in range(1, len(body), 2)]
        if len(sockets) < 2:
            continue
        # then take just the data connection
        data_sock = max(sockets, key=lambda s: int(s.get("bytes_acked", 0)))
        data_sock["timestamp"] = timestamp
        samples.append(data_sock)
    return samples


def load_trial(filename: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """returns (time since first sample in s, cwnd, unacked), the latter two in packets"""
    samples = extract_info(filename)
    if not samples:
        raise ValueError(f"{filename}: no samples with a data connection")
    times = np.array([s["timestamp"] for s in samples])
    cwnd = np.array([int(s["cwnd"]) for s in samples])
    # ss omits "unacked" when nothing is outstanding
    unacked = np.array([int(s.get("unacked", 0)) for s in samples])
    return times - times[0], cwnd, unacked


def closest_point(t: np.ndarray, y: np.ndarray, grid: np.ndarray) -> np.ndarray:
    idx = np.searchsorted(t, grid, side="right") - 1
    return y[np.clip(idx, 0, len(y) - 1)]


def find_trials(dir: Path) -> dict[str, list[Path]]:
    assert dir.is_dir(), f"{dir} is not a directory"
    files = sorted(dir.glob("*_ss.txt"))
    groups = defaultdict(list)
    for f in files:
        m = SS_NAME.match(f.name)
        if m is None:
            print(f"skipping {f} (name doesn't match <config>_t<N>_ss.txt)")
            continue
        groups[m["config"]].append(f)
    return dict(sorted(groups.items()))


def plot_config(ax, config: str, files: list[Path], dt: float, steady_start: float):
    trials = [load_trial(f) for f in files]
    # to allow us to report means/stds, we trim trials to min length and then
    # sample at discrete time points (since not all trials are sampled at the same by ss)
    t_end = min(t[-1] for t, _, _ in trials)
    grid = np.arange(0, t_end, dt)
    stacked = np.stack([closest_point(t, c, grid) for t, c, _ in trials])
    mean = stacked.mean(axis=0)
    std = stacked.std(axis=0, ddof=1) if len(trials) > 1 else np.zeros_like(mean)

    for t, c, _ in trials:
        ax.plot(t, c, lw=0.6, alpha=0.3, color="gray")
    ax.plot(grid, mean, lw=1.5, color="C0", label=f"mean of {len(trials)} trials")
    ax.fill_between(
        grid, mean - std, mean + std, color="C0", alpha=0.25, label="±1 std"
    )
    ax.set_title(config)
    ax.set_xlabel("Time since data connection opened (s)")
    ax.set_ylabel("cwnd (packets)")
    ax.legend(loc="upper right")

    # Per-trial scalar summary, reported as mean ± std over trials
    per_trial_mean = [c[t >= steady_start].mean() for t, c, _ in trials]
    per_trial_max = [c.max() for _, c, _ in trials]
    # unacked packets approximate the data in flight, which for BBR is much
    # lower than cwnd (cwnd is only an upper limit there)
    per_trial_unacked = [u[t >= steady_start].mean() for t, _, u in trials]
    per_trial_unacked_median = [np.median(u[t >= steady_start]) for t, _, u in trials]
    sd = lambda xs: np.std(xs, ddof=1) if len(xs) > 1 else 0.0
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


def pick_trial(files: list[Path], trial: int) -> Path:
    for f in files:
        if int(SS_NAME.match(f.name)["trial"]) == trial:
            return f
    raise ValueError(f"no trial {trial} among {', '.join(f.name for f in files)}")


def plot_single_trial(groups: dict[str, list[Path]], trial: int):
    """
    cwnd(t) of one trial per config. Unlike the averaged plot, this keeps the
    exact shape of the sawtooth and dips, which don't line up between trials.
    """
    fig, axes = plt.subplots(
        len(groups), 1, figsize=(10, 4 * len(groups)), squeeze=False
    )
    for ax, (config, files) in zip(axes[:, 0], groups.items()):
        t, cwnd, _ = load_trial(pick_trial(files, trial))
        ax.plot(t, cwnd, lw=0.8)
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
