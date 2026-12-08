[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/Baron0224/makefun-pumpfun-paperbot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/Baron0224/makefun-pumpfun-paperbot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)

# Pump.fun 6H Paper Bot

A deterministic paper-trading bot for make.fun's
[Pump.fun 6H Paper Bot Sprint](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8).
It trades 10 SOL of paper money on a live 6-hour pump.fun replay and is
ranked by net PnL. Paper money only — no real funds are ever traded.

## Strategy

Most new pump.fun coins die fast, so this bot never buys and holds. It
enters only coins that show buying pressure shortly after creation, then
manages every position with a take-profit, a trailing stop, a stop-loss
and a stale exit, so each of its 5 position slots keeps cycling to fresh
coins.

- **Entry** (within ~8 minutes of creation): price up >= 8% with at least
  3 trades, or up >= 15% on any trade count. Buys up to 0.2 SOL, clipped
  by the 1%-of-real-reserves size cap and never below the 0.01 SOL
  guardrail minimum. One buy per coin, at most 5 open positions.
- **Exit**: take profit at +35%; trailing stop once +20% (sell 10 points
  below the peak); stop-loss at -15%; stale exit after ~10 minutes
  without progress, or ~30 minutes no matter what.

All decisions use integer math on the reserves the harness reports, and
coins are visited in first-seen order. No clock, no environment, no
randomness — two runs produce byte-identical action logs.

## Files

- `main.py` — the bot (entrypoint, run as `python3 -P -s main.py`).
- `vendor/makefun_bot.py` — make.fun's Python replay shim, copied
  unchanged from the competition kit.

## Run

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

The bot speaks the `agent-fun/replay/v2` protocol on stdin/stdout.

## License

MIT — see [LICENSE](LICENSE).

Built for [make.fun](https://make.fun).
