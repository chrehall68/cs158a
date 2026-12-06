# CC Project

## Environments used
- Ubuntu 24.04 (WSL), 8 CPU cores (E1–E5)
- Fedora 45, native Linux (no VM), kernel 7.3.6-300.fc45.x86_64, 16 CPU cores (E6)

## Experiment 1


## Experiment 2


## Experiment 3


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

Question: When CUBIC and Reno share a link under identical conditions, does one
take more than its fair share, and does that depend on how long the network
path is?

CUBIC is the default in Linux, and Reno-style TCP is still common, so this
matchup happens all the time in real networks, but none of E1–E5 tests it. We
run one CUBIC flow against one Reno flow with the same round-trip time and the
same buffer, and change only the path delay.

### Hypothesis
When a packet is lost, CUBIC and Reno both shrink cwnd. They differ in how they
grow it back:
- **Reno** adds 1 packet each round trip. On a long path, round trips are slow,
so Reno grows back slowly.
- **CUBIC** grows based on time (seconds since the loss). The length of the
round trip doesn't matter.

CUBIC also has a "never be slower than Reno" rule (RFC 8312, the CUBIC spec,
calls this the "TCP-friendly region"). It keeps track of how big
Reno's cwnd would be, and if that is bigger than its own, it uses Reno's
instead. On a short path, Reno grows quickly, so this rule kicks in and CUBIC
behaves just like Reno.

On a long path, the gap is big. With a 100 ms round trip, Reno needs about 21 s
to grow back after a loss, while CUBIC needs about 7 s.

**Prediction** (both flows have the same round-trip time and share the same
buffer):
- On a short path, CUBIC and Reno split the link about 50/50.
- The longer the path, the more of the link CUBIC takes, and the less fair the
split becomes (Jain's index goes down).

### Setup
- 50 Mbps bottleneck, buffer = 1 × BDP, no random loss, both flows with the
same delay (`--delay1` unset).
- CUBIC on snd0 → rcv0 and Reno on snd1 → rcv1, started together (as in E3/E4).
Each run lasts 60 s, with 5 trials per delay.
- Only `--delay` changes: 5, 20 and 50 ms, which gives RTT_min of 10, 40 and
100 ms and BDP of 42, 167 and 417 packets. We change delay rather than
bandwidth so the emulation's CPU load stays the same.
- Unlike E3 (same algorithm, different RTTs) and E4 (BBR vs CUBIC, varying
buffer), this setup removes RTT unfairness and the loss-based vs model-based
difference. The only difference left is each algorithm's growth rule.

To run experiment: `sudo python3 run_experiments.py 5 --experiment-name e6 --cc cubic reno --delay 5ms 20ms 50ms`

To regenerate output: `python analyze_e6.py data/e6 --out e6.png --cwnd-out e6_cwnd.png`

### Results
Each number is the mean ± standard deviation over 5 trials. Throughput is each
flow's average speed, ignoring the first 5 s (slow start). RTT is the average
RTT from the `ss` samples.

| delay (RTT_min) | BDP (pkts) | CUBIC (Mbps) | Reno (Mbps) | CUBIC share | Jain's index | avg RTT (ms) |
|---|---|---|---|---|---|---|
| 5 ms (10 ms) | 42 | 25.59 ± 0.48 | 22.24 ± 0.48 | 0.535 ± 0.010 | 0.995 ± 0.003 | 17.0 ± 0.1 |
| 20 ms (40 ms) | 167 | 28.53 ± 3.39 | 19.34 ± 3.46 | 0.596 ± 0.072 | 0.952 ± 0.051 | 68.7 ± 0.8 |
| 50 ms (100 ms) | 417 | 34.86 ± 3.49 | 13.19 ± 3.67 | 0.726 ± 0.075 | 0.826 ± 0.090 | 169.1 ± 4.8 |

Both flows measured almost the same RTT (within 0.3 ms), so the table shows one
RTT column.

![Experiment 6 shares](e6.png)

![Experiment 6 cwnd traces](e6_cwnd.png)

### Explanation
**The prediction was correct.** On the shortest path, CUBIC and Reno split the
link almost evenly (CUBIC got 53.5%, Jain's index 0.995). As the path got
longer, CUBIC's share grew to 59.6% and then 72.6%. On the longest path, CUBIC
was about 2.6× faster than Reno, even though both flows had the same RTT, the
same queue and the same losses.

**Short path (5 ms delay): CUBIC acts like Reno.** In the top cwnd plot, both
flows go up and down quickly, with a loss about every 0.5–1 s. After a loss,
Reno only needs about 0.4 s to climb back (1 packet per 17 ms round trip).
CUBIC's own curve would need about 3.2 s. Reno is faster here, so CUBIC
switches to its Reno-friendly mode and grows at Reno's speed. That is why the
split is close to 50/50. CUBIC still gets slightly more (53.5%) because after a
loss it only drops to 70% of its cwnd, while Reno drops to 50%.

**Long path (50 ms delay): CUBIC wins.** The bottom cwnd plot shows why:
- **Both flows lose packets at the same moments.** The queue overflows when the
two cwnds add up to about 834 packets (BDP + buffer). That happens about every
12.5 s, and both flows see the loss.
- **CUBIC recovers quickly.** It drops to 70% and climbs back to its old peak
in about 8 s. That's the flat part after each drop in the plot.
- **Reno recovers slowly.** At about 1 packet per 0.17 s round trip, Reno only
gains about 74 packets in each 12.5 s cycle. But it loses half its cwnd at
every loss. So Reno's peak gets smaller every cycle (325 → 248 → 195 → 165 →
147). It settles where the half it loses equals what it gains back: about 148
packets, which matches the measured 147.

In short, CUBIC's timer decides how often losses happen, and Reno can only grow
once per round trip in between. The longer the round trip, the fewer chances
Reno gets to grow, so its share drops. On the 5 ms path, Reno gets about 735
round trips in the same 12.5 s, which is more than enough to keep up.

**Why the error bars are large at 20 and 50 ms.** It depends on which flow
comes out of slow start ahead, not on random noise. We split each trial into
the start (0–15 s) and the end (40–60 s):

| delay | CUBIC share, 0–15 s (per trial) | CUBIC share, 40–60 s (per trial) |
|---|---|---|
| 5 ms | 0.50, 0.56, 0.53, 0.52, 0.50 | 0.56, 0.52, 0.51, 0.55, 0.56 |
| 20 ms | 0.35, 0.37, 0.38, 0.60, 0.59 | 0.63, 0.63, 0.63, 0.68, 0.75 |
| 50 ms | 0.64, 0.65, 0.26, 0.65, 0.27 | 0.85, 0.80, 0.78, 0.85, 0.81 |

In some trials Reno shoots ahead during slow start (in the 20 ms plot, Reno
jumps to about 440 packets). Reno then leads for the first 10–20 s, but CUBIC
always catches up and passes it. By the end of every 50 ms trial, CUBIC has
more than 78% of the link. So our 60 s averages actually *underestimate* how
much CUBIC wins on long paths; longer runs would show an even bigger gap. On
the 5 ms path, the flows settle within a few seconds, so the start and end look
the same.

**Other observations:**
- **The queue stays mostly full.** The average RTT is 7, 29 and 69 ms above
RTT_min, which is about 70% of the most the buffer can add. This matches E2:
loss-based algorithms keep the buffer filled. Both flows see the same RTT
because they wait in the same queue, so the RTT unfairness from E3 doesn't
affect this experiment.
- **The link is fully used.** Together the two flows get 47.8–48.1 Mbps, the
same as a single flow.
