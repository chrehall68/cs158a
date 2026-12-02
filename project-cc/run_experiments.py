from argparse import ArgumentParser
from typing import Literal
import subprocess
import dumbbell
from pathlib import Path

CC_TYPE = Literal["reno"] | Literal["cubic"] | Literal["bbr"]
CCS: list[CC_TYPE] = ["reno", "cubic", "bbr"]


# experiments 1 and 2 share the same runner
def e12(
    data_dir: Path,
    experiment_name: str,
    buf: float,
    net: dumbbell.Dumbbell,
    ccs: list[CC_TYPE],
    i: int,
):
    for cc in ccs:
        output_txt = data_dir / f"{experiment_name}_b{buf}_{cc}_t{i}_ss.txt"
        output_json = data_dir / f"{experiment_name}_b{buf}_{cc}_t{i}.json"
        if output_txt.exists():
            # erase
            subprocess.call(["rm", str(output_txt)])
        if output_json.exists():
            subprocess.call(["rm", str(output_json)])
        # takes ~66 seconds total
        # first start the logging script
        net.get("snd0").cmd(
            f"timeout 65 sh -c 'while :; do date +%s.%N; "
            f"ss -tin dst 10.0.0.101:5201; sleep 0.01; done' "
            f"> {output_txt} &"
        )
        # wait a little to make sure the logging script starts
        net.get("snd0").cmd("sleep 1")
        net.get("snd0").cmd(
            f"iperf3 -c 10.0.0.101 -C {cc} -t 60 -i 0.5 " f"-J --logfile {output_json}"
        )
        # wait for logging script to stop
        net.get("snd0").cmd("sleep 5")


def e4(data_dir: Path, net: dumbbell.Dumbbell, buf: float, i: int):
    bbr_txt = data_dir / f"e4_b{buf:g}_bbr_t{i}_snd0_ss.txt"
    bbr_json = data_dir / f"e4_b{buf:g}_bbr_t{i}_snd0.json"
    cubic_txt = data_dir / f"e4_b{buf:g}_cubic_t{i}_snd1_ss.txt"
    cubic_json = data_dir / f"e4_b{buf:g}_cubic_t{i}_snd1.json"
    output_files = (bbr_txt, bbr_json, cubic_txt, cubic_json)
    for file in output_files:
        if file.exists():
            subprocess.call(["rm", str(file)])

    net.get("snd0").cmd(
        f"timeout 65 sh -c 'while :; do date +%s.%N; "
        f"ss -tin dst 10.0.0.101:5201; sleep 0.01; done' "
        f"> {str(bbr_txt)} 2>&1 &"
    )
    net.get("snd1").cmd(
        f"timeout 65 sh -c 'while :; do date +%s.%N; "
        f"ss -tin dst 10.0.0.102:5201; sleep 0.01; done' "
        f"> {str(cubic_txt)} 2>&1 &"
    )
    net.get("snd0").cmd("sleep 1")

    # cubic on snd1, bbr on snd0
    net.get("snd1").cmd(
        f"iperf3 -c 10.0.0.102 -C cubic "
        f"-t 60 -i 0.5 -J --logfile {str(cubic_json)} &"
    )
    net.get("snd0").cmd(
        f"iperf3 -c 10.0.0.101 -C bbr " f"-t 60 -i 0.5 -J --logfile {str(bbr_json)}"
    )
    net.get("snd0").cmd("sleep 5")

def e5(data_dir: Path, net: dumbbell.Dumbbell, ccs: list[CC_TYPE], loss: float, i: int):
    for cc in ccs:
        output_txt = data_dir / f"e5_l{loss:g}_{cc}_t{i}_ss.txt"
        output_json = data_dir / f"e5_l{loss:g}_{cc}_t{i}.json"
        if output_txt.exists():
            # erase
            subprocess.call(["rm", str(output_txt)])
        if output_json.exists():
            subprocess.call(["rm", str(output_json)])

        net.get("snd0").cmd(
            f"timeout 65 sh -c 'while :; do date +%s.%N; "
            f"ss -tin dst 10.0.0.101:5201; sleep 0.01; done' "
            f"> {str(output_txt)} &"
        )
        # wait a little to make sure the logging script starts
        net.get("snd0").cmd("sleep 1")
        net.get("snd0").cmd(
            f"iperf3 -c 10.0.0.101 -C {cc} -t 60 -i 0.5 "
            f"-J --logfile {str(output_json)}"
        )
        # wait for logging script to stop
        net.get("snd0").cmd("sleep 5")

def main(
    experiment_name: str,  # ie e1, e2, etc
    n: int,  # number of trials to take
    congestion_control_types: list[CC_TYPE],
    bw: float = dumbbell.DEFAULT_BW,
    delay: str = dumbbell.DEFAULT_DELAY,
    delay1: str = dumbbell.DEFAULT_DELAY1,
    buffers: list[float] = [dumbbell.DEFAULT_BUF],
    loss: list[float] = [dumbbell.DEFAULT_LOSS],
):
    if experiment_name == "e4" and congestion_control_types != ["bbr", "cubic"]:
        raise ValueError("e4 requires --cc bbr cubic (BBR on snd0, CUBIC on snd1)")

    print("running experiments for", congestion_control_types)
    data_dir = Path("data") / experiment_name
    subprocess.call(["mkdir", "-p", str(data_dir)])

    for i in range(1, n + 1):
        if experiment_name == "e1":
            net = dumbbell.start_net(
                bw,
                delay,
                delay1,
                1.0,
                dumbbell.DEFAULT_LOSS,
            )
            e12(data_dir, "e1", 1, net, congestion_control_types, i)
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
                e12(data_dir, "e2", buf, net, congestion_control_types, i)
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
                e4(data_dir, net, buf, i)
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
                e5(data_dir, net, congestion_control_types, loss_val, i)     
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
        default=dumbbell.DEFAULT_DELAY,
        help="one-way sender delay, e.g. 10ms",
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
