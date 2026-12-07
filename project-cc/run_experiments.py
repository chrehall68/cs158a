from argparse import ArgumentParser
from typing import Literal
from mininet.net import Mininet
import subprocess
import dumbbell
from pathlib import Path

CC_TYPE = Literal["reno"] | Literal["cubic"] | Literal["bbr"]
CCS: list[CC_TYPE] = ["reno", "cubic", "bbr"]


def format_basename(output_basename: str) -> tuple[str, str]:
    # clean up existing records if already exist
    ss_txt = f"{output_basename}_ss.txt"
    output_json = f"{output_basename}.json"
    if Path(ss_txt).exists():
        # erase
        subprocess.call(["rm", ss_txt])
    if Path(output_json).exists():
        subprocess.call(["rm", output_json])
    return ss_txt, output_json


def record_single_flow(net: Mininet, output_basename: str, cc: CC_TYPE):
    """
    records the 60 seconds of single flow traffic
    on an already started net, taking ~66 seconds total

    If the records already exist, they will be deleted.

    Args:
        output_basename (str): ie `e1_b1_cubic_t1`. No trailing file type or _ss, and no leading data dir
        cc (CC_TYPE): congestion control algorithm to run
    """

    # clean up existing records if already exist
    ss_txt, output_json = format_basename(output_basename)
    # then start the logging script
    net.get("snd0").cmd(
        f"timeout 65 sh -c 'while :; do date +%s.%N; "
        f"ss -tin dst 10.0.0.101:5201; sleep 0.01; done' "
        f"> {ss_txt} &"
    )
    # wait a little to make sure the logging script starts
    net.get("snd0").cmd("sleep 1")
    net.get("snd0").cmd(
        f"iperf3 -c 10.0.0.101 -C {cc} -t 60 -i 0.5 -J --logfile {output_json}"
    )
    # wait for logging script to stop
    net.get("snd0").cmd("sleep 5")


def record_two_flows(
    net: Mininet,
    output_basename1: str,
    cc1: CC_TYPE,
    output_basename2: str,
    cc2: CC_TYPE,
):
    """
    records the 60 seconds of two flow traffic
    on an already started net, taking ~66 seconds total

    If the records already exist, they will be deleted.

    Args:
        output_basename1 (str): ie `e1_b1_cubic_t1`. No trailing file type or _ss
        cc1 (CC_TYPE): congestion control algorithm to run when sending from snd0 to rcv0
        output_basename2 (str): ie `e1_b1_cubic_t1`. No trailing file type or _ss
        cc2 (CC_TYPE): congestion control algorithm to run when sending from snd1 to rcv1
    """

    # clean up existing records if already exist
    ss1, json1 = format_basename(output_basename1)
    ss2, json2 = format_basename(output_basename2)
    # start recording ss records
    net.get("snd0").cmd(
        f"timeout 65 sh -c 'while :; do date +%s.%N; "
        f"ss -tin dst 10.0.0.101:5201; sleep 0.01; done' "
        f"> {ss1} 2>&1 &"
    )
    net.get("snd1").cmd(
        f"timeout 65 sh -c 'while :; do date +%s.%N; "
        f"ss -tin dst 10.0.0.102:5201; sleep 0.01; done' "
        f"> {ss2} 2>&1 &"
    )
    net.get("snd0").cmd("sleep 1")

    # then start the flows
    net.get("snd1").cmd(
        f"iperf3 -c 10.0.0.102 -C {cc2} -t 60 -i 0.5 -J --logfile {json2} &"
    )
    net.get("snd0").cmd(
        f"iperf3 -c 10.0.0.101 -C {cc1} -t 60 -i 0.5 -J --logfile {json1}"
    )
    net.get("snd0").cmd("sleep 5")


# experiments 1 and 2 share the same runner
def e12(
    data_dir: Path,
    experiment_name: str,
    buf: float,
    net: Mininet,
    ccs: list[CC_TYPE],
    i: int,
):
    for cc in ccs:
        record_single_flow(
            net, str(data_dir / f"{experiment_name}_b{buf}_{cc}_t{i}"), cc
        )


def e5(data_dir: Path, net: Mininet, ccs: list[CC_TYPE], loss: float, i: int):
    for cc in ccs:
        record_single_flow(net, str(data_dir / f"e5_l{loss:g}_{cc}_t{i}"), cc)


