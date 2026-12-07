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
  - this is different from MTU since the MTU is maximum IP packet that can be passed
    the link layer without being broken up, and the ethernet header is added at the link layer
    (meaning doesn't count towards that total)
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

## Experiment 2 - Eliot

To run experiment: `sudo python3 run_experiments.py 5 --experiment-name e2 --buf 0.1 1 4`

To regenerate plots: `python analyze_e2.py data/e2 --out e2.png`

The setup is the same as E1 (C = 50 Mbps, RTT_min = 20 ms), but with
B = 0.1, 1 and 4 BDP (8, 83 and 333 packets). Utilization U is the
mean per-interval iperf3 throughput after 5 s, divided by 50 Mbps.
Queueing delay is the `rtt` from the `ss` samples (after 5 s) minus
20 ms, and we report its mean and its 99th percentile (p99), which we use
as the "peak" (to avoid results skewed by a max). The predicted peak
is B / C = buf \* RTT_min. As in E1, U can't meaningfully exceed 1448 / 1514 = 0.956
because of header overhead (iperf3's sender-side count reads about 0.1% high,
hence the 0.957s).

| Buffer (predicted peak B/C) | Algorithm | Utilization U | Mean queueing delay (ms) | p99 queueing delay (ms) | Retransmissions |
| --------------------------- | --------- | ------------- | ------------------------ | ----------------------- | --------------- |
| 0.1 BDP (2 ms)              | Reno      | 0.758 ± 0.006 | 0.5 ± 0.0                | 2.1 ± 0.0               | 116 ± 7         |
| 0.1 BDP (2 ms)              | CUBIC     | 0.847 ± 0.005 | 0.5 ± 0.0                | 2.0 ± 0.0               | 83 ± 12         |
| 0.1 BDP (2 ms)              | BBR       | 0.929 ± 0.001 | 0.6 ± 0.0                | 2.1 ± 0.0               | 9103 ± 27       |
| 1 BDP (20 ms)               | Reno      | 0.957 ± 0.001 | 11.0 ± 0.0               | 20.4 ± 0.0              | 214 ± 1         |
| 1 BDP (20 ms)               | CUBIC     | 0.956 ± 0.000 | 15.6 ± 0.0               | 20.0 ± 0.1              | 26 ± 0          |
| 1 BDP (20 ms)               | BBR       | 0.936 ± 0.000 | 2.8 ± 0.0                | 7.6 ± 0.3               | 216 ± 1         |
| 4 BDP (80 ms)               | Reno      | 0.957 ± 0.004 | 58.1 ± 0.0               | 80.2 ± 0.0              | 426 ± 4         |
| 4 BDP (80 ms)               | CUBIC     | 0.957 ± 0.000 | 66.2 ± 0.0               | 80.9 ± 0.1              | 37 ± 1          |
| 4 BDP (80 ms)               | BBR       | 0.938 ± 0.002 | 2.9 ± 0.1                | 7.6 ± 0.2               | 0 ± 0           |

![Experiment 2 summary](e2.png)

As expected, Reno and CUBIC consistently utilize the buffer. Specifically,
we see that their p99 queueing delay is about B/C at all levels (slightly above,
by up to about 1 ms, partly because 333 packets of 1514 B take 80.7 ms to drain,
not 80). We also see, as expected, that CUBIC's mean is >= than Reno's mean,
which makes sense given that CUBIC only cuts to 70% instead of 50% and, as we
discussed in E1, grows cwnd faster than Reno after a drop.

As for how their performance changes, we see that
Reno and CUBIC's performance degrade in the B= 0.1 BDP scenario.
This matches our intuition that Reno and CUBIC rely on having buffers to smooth
out their sending rate and allow for constant utilization (since with shallow
buffers, one would expect that cutting cwnd drops it below the BDP, leaving
the link idle for a period of time).
Then, we also see that Reno and CUBIC's performance stays about the same from
B=1 BDP to B=4 BDP scenario, which makes sense since in the B=1 BDP scenario,
the buffer (almost) always had packets in it (Reno's only just empties after
a drop), allowing the high utilization, and thus there were no points when
the link was idle, meaning that adding more packets
to the buffer should simply increase queueing time but not utilization.

Lastly, for BBR, its delay and utilization remained pretty similar across
buffer sizes, which makes sense given that BBR tries to not utilize buffers.
The one big difference is at 0.1 BDP, where BBR retransmitted 9103 packets
(vs. 0 at 4 BDP). We think this is because BBR doesn't back off on loss, so
its bursts (like the 1.25x probing phase) overflow the 8-packet buffer and
get dropped, but it keeps its rate, which is why its utilization stays high.

Putting this together (see the right-most plot), Reno and CUBIC trade delay for
utilization (low delay but poor utilization with a tiny buffer, full utilization
but lots of delay with a big one), while BBR gets low delay and high
utilization at every buffer size.

### RTT over time

We decided to look a little bit closer into this, and so we also plotted
RTT vs time:

![Experiment 2 RTT over time](e2_rtt.png)

What we saw made sense too:

- Reno's RTT basically matches what we'd expect from its cwnd, following
  an AIMD sawtooth at 1 and 4 BDP. This makes sense since the more packets in
  flight, the longer the queueing delay.
- Similarly, CUBIC's RTT also matches what we'd expect from its cwnd, and
  at 4 BDP we even get to see it going into the bandwidth probing stage.
- BBR's RTT remains pretty constant, as expected

Something that did surprise us was the RTT of Reno and CUBIC at 0.1.
This looked very messy and without a clear pattern. To see why, we zoomed
in on cwnd and RTT together for 6 seconds of one trial (`e2_shallow.png`):

![Experiment 2 shallow buffer, zoomed](e2_shallow.png)

When we did this, we noticed that the cwnd(t) plots looked very clean.
Reno demonstrated a standard AIMD sawtooth, and so did CUBIC (making us
think that this is another situation of the Reno-friendly region that Linux's
CUBIC implements; with such a narrow cwnd range, each cycle is short, so the
cubic curve stays below the Reno-like estimate).

Thus, this made us realize that the reason our RTT looks like this is because
most of the time, our RTT is just reflecting noise in transmission time,
while the periodic spikes are caused by the 8-packet buffer filling up (and then
overflowing, leading to the corresponding adjustment and drop in cwnd and RTT).

## Experiment 3 - Eliot

To run experiment: `sudo python3 run_experiments.py 5 --experiment-name e3 --delay1 40ms`

To regenerate output: `python analyze_e3.py data/e3 --out e3.png`

Here, both flows use the same algorithm, but snd0 has an RTT_min of 20 ms and
snd1 has an RTT_min of 80 ms (`--delay 10ms --delay1 40ms`), with B = 1 BDP of snd0's path = 83 packets.
Both flows share the bottleneck queue, so it adds the same queueing delay
to both (about 11 ms for Reno, 14 ms for CUBIC and 19 ms for BBR), which is
why the measured RTT ratio (about 2.5-3) is smaller than the configured 4.
For the numbers, we use the measured RTTs (the mean `rtt` in each sender's `ss` samples after 5 s)
rather than the configured ones.

| Algorithm | x_0 (Mbps) | x_1 (Mbps) | x_0 / x_1   | RTT_1 / RTT_0 | (RTT_1 / RTT_0)² | Jain's index  |
| --------- | ---------- | ---------- | ----------- | ------------- | ---------------- | ------------- |
| Reno      | 35.5 ± 1.9 | 12.2 ± 1.9 | 2.98 ± 0.66 | 2.95 ± 0.01   | 8.71 ± 0.09      | 0.807 ± 0.050 |
| CUBIC     | 26.4 ± 0.7 | 21.7 ± 0.7 | 1.22 ± 0.08 | 2.74 ± 0.01   | 7.49 ± 0.03      | 0.990 ± 0.007 |
| BBR       | 23.7 ± 0.8 | 23.3 ± 0.8 | 1.02 ± 0.07 | 2.54 ± 0.01   | 6.46 ± 0.04      | 0.999 ± 0.001 |

![Experiment 3 Plot](e3.png)

Reno's throughput ratio (2.98) is almost exactly the RTT ratio (2.95), so
x \* RTT is about the same for both flows, as we'd expect from the simple 1 / RTT
model.

### Math / Mathis detour

Interestingly enough, it wasn't close to (RTT_1 / RTT_0)\*\*2 (which
would be 8.7). However, to do our due diligence, we did look into where
that number might've come from. From E5, we saw that the Mathis equation
should model Reno's expected throughput, and the equation is just
`throughput = MSS/RTT * sqrt(3 / 2p) = MSS/RTT * sqrt(3/2)/sqrt(p) `
where `p` = probability of a packet loss.

So, doing our due diligence, we thought about this equation. Intuitively,
one would expect that the slower sender has a higher probability of losing a
packet (if both senders lose at the same events, the slower sender sends fewer
packets between them, so each of its packets is more likely to be a lost one).
Thus, one would expect that `p_drop_snd_1 > p_drop_snd_0`.

Then, from the equation, we could model this intuition by saying `p ∝ 1/throughput`
(meaning as throughput decreases, we should expect our probability of losing a packet to
increase, since the same number of losses is spread over fewer packets). When we try
plugging this into the Mathis equation, we get that

- `throughput0 = MSS/RTT_0 * sqrt(3/2) / sqrt(1/throughput0)`
- `throughput0**2 = (MSS*sqrt(3/2))**2 /RTT_0**2 * throughput0`
- `throughput0 = (MSS*sqrt(3/2))**2 / RTT_0**2`
- Similarly, using the same algebra, we get `throughput1 = (MSS*sqrt(3/2))**2 / RTT_1**2`.

Using these equations, we get that we'd expect `throughput0/throughput1 = RTT_1**2 / RTT_0**2`,
which the assignment did say we might see.

After finding this, we then had to figure out why we didn't see that. As for that answer,
we tried manipulating the equation in a different way. Specifically, if we assume that
probability p is the same for the two senders, then we get
`sqrt(p) = MSS/RTT_1 * sqrt(3/2) / throughput1 = MSS/RTT_0 * sqrt(3/2) / throughput0`,
thus `1/RTT_1 / throughput1 = 1 / RTT_0 / throughput0`, thus
`throughput0/throughput1 = RTT_1/RTT_0`, which is what we observed.

With the math down, all that was missing was the intuition for why this was the case.
After thinking for a bit, we thought that if the two senders were fully "synchronized"
(as in reaching their peaks at the same time). If they were, then we'd expect the
squared scenario. However, if they weren't, then we'd expect that the two senders
would interfere with each other randomly, leading to the same drop probability.

To verify that we were actually in this second case, we counted loss events from
the drops in cwnd. For Reno, snd0 averaged 29 ± 1 loss events while snd1 only averaged 10 ± 1,
and every snd1 loss event had an snd0 loss event within 0.5s, so the senders were
partly synchronized. But snd0 also lost much more often on its own, and in the end
the per-packet loss probabilities came out about equal (p_0 / p_1 = 1.06 ± 0.35).
That basically means we were in the same-p case, which matches the
ratio we observed.

### Back from the detour - Jain's Indexes

Reno's Jain's index never improves over time (it stays
around 0.8), since this uneven split is where it settles, and the large
spread between trials (the ± 0.66 on the ratio) is why its band is so wide.

CUBIC is much less RTT-dependent (1.22 vs the RTT ratio of 2.74), as
expected, which we think is because its cwnd growth depends on the time since
the last loss and not on the RTT. It does take a while to get there though:
Jain's index starts around 0.85 and only reaches about 0.99 after about 20 s.

BBR is even more fair with a throughput ratio of 1.02 and Jain's index about 1 from the start
despite the RTT difference.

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
