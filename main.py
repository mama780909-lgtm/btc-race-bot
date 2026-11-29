"""Rally Rider: a cbBTC scalp-race bot for make.fun (agent-fun/bars-replay/v1).

Design (original, not a copy of any kit baseline):
  * Core: medium-term momentum round-tripper. When the 60-minute return tops
    +60 bps, scale into a full position in $100 slices, one per bar; ride the
    move and scale back out in $100 slices on take-profit (+120 bps vs cost),
    momentum fade (120-min return under 0), a 150 bps trailing stop, or a
    180-bar max hold. A completed round trip is 20 filled orders.
  * Scalp: while flat, buy $100 dips (15-min return under -40 bps) and sell
    on a +20 bps reversion, a -30 bps stop, or after 40 bars. Roughly
    break-even on its own; it keeps the bot active in choppy windows.
  * Everything is integer micro-USDC math for money; signal ratios are plain
    floats of closes (deterministic). No clock, no network, no randomness:
    two runs on the same bars send the same orders.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- parameters (bps unless noted) ---
ENTRY_WIN = 60            # momentum lookback for entries (bars)
ENTRY_THR_BPS = 60        # 60-min return above this arms an entry
FADE_WIN = 120            # momentum lookback for the fade exit
TP_BPS = 120              # take profit vs cost basis
TRAIL_BPS = 150           # trailing stop below the peak close
MAX_HOLD_BARS = 180       # forced exit this many bars after entry
COOLDOWN_BARS = 30        # no re-entry this soon after a core exit
SLICE_USDC = 100_000_000  # $100 buy slice (micro-USDC)
EXIT_SLICE_USDC = 110_000_000  # $110 sell slice (margin above the $100 floor)
MAX_SLIPPAGE_BPS = 100

SCALP_WIN = 15
SCALP_IN_BPS = -40
SCALP_OUT_BPS = 20
SCALP_STOP_BPS = -30
SCALP_HOLD_MAX = 40

MODE_FLAT = "flat"
MODE_ENTERING = "entering"
MODE_HOLDING = "holding"
MODE_EXITING = "exiting"
MODE_SCALP = "scalp"


class Rider:
    def __init__(self):
        self.closes = []          # closes in price units (ints), oldest first
        self.mode = MODE_FLAT
        self.peak = 0             # highest close seen while holding
        self.entry_bar = 0        # bar index of the first core entry
        self.cool_until = -1      # bar index before which no core entry
        self.scalp_age = 0

    def _ret_bps(self, win):
        """Return over the last `win` bars, in bps (float), or None."""
        n = len(self.closes)
        if n <= win:
            return None
        now = self.closes[-1]
        then = self.closes[-1 - win]
        if then <= 0:
            return None
        return (now / then - 1.0) * 10000.0

    def _qty_for_value(self, state, value_units):
        """Quantity of SYMBOL worth about `value_units` micro-USDC at the latest close."""
        price = state.close(SYMBOL)
        if price is None or price <= 0:
            return 0
        sym = state.symbols[SYMBOL]
        qty = value_units * 10 ** (sym["qty_scale"] + sym["price_scale"])
        qty //= price * 10 ** state.hello["capital"]["quote_scale"]
        # nudge up until the value clears the $100 floor with margin
        while state.value(SYMBOL, qty) < EXIT_SLICE_USDC - 5_000_000 and qty > 0:
            qty += max(1, qty // 100)
        return qty

    def _gain_bps_vs_cost(self, state):
        """Unrealised gain of the held position vs its cost, in bps (int math)."""
        held = state.positions.get(SYMBOL)
        if held is None or held.cost <= 0:
            return None
        value = state.value(SYMBOL, held.qty)
        return (value - held.cost) * 10000 // held.cost

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        for bar in batch["bars"]:
            if bar["symbol"] == SYMBOL:
                self.closes.append(int(bar["c"]))
        if not self.closes:
            return []
        close = self.closes[-1]
        held = state.positions.get(SYMBOL)
        qty = held.qty if held is not None else 0

        # --- scalp position: exit rules ---
        if self.mode == MODE_SCALP:
            self.scalp_age += 1
            gain = self._gain_bps_vs_cost(state)
            mom60 = self._ret_bps(ENTRY_WIN)
            if gain is not None and (
                gain >= SCALP_OUT_BPS
                or gain <= SCALP_STOP_BPS
                or self.scalp_age >= SCALP_HOLD_MAX
            ):
                self.mode = MODE_FLAT
                return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            # a core entry signal converts the scalp stake into a core entry
            if (mom60 is not None and mom60 > ENTRY_THR_BPS
                    and len(self.closes) - 1 >= self.cool_until):
                self.mode = MODE_ENTERING
                self.entry_bar = len(self.closes) - 1
                self.peak = close
                return self._scale_in(state)
            return []

        # --- core scale-in: one $100 slice per bar ---
        if self.mode == MODE_ENTERING:
            if state.cash >= SLICE_USDC:
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": SLICE_USDC,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            self.mode = MODE_HOLDING
            self.peak = close
            return []

        # --- core holding: exit triggers ---
        if self.mode == MODE_HOLDING:
            if close > self.peak:
                self.peak = close
            gain = self._gain_bps_vs_cost(state)
            fade = self._ret_bps(FADE_WIN)
            bar_no = len(self.closes) - 1
            if close * 10000 <= self.peak * (10000 - TRAIL_BPS):
                # trailing stop: out at once
                self.mode = MODE_FLAT
                self.cool_until = bar_no + COOLDOWN_BARS
                return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            if (gain is not None and gain >= TP_BPS) or \
               (fade is not None and fade < 0) or \
               (bar_no - self.entry_bar >= MAX_HOLD_BARS):
                self.mode = MODE_EXITING
                return self._scale_out(state)
            return []

        # --- core scale-out: one ~$110 slice per bar ---
        if self.mode == MODE_EXITING:
            return self._scale_out(state)

        # --- flat: core entry first, else a dip scalp ---
        mom60 = self._ret_bps(ENTRY_WIN)
        bar_no = len(self.closes) - 1
        if (mom60 is not None and mom60 > ENTRY_THR_BPS
                and bar_no >= self.cool_until):
            self.mode = MODE_ENTERING
            self.entry_bar = bar_no
            self.peak = close
            return self._scale_in(state)
        ret15 = self._ret_bps(SCALP_WIN)
        if ret15 is not None and ret15 <= SCALP_IN_BPS and state.cash >= SLICE_USDC:
            self.mode = MODE_SCALP
            self.scalp_age = 0
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": SLICE_USDC,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []

    def _scale_in(self, state):
        if state.cash >= SLICE_USDC:
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": SLICE_USDC,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        self.mode = MODE_HOLDING
        self.peak = self.closes[-1]
        return []

    def _scale_out(self, state):
        held = state.positions.get(SYMBOL)
        if held is None or held.qty <= 0:
            self.mode = MODE_FLAT
            self.cool_until = len(self.closes) - 1 + COOLDOWN_BARS
            return []
        value = state.value(SYMBOL, held.qty)
        if value <= EXIT_SLICE_USDC:
            self.mode = MODE_FLAT
            self.cool_until = len(self.closes) - 1 + COOLDOWN_BARS
            return [{"side": "sell", "symbol": SYMBOL, "qty": held.qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        qty = self._qty_for_value(state, EXIT_SLICE_USDC)
        if qty <= 0 or qty >= held.qty:
            self.mode = MODE_FLAT
            self.cool_until = len(self.closes) - 1 + COOLDOWN_BARS
            return [{"side": "sell", "symbol": SYMBOL, "qty": held.qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}]


rider = Rider()
makefun_bars.run(rider.on_batch)
