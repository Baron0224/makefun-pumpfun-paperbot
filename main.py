"""Pump.fun 6H paper bot: early-momentum entries with managed exits.

Strategy
--------
The replay hands us a stream of pump.fun bonding-curve events for 6 hours.
Most new coins die fast, so this bot never buys and holds: it enters only
coins that show buying pressure shortly after creation, then manages every
position with a take-profit, a trailing stop, a stop-loss and a stale exit,
so slots keep cycling to fresh coins.

* Entry: within ~8 minutes of a coin's CreateEvent, if its curve price has
  risen >= 8% with at least 3 trades, or >= 15% on any trade count, buy up
  to 0.2 SOL (clipped by the 1%-of-real-reserves size cap, never below the
  0.01 SOL guardrail minimum). One buy per mint, at most 5 open positions.
* Exit, checked every batch against the entry cost basis:
  - take profit at +35%,
  - trailing stop once +20%: sell when the price gives back 10 points
    from its peak,
  - stop-loss at -15%,
  - stale exit: no progress after ~10 minutes, or any position older
    than ~30 minutes, sells so the slot can rotate to a fresh coin.

Determinism: no clock, no environment, no randomness. All decisions use
integer math on the reserves the harness reports, and coins are visited in
first-seen order, so two runs produce byte-identical action logs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- Tunables (all in lamports / basis points / slots) ---------------------
STAKE_LAMPORTS = SOL // 5            # 0.20 SOL target per entry
MIN_BUY_LAMPORTS = SOL // 100        # 0.01 SOL: guardrail minimum round trip
BUY_WINDOW_SLOTS = 1200              # ~8 min after creation (~0.4 s / slot)
BUY_MIN_TRADES = 3
BUY_RISE_BPS = 800                   # +8% with enough trades
BUY_STRONG_RISE_BPS = 1500           # +15% regardless of trade count
TAKE_PROFIT_BPS = 13500              # +35%
TRAIL_ARM_BPS = 12000                # arm the trailing stop at +20%
TRAIL_GIVEBACK_BPS = 1000            # sell 10 points below the peak
STOP_LOSS_BPS = 8500                 # -15%
STALE_SLOTS = 1500                   # ~10 min without progress -> exit
HARD_STALE_SLOTS = 4500              # ~30 min -> exit no matter what
BUY_SLIPPAGE_BPS = 3000
SELL_SLIPPAGE_BPS = 5000

# --- Per-run books (insertion-ordered dicts: deterministic iteration) -----
# mint -> [created_slot, create_vq, create_vt, trades, decided]
coins = {}
# mint -> [buy_slot, peak_ratio_bps]
entries = {}


def _price_bps(num_vq, num_vt, den_vq, den_vt):
    """(num_vq / num_vt) / (den_vq / den_vt) in basis points, integer math.

    Any non-positive reserve input is degenerate data, not a price: return
    0 so callers take their existing skip path instead of letting a zero
    or negative quote reserve produce a negative ratio that flows into
    entry/exit decisions.
    """
    if num_vq <= 0 or num_vt <= 0 or den_vq <= 0 or den_vt <= 0:
        return 0
    return (num_vq * den_vt * 10000) // (num_vt * den_vq)


def _pending_sell_mints(state):
    mints = set()
    for pending in state.pending.values():
        if pending.order["side"] == "sell":
            mints.add(pending.order["mint"])
    return mints


def _exit_orders(state):
    """Sell orders for held positions that hit an exit rule this batch."""
    orders = []
    selling = _pending_sell_mints(state)
    for mint, holding in list(state.positions.items()):
        if mint in selling:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if curve.virtual_token_reserves <= 0 or holding.cost_lamports <= 0:
            continue
        book = entries.get(mint)
        if book is None:
            # Position we did not open (e.g. filled after a restart of
            # bookkeeping): track it from now on at its cost basis.
            book = [state.slot, 10000]
            entries[mint] = book
        ratio_bps = _price_bps(
            curve.virtual_quote_reserves,
            curve.virtual_token_reserves,
            holding.cost_lamports,
            holding.token_amount,
        )
        if ratio_bps <= 0:
            continue
        if ratio_bps > book[1]:
            book[1] = ratio_bps
        age = state.slot - book[0]
        take_profit = ratio_bps >= TAKE_PROFIT_BPS
        trailing = book[1] >= TRAIL_ARM_BPS and ratio_bps <= book[1] - TRAIL_GIVEBACK_BPS
        stopped = ratio_bps <= STOP_LOSS_BPS
        # Stale: under +10% after ~10 min the coin is going nowhere; free
        # the slot for a fresh entry rather than waiting out the full half
        # hour the hard cap allows.
        stale = (age >= STALE_SLOTS and ratio_bps < 11000) or age >= HARD_STALE_SLOTS
        if take_profit or trailing or stopped or stale:
            orders.append(
                {
                    "side": "sell",
                    "mint": mint,
                    "token_amount": holding.token_amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                }
            )
    return orders


def _entry_orders(state, batch):
    """Buy orders for fresh coins showing early momentum this batch."""
    caps = state.hello["caps"]
    tx_fee = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots_open = caps["max_open_positions"] - state.committed_position_count()
    orders = []
    for event in batch["events"]:
        mint = event["mint"]
        kind = event["event"]
        if kind == "CreateEvent":
            curve = state.curves.get(mint)
            if curve is not None and curve.virtual_token_reserves > 0:
                coins[mint] = [
                    event["slot"],
                    curve.virtual_quote_reserves,
                    curve.virtual_token_reserves,
                    0,
                    False,
                ]
            continue
        book = coins.get(mint)
        if book is None or book[4]:
            continue
        if kind == "TradeEvent":
            book[3] += 1
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            book[4] = True
            continue
        if state.slot - book[0] > BUY_WINDOW_SLOTS:
            book[4] = True
            continue
        if curve.virtual_token_reserves <= 0 or book[1] <= 0 or book[2] <= 0:
            continue
        rise_bps = _price_bps(
            curve.virtual_quote_reserves,
            curve.virtual_token_reserves,
            book[1],
            book[2],
        )
        if rise_bps <= 0:
            continue
        rise_bps -= 10000
        momentum = rise_bps >= BUY_RISE_BPS and book[3] >= BUY_MIN_TRADES
        breakout = rise_bps >= BUY_STRONG_RISE_BPS and book[3] >= 1
        if not (momentum or breakout):
            continue
        book[4] = True
        if slots_open <= 0 or len(orders) >= caps["max_orders_per_batch"]:
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(cap, STAKE_LAMPORTS)
        if amount < MIN_BUY_LAMPORTS or free < amount + tx_fee:
            continue
        orders.append(
            {
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            }
        )
        entries[mint] = [state.slot, 10000]
        free -= amount + tx_fee
        slots_open -= 1
    return orders


def on_batch(state, batch):
    # Drop exit books for positions that are gone and have no buy pending.
    pending_buys = {
        p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"
    }
    for mint in list(entries):
        if mint not in state.positions and mint not in pending_buys:
            del entries[mint]
    orders = _exit_orders(state)
    orders.extend(_entry_orders(state, batch))
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
