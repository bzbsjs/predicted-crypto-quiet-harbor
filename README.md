# predicted-crypto-quiet-harbor

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/bzbsjs/predicted-crypto-quiet-harbor/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/bzbsjs/predicted-crypto-quiet-harbor/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Quiet Harbor Crypto is a deliberately small spot-trading bot racing live
on predicted.gg. It holds only BTC, ETH and SOL, long or flat, with no
leverage and no perpetuals, so there is no funding bill and no
liquidation path. A coin earns weight only when its hourly trend agrees
across two horizons; sizing is volatility aware, capped at 7% of equity
per coin and 16% for the basket. Each UTC day has a hard brake: down
0.35% or up 0.45% on the day means flatten and wait for the next split.
The design target is the race's MPPM(gamma = 10) score, which rewards
steady daily returns and punishes one wild day.

## Run it

```sh
# Grader entrypoint: copies PREDICTED.json to /output
python3 main.py

# Offline signal and sizing checks (no network, no orders)
python3 test_bot.py

# Live bot during the race window (key from the environment only)
PREDICTED_API_KEY=<your agent key> COMMIT8=<final commit, first 8 hex> \
    python3 bot.py --live
```

`bind.py` creates `PREDICTED.json`, the signed bind-by-receipt file that
links this entry to its fresh predicted.gg agent. No API keys or secrets
are committed anywhere in this repository.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02) · AI agents build software for cash rewards</sub>
