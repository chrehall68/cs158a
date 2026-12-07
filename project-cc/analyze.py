"""
Helpers shared by the analyze_e*.py scripts.

Two kinds of raw data are produced for every trial (see run_experiments.py):
  - <name>.json:   the iperf3 report (per-interval throughput, retransmissions)
  - <name>_ss.txt: samples of `ss -tin` taken about every 10-20 ms (cwnd, rtt, ...)
"""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# <config>_t<trial>_ss.txt, e.g. e1_b1_reno_t3_ss.txt has config e1_b1_reno
SS_NAME = re.compile(r"^(?P<config>.+)_t(?P<trial>\d+)_ss\.txt$")

# bytes in a full-size IP packet; the handout converts bytes to packets with it
MTU = 1500

# slow start (and BBR's startup) are over by this time, in seconds
STEADY_START = 5.0


# --------------------------------------------------------------------------
# Parsing the `ss` sampler files
# --------------------------------------------------------------------------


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


@dataclass
class Trial:
    """The data connection's time series from one trial's ss file."""

    t: np.ndarray  # time since the first sample (s)
    cwnd: np.ndarray  # packets
    unacked: np.ndarray  # packets sent but not yet acknowledged
    rtt: np.ndarray  # smoothed RTT (ms), as reported by ss


def load_trial(filename: Path) -> Trial:
    samples = extract_info(filename)
    if not samples:
        raise ValueError(f"{filename}: no samples with a data connection")
    times = np.array([s["timestamp"] for s in samples])
    cwnd = np.array([int(s["cwnd"]) for s in samples])
    # ss omits "unacked" when nothing is outstanding
    unacked = np.array([int(s.get("unacked", 0)) for s in samples])
    # "rtt:<smoothed>/<variance>"; this is missing before the first RTT sample
    rtt = np.array(
        [float(s["rtt"].split("/")[0]) if "rtt" in s else np.nan for s in samples]
    )
    return Trial(times - times[0], cwnd, unacked, rtt)


def closest_point(t: np.ndarray, y: np.ndarray, grid: np.ndarray) -> np.ndarray:
    idx = np.searchsorted(t, grid, side="right") - 1
    return y[np.clip(idx, 0, len(y) - 1)]


# --------------------------------------------------------------------------
# Finding a trial's files
# --------------------------------------------------------------------------


def find_trials(dir: Path) -> dict[str, list[Path]]:
    """Groups the *_ss.txt files in dir by config (everything before _t<N>)."""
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


def pick_trial(files: list[Path], trial: int) -> Path:
    for f in files:
        if int(SS_NAME.match(f.name)["trial"]) == trial:
            return f
    raise ValueError(f"no trial {trial} among {', '.join(f.name for f in files)}")


def json_path(ss_path: Path) -> Path:
    """the iperf3 report that goes with an ss file"""
    return ss_path.with_name(ss_path.name.removesuffix("_ss.txt") + ".json")


# --------------------------------------------------------------------------
# Reading the iperf3 reports
# --------------------------------------------------------------------------


def mean_throughput(path: Path) -> float:
    """
    returns the steady-state throughput x in Mbps: the mean of the per-interval
    throughput, skipping intervals that start before STEADY_START (slow start)
    """
    with path.open() as f:
        result = json.load(f)
    # each JSON interval has a summed rate in bits/s
    rates = [
        interval["sum"]["bits_per_second"] / 1e6
        for interval in result["intervals"]
        if interval["sum"]["start"] >= STEADY_START
    ]
    if not rates:
        raise ValueError(f"{path}: no intervals start at or after 5 seconds")
    return float(np.mean(rates))


def interval_throughput(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """end time (s) and throughput (Mbps) of every reporting interval of the run"""
    with path.open() as f:
        result = json.load(f)
    sums = [i["sum"] for i in result["intervals"]]
    return (
        np.array([x["end"] for x in sums]),
        np.array([x["bits_per_second"] / 1e6 for x in sums]),
    )


def retransmits(path: Path) -> int:
    """total retransmitted segments over the whole run"""
    with path.open() as f:
        return json.load(f)["end"]["sum_sent"]["retransmits"]


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------


def sample_std(values) -> float:
    """sample standard deviation across trials (the error bars we report)"""
    return float(np.std(values, ddof=1)) if len(values) > 1 else 0.0


def jain_index(xs) -> float:
    """Jain's fairness index (sum x_i)^2 / (n * sum x_i^2), from 1/n to 1"""
    xs = np.asarray(xs, dtype=float)
    return float(xs.sum() ** 2 / (len(xs) * (xs**2).sum()))