def main(
    experiment_name: str,  # ie e1, e2, etc
    n: int,  # number of trials to take
    congestion_control_types: list[CC_TYPE],
    bw: float = dumbbell.DEFAULT_BW,
    delays: list[str] = [dumbbell.DEFAULT_DELAY],
    delay1: str | None = dumbbell.DEFAULT_DELAY1,
    buffers: list[float] = [dumbbell.DEFAULT_BUF],
    loss: list[float] = [dumbbell.DEFAULT_LOSS],
):
    if experiment_name == "e4" and congestion_control_types != ["bbr", "cubic"]:
        raise ValueError("e4 requires --cc bbr cubic (BBR on snd0, CUBIC on snd1)")
    if experiment_name == "e6" and congestion_control_types != ["cubic", "reno"]:
        raise ValueError("e6 requires --cc cubic reno (CUBIC on snd0, Reno on snd1)")
    # every experiment except e6 uses a single delay
    delay = delays[0]

    print("running experiments for", congestion_control_types)
    data_dir = Path("data") / experiment_name
    subprocess.call(["mkdir", "-p", str(data_dir)])

    for trial_num in range(1, n + 1):
        if experiment_name == "e1":
            assert delay == dumbbell.DEFAULT_DELAY
            assert delay1 is None
            net = dumbbell.start_net(
                bw,
                delay,
                delay1,
                1.0,
                dumbbell.DEFAULT_LOSS,
            )
            e12(data_dir, "e1", 1, net, congestion_control_types, trial_num)
            dumbbell.stop_net(net)
        elif experiment_name == "e2":
            for buf in buffers:
                net = dumbbell.start_net(
                    bw,
                    delay,
                    delay1,
                    buf,
                    dumbbell.DEFAULT_LOSS,
                )
                e12(data_dir, "e2", buf, net, congestion_control_types, trial_num)
                dumbbell.stop_net(net)
        elif experiment_name == "e3":
            assert bw == 50.0
            assert delay1 is not None and delay1 == "40ms"
            assert delay == dumbbell.DEFAULT_DELAY == "10ms"
            net = dumbbell.start_net(bw, delay, "40ms", 1.0, dumbbell.DEFAULT_LOSS)
            for cc in congestion_control_types:
                # run both flows with the same algorithm
                record_two_flows(
                    net,
                    str(data_dir / f"e3_d40_{cc}_t{trial_num}_snd0"),
                    cc,
                    str(data_dir / f"e3_d40_{cc}_t{trial_num}_snd1"),
                    cc,
                )
            dumbbell.stop_net(net)
        elif experiment_name == "e4":
            for buf in buffers:
                net = dumbbell.start_net(
                    bw,
                    delay,
                    delay1,
                    buf,
                    dumbbell.DEFAULT_LOSS,
                )
                record_two_flows(
                    net,
                    str(data_dir / f"e4_b{buf:g}_bbr_t{trial_num}_snd0"),
                    "bbr",
                    str(data_dir / f"e4_b{buf:g}_cubic_t{trial_num}_snd1"),
                    "cubic",
                )
                dumbbell.stop_net(net)
        elif experiment_name == "e5":
            for loss_val in loss:
                net = dumbbell.start_net(
                    bw,
                    delay,
                    delay1,
                    dumbbell.DEFAULT_BUF,
                    loss_val,
                )
                e5(data_dir, net, congestion_control_types, loss_val, trial_num)
                dumbbell.stop_net(net)
        elif experiment_name == "e6":
            # CUBIC vs Reno with equal RTTs; sweep the path delay (and so the BDP)
            for d in delays:
                net = dumbbell.start_net(bw, d, None, 1.0, dumbbell.DEFAULT_LOSS)
                ms = dumbbell.to_ms(d)
                record_two_flows(
                    net,
                    str(data_dir / f"e6_d{ms:g}_cubic_t{trial_num}_snd0"),
                    "cubic",
                    str(data_dir / f"e6_d{ms:g}_reno_t{trial_num}_snd1"),
                    "reno",
                )
                dumbbell.stop_net(net)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("n", type=int)
    parser.add_argument("--experiment-name", type=str)
    parser.add_argument("--cc", type=str, nargs="+", default=CCS)
    parser.add_argument(
        "--bw",
        type=float,
        default=dumbbell.DEFAULT_BW,
        help="bottleneck capacity in Mbps",
    )
    parser.add_argument(
        "--delay",
        type=str,
        nargs="+",
        default=[dumbbell.DEFAULT_DELAY],
        help="one-way sender delay(s), e.g. 10ms; e6 sweeps several",
    )
    parser.add_argument(
        "--delay1",
        type=str,
        default=dumbbell.DEFAULT_DELAY1,
        help="one-way receiver delay, e.g. 10ms",
    )
    parser.add_argument(
        "--buf",
        type=float,
        nargs="+",
        default=[dumbbell.DEFAULT_BUF],
        help="bottleneck buffer sizes in BDP units",
    )
    parser.add_argument(
        "--loss",
        type=float,
        nargs="+",
        default=[dumbbell.DEFAULT_LOSS],
        help="random bottleneck loss in percent",
    )
    args = parser.parse_args()
    main(
        args.experiment_name,
        args.n,
        args.cc,
        args.bw,
        args.delay,
        args.delay1,
        args.buf,
        args.loss,
    )
