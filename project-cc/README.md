# CC Project

In all tables, unless otherwise stated, we report numbers as
mean ± standard deviation over 5 trials.

## Environments used

- Ubuntu 24.04, AMD Ryzen 5 5600H, 12 cpu cores
- Ubuntu 24.04 (WSL), 8 CPU cores

## Experiment 1 - Eliot

To run experiment: `sudo python3 run_experiments.py 5 --experiment-name e1`

To regenerate plots: `python analyze_e1.py data/e1 --out e1.png`

This writes `e1.png`, `e1_single.png`, `e1_bbr_gain.png` and `e1_bbr_gain_zoom.png`.

Since the experiment didn't specify to set any parameters, we use the
default setup of C = 50 Mbps, RTT_min = 20 ms, and B = 1 BDP = 83 packets.

| Algorithm | Throughput (Mbps) | Average RTT (ms) | Retransmissions |
| --------- | ----------------- | ---------------- | --------------- |
| Reno      | 47.73 ± 0.09      | 30.98 ± 0.01     | 215 ± 3         |
| CUBIC     | 47.78 ± 0.01      | 35.56 ± 0.01     | 26 ± 0          |
| BBR       | 46.82 ± 0.01      | 22.88 ± 0.04     | 216 ± 2         |

> Note: since all of these algorithms have a warmup phase, we decided to
> skip the first 5 s when reporting these averages for throughput and RTT.
> Retransmissions, however, are for the whole run.

> All three are slightly below 50 Mbps, partly because packet headers use some of the link capacity.

### Preliminary gut check

For this experiment, we started by plotting mean `cwnd(t)` (just to make
sure that there were no significant differences in our runs).

![Experiment 1 mean of 5 trials](e1.png)

This showed that Reno and CUBIC were basically the same each time and
that BBR, although off by a couple of ms in each run, was also following
the same pattern of sending packets near the cwnd, then dropping down
to near zero (or rather, exactly 4 packets) each run.

