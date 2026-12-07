| Design | Target (ns) | Baseline WNS | Baseline TNS | Final WNS | Final TNS | Area Δ | Rounds (acc/rej) | Result | Accepted changes vs. baseline |
|---|---|---|---|---|---|---|---|---|---|
| alu32 | 5.05 | -0.653 | -8.610 | -0.511 | -6.294 | +1.7% | 8 (5/3) | not_fixed | max_fanout=16, setup_slack_margin=0.92, place_repair_timing=True |
| crc32 | 2.76 | -0.469 | -12.603 | -0.410 | -10.933 | +2.1% | 8 (3/5) | not_fixed | max_fanout=8 |
| fifo | 2.66 | -0.526 | -107.734 | -0.394 | -62.830 | -2.3% | 8 (2/6) | not_fixed | max_fanout=16, setup_slack_margin=0.26 |
| fir8 | 7.04 | -0.975 | -14.144 | -0.850 | -13.700 | +2.0% | 8 (2/6) | not_fixed | max_fanout=16, setup_slack_margin=0.49 |
| gcd32 | 2.03 | -0.153 | -6.857 | -0.153 | -6.857 | +0.0% | 7 (0/7) | not_fixed | - |
| mac16 | 4.78 | -0.638 | -14.337 | -0.583 | -13.102 | +2.1% | 8 (3/5) | not_fixed | clock_period_scale=0.8, setup_slack_margin=0.32 |
| mult16 | 4.71 | -0.567 | -8.429 | -0.520 | -8.133 | +1.7% | 8 (3/5) | not_fixed | max_fanout=12, setup_slack_margin=0.28 |
| picorv32 | 2.69 | -0.216 | -2.628 | -0.052 | -0.194 | +3.1% | 8 (4/4) | not_fixed | max_fanout=12, setup_slack_margin=0.11, place_repair_timing=True |
| sorter8 | 7.57 | -0.920 | -47.367 | -0.539 | -29.626 | +2.9% | 8 (2/6) | not_fixed | clock_period_scale=0.9, core_utilization=40, place_density=0.55 |
| uart | 1.48 | -0.197 | -8.727 | -0.143 | -5.758 | -2.0% | 8 (3/5) | not_fixed | clock_period_scale=0.9, setup_slack_margin=0.2 |

**Fixed: 0 of 10** designs that failed timing with baseline settings (10 designs run).
