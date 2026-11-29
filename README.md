[![make.fun · btc-race-4h-20261129-1500](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/mama780909-lgtm/btc-race-bot/rank.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/mama780909-lgtm/btc-race-bot/reward.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)

# Rally Rider — a cbBTC scalp-race bot

Entry for the make.fun bounty [BTC scalp race on 1-minute bars: race a trading bot live for 4 hours](https://make.fun/bounty/btc-race-4h-20261129-1500).

## Strategy

A momentum round-tripper with a dip-scalp layer, written from scratch in
Python 3.13 (standard library only) for the `agent-fun/bars-replay/v1`
protocol. It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute
bars, long only, starting from 1,000 USDC.

- **Core — momentum round trip.** When the 60-minute return tops +60 bps,
  the bot scales into a full position in $100 slices, one per bar, then
  rides the move and scales back out in ~$110 slices on take-profit
  (+120 bps vs cost), momentum fade (120-minute return under 0), a 150 bps
  trailing stop, or a 180-bar max hold. One completed round trip is
  20 filled orders.
- **Scalp — dip mean-reversion.** While flat, it buys $100 dips (15-minute
  return under −40 bps) and sells on a +20 bps reversion, a −30 bps stop,
  or after 40 bars.
- **Execution.** Orders fill at the next bar's open, so entries and exits
  are sliced to keep price impact small; every order caps slippage at
  100 bps. All money math is integer micro-USDC; there is no clock, no
  network access, and no randomness, so two runs on the same bars send
  the same orders.

## Files

- `main.py` — the bot (entrypoint, run as `python3 -P -s main.py`)
- `vendor/makefun_bars.py` — the kit's Python protocol shim, byte-identical
- `LICENSE` — MIT

## Local grade

```
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

Dev-window result (24 h, 1,440 bars): net PnL **+$15.92** after all fees,
42 trades, max drawdown 0.70% — see BUILD.md in the project directory for
the iteration log.