However, it did surprise us that BBR was consistently keeping cwnd near
180ish (slightly more than ~2\*BDP), since our mental model of BBR was
that it tried to send at a rate roughly the bottleneck rate, keeping
about BDP packets in flight. However, after looking more into how BBR
works, we read that cwnd is only an upper limit for BBR and is
controlled by `cwnd_gain * BtlBW * RTprop` (and `cwnd_gain` is set to
2\*BDP after startup, which we also observed in our `*_ss.txt`'s),
while its pacing gain is what actually controls how fast it sends, with
BBR keeping about `pacing_gain * BtlBW * RTprop` packets in flight.
Thus, since we consistently observed BBR having cwnd having slightly
more than 2*BDP and pacing gain was always near 1 (following the
expected BBR gain cycling), then that means BBR knew that
`BtlBW * RTProp` was about BDP (but probably slightly larger) and
was keeping always ~1\*BDP packets in flight.

And, to make sure that that was correct analysis, we also looked at
the average unacked packets, finding that for BBR it was 92.4 ± 0.1 packets,
which we thought makes sense given that BBRs RTT was consistently
above the ideal RTT and that BBRs cwnd was consistently slightly
above the real BDP.

### cwnd over time

Then, feeling confident in our setup, we proceeded to plot
a single run of our experiment as requested:

![Experiment 1 single trial](e1_single.png)

What we saw made sense against our intuition.

- Reno shows the classic AIMD sawtooth with cwnd growing until the
  pipe and queue are full (166 packets), a packet is dropped, and cwnd
  halves to 83. The teeth are curved rather than straight because, as
  we send more packets, the queue grows, and thus queueing delay increases.
- Cubic cuts cwnd from 166 to 116 packets after a loss, lining up
  with how linux sets β = 0.7. Then, as expected, it climbs quickly
  and flattens as it approaches the previous maximum, which is the
  concave part of the cubic function. The next loss happens at about the same point, so we don't really see the probing part again after
  startup.
  - Something interesting we observed was that the second tooth and
    only that tooth is nearly straight. This was very perplexing,
    but after doing some googling, The likely cause is that
    Linux's fast convergence lowered W_max after a loss below the
    earlier peak, leaving the cubic curve slower than CUBIC's
    Reno-friendly estimate, which then set the growth rate.
- BBR has a short startup spike (about 273 packets), then holds cwnd
  near 180 packets. As mentioned earlier, this is to be expected.
  Then, about every 10s, it enters ProbeRTT phase, dropping cwnd to 4
  packets for about 200 ms to re-measure the minimum RTT.

### BBR gain cycling

Just to be safe, we also plotted BBR probe_gain to make sure it
was cycling as described by the algorithm:

Full run:

![BBR pacing gain, full run](e1_bbr_gain.png)

Zoomed to 18-20 s:

![BBR pacing gain, zoomed](e1_bbr_gain_zoom.png)

This was also just as expected. Startup uses a pacing gain of about
2.89, followed by a Drain phase (about 0.34) that empties the queue
Startup built. Then, in the normal ProbeBW phase, BBR does its
normal cycle of (set gain to 1.25 to probe for more bandwidth, then
to 0.75 to drain the queue the probe created, and then back to 1.0 for
a bit). Expectedly, the pacing rate follows (roughly) the gain \* BDP, moving between about 36, 47 and 59 Mbps.

As for other things we noticed, the periodic 10s breaks in the
full-run plot line up with the ProbeRTT drops, and the pulses in the
zoomed plot vary slightly in width, most likely because of sampling
errors (since each of these pulses is defined by the BBR algorithm
in terms of the estimated RTT, which is pretty close to the sampling
rate)

## Experiment 2

```sh
sudo python3 run_experiments.py 5 --experiment-name e2 --buf 0.1 1 4
```

## Experiment 3

```sh
sudo python3 dumbbell.py --bw 50 --delay 10ms --delay1 40ms --buf 1
```

## Experiment 4

To run experiment: `sudo python3 run_experiments.py 5 --experiment-name e4 --cc bbr cubic --buf 0.1 1 4`

To regenerate output: `python analyze_e4.py data/e4`

```
Buffer 0.1 BDP (5 trials)
  BBR throughput share: 0.971 ± 0.001
  CUBIC throughput share: 0.029 ± 0.001
  Jain's fairness index: 0.529 ± 0.001
Buffer 1 BDP (5 trials)
  BBR throughput share: 0.912 ± 0.005
  CUBIC throughput share: 0.088 ± 0.005
  Jain's fairness index: 0.596 ± 0.006
Buffer 4 BDP (5 trials)
  BBR throughput share: 0.456 ± 0.041
  CUBIC throughput share: 0.544 ± 0.041
  Jain's fairness index: 0.987 ± 0.016
```

When the buffers are shallow, BBR dominates because it tries to keep a consistent cwnd based on the estimated bottleneck bandwidth and minimum RTT, regerdless of dropped packets from filled buffers. Meanwhile, CUBIC reduces its cwnd when packets are lost, so with a shallow buffer, it isn't able to grow its cwnd before hitting the buffer limit. With deep buffers, CUBIC can win because it has room to grow its cwnd, allowing it to compete against BBR. This is reflected in the throughput shares and Jain's fairness indices from our experiments (Jain's indeces of close to 1/2 with BBR taking over 90% of the throughput share when buffer size is 0.1 or 1 BDP, but Jain's index close to 1 with BBR/CUBIC sharing around 45%/55% of the throughput share when buffer size is 4 BDP).

## Experiment 5

To run experiment: `sudo python3 run_experiments.py 5 --experiment-name e5 --loss 0.01 0.1 0.5 1 2`

To regenerate plot: `python analyze_e5.py data/e5`

![Experiment 5 Plot](e5.png)

As loss probability increases, throughput for Reno and CUBIC degrade because they reduce their cwnd when packets are lost, while BBR stays constant because it tries to keep a consistent cwnd based on the estimated bottleneck bandwidth and minimum RTT, regerdless of lost packets. The Mathis model prediction closely matches the throughput of Reno as expected, since Mathis models Reno, but it also closely matches CUBIC, as CUBIC also uses loss-based throughput, with the main difference from Reno being that CUBIC ramps up to the sending rate limit where loss was detected quickly but approaches that limit slowly (using the cubic function) rather than using AIMD. The Mathis model expectedly does not match BBR, as BBR uses model-based throughput rather than loss-based throughput.

## Experiment 6
