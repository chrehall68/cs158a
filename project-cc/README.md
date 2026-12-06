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

This showed that Reno and CUBIC were basically the same each time.
Similarly, although the different BBR runs were off from each other
by a fraction of a second, BBR was also following the same pattern of
keeping cwnd roughly constant, then dropping it to near zero (or
rather, exactly 4 packets) each run, then repeating.

However, it did surprise us that BBR was consistently keeping cwnd near
180ish (slightly more than ~2\*BDP), since our mental model of BBR was
that it tried to send at roughly the bottleneck rate, keeping about
BDP packets in flight. After looking more into how BBR works, we read
that cwnd is only an upper limit for BBR. That limit is
`cwnd_gain * BtlBW * RTprop`, and `cwnd_gain` is 2 after startup
(which we also observed in our `*_ss.txt`'s). Meanwhile, what actually controls
how fast BBR sends is its pacing rate, `pacing_gain * BtlBW`. Since the
pacing gain averages 1 over its cycle (see below), BBR sends at about
the bottleneck rate, keeping about `BtlBW * RTprop` ~ 1\*BDP packets
in flight.

We checked this against our data. BBR's own estimate (`bw` times `mrtt`
from the `ss` output, divided by the MSS) had a median of 82.8 packets,
essentially the true BDP of 83. This was a bit surprising since 2*that
is only 166ish, not 180. After looking at the Linux source
[`tcp_bbr.c`](https://github.com/torvalds/linux/blob/v6.8/net/ipv4/tcp_bbr.c),
we saw that Linux's implementation of BBR also increases cwnd by some
additive factors, specifically adding `bbr_ack_aggregation_cwnd` (space
for extra bursty acks it seems), `3 * tso_segs_goal`, and rounding up to an even number.
Unfortunately, due to time constraints, we didn't get to test out how much each of
these factors contributes.
.
To make sure our analysis was correct, we also looked at the average
number of unacked packets (as a proxy for packets in flight), once the
first 5 s had passed:

| Algorithm | cwnd (packets) | unacked (packets) |
| --------- | -------------- | ----------------- |
| Reno      | 129.1 ± 0.0    | 129.2 ± 0.1       |
| CUBIC     | 148.2 ± 0.0    | 147.6 ± 0.0       |
| BBR       | 177.5 ± 0.3    | 92.4 ± 0.1        |

For Reno and CUBIC, cwnd is what limits sending, so unacked follows cwnd.
For BBR, it is about half of cwnd. It is slightly above the BDP of 83,
which makes sense since BBR's RTT is above the ideal 20 ms
(46.8 Mbps \* 22.9 ms / (1448 B \* 8) ~ 92 packets).

### cwnd over time

Then, feeling confident in our setup, we proceeded to plot
a single run of our experiment as requested:

![Experiment 1 single trial](e1_single.png)

What we saw made sense against our intuition.

- Reno shows the classic AIMD sawtooth with cwnd growing until the
  pipe and queue are full (166 packets), a packet is dropped, and cwnd
  halves to 83. As expected, the teeth are slightly curved because
  the RTT (and thus by extension the rate at which we increase our cwnd)
  grows due to queueing delay as we send more packets.
- Cubic cuts cwnd from 166 to 116 packets after a loss, lining up
  with how Linux sets β = 0.7. Then, as expected, it climbs quickly
  and flattens as it approaches the previous maximum, which is the
  concave part of the cubic function. The next loss happens at about
  the same point, so we don't really see the probing part again after
  startup.
  - Something interesting we observed was that the second tooth, and
    only that tooth, is nearly straight. This was very perplexing.
    Our best explanation comes from looking at [this RFC](https://www.rfc-editor.org/info/rfc9438/#section-4.3),
    which details how CUBIC sets its growth rate to be like Reno's
    in what it calls the Reno-friendly region (Linux enables this by
    default, as `tcp_friendliness`). It also enables "fast convergence"
    by default (RFC section 4.7). That mechanism is what we think
    put us in the Reno-friendly region: the loss at the end of startup
    happened at a cwnd of about 173 (so W_max = 173), and the next loss
    happened at 166, which is less than that previous W_max. So, fast
    convergence lowered W_max to 166 \* (1 + β) / 2 ≈ 141.
    With W_max = 141 and a restart from 116, the cubic curve W_cubic(t)
    is lower than the Reno-friendly estimate W_est(t), which grows by
    3(1 - β)/(1 + β) ≈ 0.53 packets per RTT. CUBIC uses
    whichever is larger, so it follows W_est(t), which is nearly straight, and
    keeps growing in a straight line past W_max (141), up to the next loss at 166.
    At that loss, cwnd (166) is not below W_max (141), so W_max is
    set to 166 again and the normal concave shape returns.
- BBR has a short startup spike (about 273 packets), then holds cwnd
  near 180 packets. As mentioned earlier, this is to be expected.
  Then, about every 10s, it enters ProbeRTT phase, dropping cwnd to 4
  packets for about 200 ms to re-measure the minimum RTT.

### Other surprises

Going back to the table at the top of this section:

- Going back to the throughput results: to see that Reno and CUBIC both reach throughput
  of about 47.7 Mbps, which is about all that is available given header overhead.
  We estimated the size of each packet on the link in this analysis by adding up its headers:
  - 1448 B of TCP payload (the `mss` in our `ss` output)
  - 32 B of TCP header (20 B plus a 12 B timestamp option)
  - 20 B of IP header
  - 14 B of Ethernet header
  - total = 1514 B.
- This matches what our data shows too since 1448 / 1514 = 95.6% of the
  50 Mbps, or 47.8 Mbps (basically what we observed from Reno and Cubic,
  which never leave the link idle because the buffer is deep enough).
- As for BBR, it is about 0.9 Mbps (~2%) lower. This matches what we'd
  expect from the effects of ProbeRTT since, because of the ProbeRTT stage,
  BBR sends almost nothing for about 200 ms out of every 10 s, which is also about 2%.

- For RTT, we were also a bit surprised to see the average
  RTTs, but then it makes sense when you think about it.
  After all, BBR keeps the queue almost empty, hence there
  would be almost no queueing delay, while
  Reno and CUBIC keep the queue filled, hence why they have more
  queueing delay. Additionally, CUBIC's average cwnd is higher
  than Reno's (because the cubic function ramps up faster than AIMD),
  and so that explains why it would have higher queueing delay on
  average too.
- Then for retransmissions, we were somewhat surprised by
  the large amount. After all, there definitely weren't O(215) sawtooth teeth.
  After looking into it more, we saw that most of Reno's and BBR's ~215
  retransmissions happen in the first second (in trial 1: 171 of 217 for Reno, and
  214 of 214 for BBR). This makes sense intuitively since their startup
  phases both cause them to overshoot the 166-packet limit (Reno's cwnd peaks
  at about 310, BBR's at 273), thereby leading to a lot of packet loss. After
  that, BBR had none, while Reno had a couple per loss event. CUBIC's
  startup is gentler (9 retransmissions in the first second), and
  it then loses only about one packet per tooth, so it has far fewer overall.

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
a bit). Expectedly, the pacing rate follows the gain \* BtlBW (about 47 Mbps),
moving between about 36 (0.75), 47 (1.0) and 59 Mbps (1.25).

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
