"""
Report each flow’s throughput share x_i / (x_0 + x_1) and Jain’s index for each buffer size.

Usage:
    python analyze_e4.py data/e4                 # every config found in the dir
    python analyze_e4.py data/e4 --out e4.png    # save instead of show

Files are expected to be named <experiment>_<setting>_<algorithm>_t<trial>_snd<sender>.json
(e.g. e4_b1_bbr_t3_snd0.json).
"""

import json
import re
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path

import numpy as np

FILENAME = re.compile(
    r"^e4_b(?P<buffer>\d+(?:\.\d+)?)_(?P<algorithm>bbr|cubic)_"
    r"t(?P<trial>\d+)_snd(?P<sender>[01])\.json$"
)


def mean_throughput(path: Path) -> float: # return mean throughput in Mbps, skipping intervals that start before 5 s (slow start)
    with path.open() as f:
        result = json.load(f)
    # each JSON interval has a summed rate in bits/s; E4 uses steady-state rates.
    rates = [
        interval["sum"]["bits_per_second"] / 1e6
        for interval in result["intervals"]
        if interval["sum"]["start"] >= 5.0
    ]
    if not rates:
        raise ValueError(f"{path}: no intervals start at or after 5 seconds")
    return np.mean(rates)


def load_trials(directory: Path) -> dict[float, dict[int, dict[str, Path]]]: # pair BBR and CUBIC result files by buffer size and trial
    trials = defaultdict(lambda: defaultdict(dict))
    for path in directory.glob("e4_*.json"):
        match = FILENAME.match(path.name)
        if match is None:
            continue

        # snd0 is BBR and snd1 is CUBIC in the E4 trial commands.
        algorithm = match["algorithm"]
        expected_sender = "0" if algorithm == "bbr" else "1"
        if match["sender"] != expected_sender:
            raise ValueError(f"{path.name}: {algorithm} uses unexpected sender")

        buffer = float(match["buffer"])
        trial = int(match["trial"])
        if algorithm in trials[buffer][trial]:
            raise ValueError(f"duplicate {algorithm} result for buffer {buffer:g}, trial {trial}")
        trials[buffer][trial][algorithm] = path
    if not trials:
        raise FileNotFoundError(f"no Experiment 4 result files found in {directory}")
    
    # Expected format checking
    # E4 compares the three buffer sizes 0.1, 1.0, and 4.0 BDP
    expected_buffers = {0.1, 1.0, 4.0}
    if set(trials) != expected_buffers:
        raise ValueError(
            f"expected buffer sizes {sorted(expected_buffers)}, found {sorted(trials)}"
        )
    for buffer, buffer_trials in trials.items():
        for trial, pair in buffer_trials.items():
            if set(pair) != {"bbr", "cubic"}:
                raise ValueError(
                    f"buffer {buffer:g}, trial {trial}: need both BBR and CUBIC files"
                )
    return dict(sorted(trials.items()))


def sample_std(values: list[float]) -> float:# Return sample standard deviation across trials
    return np.std(values, ddof=1) if len(values) > 1 else 0.0


def main(directory: Path, out: Path | None):
    report = [] # create full report string so can print to console or file
    for buffer, buffer_trials in load_trials(directory).items():
        # five trials of each configuration
        if sorted(buffer_trials) != [1, 2, 3, 4, 5]:
            raise ValueError(
                f"buffer {buffer:g}: expected trials t1 through t5, "
                f"found {sorted(buffer_trials)}"
            )
        rows = []
        for trial, files in sorted(buffer_trials.items()):
            bbr = mean_throughput(files["bbr"])
            cubic = mean_throughput(files["cubic"])
            total = bbr + cubic
            if total <= 0:
                raise ValueError(f"buffer {buffer:g}, trial {trial}: total throughput is zero")
            # compute each trial's shares and two-flow Jain index before aggregating trials.
            # x_i / (x_0 + x_1)
            bbr_share = bbr / total
            cubic_share = cubic / total
            # J = (Σ x_i)² / (n · Σ x_i²), with n = 2 flows.
            jain = total**2 / (2 * (bbr**2 + cubic**2))
            rows.append((bbr_share, cubic_share, jain))

        bbr_shares = [row[0] for row in rows]
        cubic_shares = [row[1] for row in rows]
        jain_indices = [row[2] for row in rows]
        report.append(f"Buffer {buffer:g} BDP ({len(rows)} trials)")
        report.append(
            f"  BBR throughput share: {np.mean(bbr_shares):.3f} ± "
            f"{sample_std(bbr_shares):.3f}"
        )
        report.append(
            f"  CUBIC throughput share: {np.mean(cubic_shares):.3f} ± "
            f"{sample_std(cubic_shares):.3f}"
        )
        # J = 1 means the flows share equally, and J = 1/n means one flow takes everything.
        report.append(
            f"  Jain's fairness index: {np.mean(jain_indices):.3f} ± "
            f"{sample_std(jain_indices):.3f}"
        )

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(report) + "\n", encoding="utf-8")
        print(f"saved {out}")
    else:
        print("\n".join(report))


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument(
        "dir",
        type=Path,
        help="directories containing e4 files",
    )
    parser.add_argument(
        "--out", type=Path, help="save the output here instead of logging to stdout"
    )
    args = parser.parse_args()
    main(args.dir, args.out)
