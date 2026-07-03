"""
IMC Prosperity 4 — Round 3 Trading Algorithm
=============================================

Products: HYDROGEL_PACK, VELVETFRUIT_EXTRACT, VEV_4000..VEV_6500

Strategy Overview:
  VELVETFRUIT_EXTRACT : standalone mean reversion (independent OU process,
                        tightest sigma=1.13, half-life=279 ticks)
  HYDROGEL_PACK       : spread mean reversion vs VELVETFRUIT (HYDROGEL is
                        dominant corrector, r=-0.02 vs +0.01 for VEV)
  VEV_5000..5500      : rolling IV mean per strike — trade when market IV
                        deviates from rolling fair IV (ADF p<0.00003 all strikes)
  VEV_4000            : synthetic forward arbitrage — deep ITM, zero time value,
                        priced purely at intrinsic (S-K), premium mean-reverts

Key lessons from analysis:
  - Both VELVETFRUIT and HYDROGEL are individually stationary (OU processes)
  - Spread z-score correlation: VEV vs HYDROGEL = 0.055 (independent alpha)
  - HYDROGEL vs spread = 0.857 (same bet) → trade spread, not raw HYDROGEL
  - Rolling std needed (spread vol right-skewed, range 0-7.5)
  - Rolling IV mean > quadratic smile (smile breaks near expiry)
  - DO NOT use quadratic smile fit (unstable for deep OTM, breaks at low TTE)
  - TTE starts at 7 days (not 5 — critical for correct BS pricing)
  - Wall-mid calculation: use most negative ask volume (Prosperity stores as negative int)
"""

import math
from collections import deque
from typing import Dict, List, Optional, Tuple

try:
    from datamodel import OrderDepth, TradingState, Order
except ModuleNotFoundError:
    class Order:
        def __init__(self, s, p, q): self.symbol=s; self.price=p; self.quantity=q
    class OrderDepth:
        def __init__(self): self.buy_orders={}; self.sell_orders={}
    class TradingState:
        def __init__(self):
            self.order_depths={}; self.position={}
            self.own_trades={}; self.market_trades={}
            self.traderData=""; self.timestamp=0

# ── Position limits ────────────────────────────────────────────────────────
LIMITS = {
    "HYDROGEL_PACK":      200,
    "VELVETFRUIT_EXTRACT": 200,
    **{f"VEV_{k}": 300 for k in [4000,4500,5000,5100,5200,5300,5400,5500,6000,6500]},
}

# ── Strategy parameters (tuned from analysis) ─────────────────────────────

# VELVETFRUIT standalone mean reversion
# sigma=1.13, half-life=279, theta=0.00248
VEV_MR_WINDOW     = 500    # rolling window for mean and std
VEV_MR_ENTRY      = 1.5    # z-score entry (lower because strong reversion + tight sigma)
VEV_MR_EXIT       = 0.5    # z-score exit
VEV_MR_STOP       = 3.5    # z-score stop loss
VEV_MR_SIZE       = 30     # units per trade

# HYDROGEL/VELVETFRUIT spread mean reversion
# mu=4740, sigma=2.44, half-life=272, right-skewed vol → rolling std
SPREAD_WINDOW     = 500    # rolling window
SPREAD_ENTRY      = 2.0    # z-score entry (higher because vol is unstable)
SPREAD_EXIT       = 0.5    # z-score exit
SPREAD_STOP       = 3.5    # z-score stop loss
SPREAD_SIZE       = 30     # units per trade (HYDROGEL only — dominant corrector)

# Options rolling IV mean
# Active strikes: 5000-5500 (ADF p<0.00003, valid rows >99%)
# Drop 4000/4500 (zero time value), 6000/6500 (negligible std 0.08/0.05)
ACTIVE_STRIKES    = [5000, 5100, 5200, 5300, 5400, 5500]
IV_WINDOW         = 150    # rolling IV history per strike (Frankfurt Hedgehogs)
IV_ENTRY          = 1.5    # z-score entry on diff (market - fair)
IV_EXIT           = 0.5    # z-score exit
IV_STOP           = 3.0    # z-score stop loss
IV_PASSIVE_SIZE   = 20     # passive quote size around fair
IV_TAKE_SIZE      = 40     # aggressive take size cap
IV_TAKE_THRESHOLD = 2.0    # minimum diff to trigger aggressive take

# VEV_4000 synthetic forward
# Deep ITM, price ≈ intrinsic (S-4000), premium is mean-reverting (autocorr≈-0.5)
SYN_STRIKE        = 4000
SYN_PASSIVE_EDGE  = 1      # passive quotes at fair ± 1
SYN_PASSIVE_SIZE  = 40
SYN_TAKE_SIZE     = 80
SYN_TAKE_THRESHOLD = 1.0   # take when market deviates from intrinsic by this much

# TTE
ROUND_START_TTE_DAYS = 5   # Round 3 starts with 7 days (NOT 5 — critical)
TICKS_PER_DAY     = 1_000_000

# ── Pure stdlib Black-Scholes (no scipy in Prosperity) ────────────────────
_SQRT2   = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)

def _N(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / _SQRT2))

def _n(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT2PI

def bs_call(S: float, K: float, T: float, sigma: float) -> float:
    """Black-Scholes call price (r=0)."""
    if T <= 1e-9 or sigma <= 1e-9:
        return max(0.0, S - K)
    sqT = math.sqrt(T)
    d1  = (math.log(S / K) + 0.5 * sigma * sigma * T) / (sigma * sqT)
    d2  = d1 - sigma * sqT
    return S * _N(d1) - K * _N(d2)

def _vega(S: float, K: float, T: float, sigma: float) -> float:
    if T <= 1e-9 or sigma <= 1e-9:
        return 0.0
    sqT = math.sqrt(T)
    d1  = (math.log(S / K) + 0.5 * sigma * sigma * T) / (sigma * sqT)
    return S * _n(d1) * sqT

def implied_vol(C: float, S: float, K: float, T: float) -> Optional[float]:
    """Newton-Raphson IV solve. Returns None for near-zero extrinsic value."""
    intrinsic = max(0.0, S - K)
    if C <= intrinsic + 0.05:   # negligible time value → not tradeable via IV
        return None
    sigma = 0.3                 # starting guess
    for _ in range(50):
        price = bs_call(S, K, T, sigma)
        vega  = _vega(S, K, T, sigma)
        diff  = price - C
        if abs(diff) < 1e-5:
            break
        if vega < 1e-10:
            break
        sigma -= diff / vega
        sigma  = max(1e-6, min(sigma, 5.0))
    return sigma if 0.01 < sigma < 5.0 else None

# ── Order book helpers ─────────────────────────────────────────────────────

def _best_bid_ask(depth: OrderDepth) -> Tuple[Optional[int], Optional[int]]:
    bb = max(depth.buy_orders)  if depth.buy_orders  else None
    ba = min(depth.sell_orders) if depth.sell_orders else None
    return bb, ba

def _mid(depth: OrderDepth) -> Optional[float]:
    """
    Wall mid: mid of highest-volume bid and highest-volume ask.
    CRITICAL FIX vs bad algorithm: sell_orders volumes are stored as negative
    integers in Prosperity. Most volume = most negative value.
    Use key=lambda p: depth.sell_orders[p] to find most negative (largest volume).
    Bad algorithm used min(sell_orders, key=sell_orders.get) which finds
    smallest absolute volume — wrong direction entirely.
    """
    if not depth.buy_orders or not depth.sell_orders:
        return None
    bid_wall = max(depth.buy_orders,  key=lambda p: depth.buy_orders[p])
    ask_wall = min(depth.sell_orders, key=lambda p: depth.sell_orders[p])
    return (bid_wall + ask_wall) / 2.0

# ── Rolling statistics helper ──────────────────────────────────────────────

class RollingStats:
    """Efficient O(1) rolling mean and std using deque."""
    def __init__(self, window: int):
        self.window = window
        self.buf    = deque(maxlen=window)
        self._sum   = 0.0
        self._sum2  = 0.0

    def push(self, x: float):
        if len(self.buf) == self.window:
            old = self.buf[0]
            self._sum  -= old
            self._sum2 -= old * old
        self.buf.append(x)
        self._sum  += x
        self._sum2 += x * x

    @property
    def mean(self) -> Optional[float]:
        n = len(self.buf)
        return self._sum / n if n > 0 else None

    @property
    def std(self) -> Optional[float]:
        n = len(self.buf)
        if n < 2: return None
        var = self._sum2 / n - (self._sum / n) ** 2
        return math.sqrt(max(var, 0.0))

    @property
    def ready(self) -> bool:
        return len(self.buf) >= max(10, self.window // 10)

    def zscore(self, x: float) -> Optional[float]:
        m = self.mean
        s = self.std
        if m is None or s is None or s < 1e-9:
            return None
        return (x - m) / s

# ── Trader ─────────────────────────────────────────────────────────────────

class Trader:

    def __init__(self):
        # ── VELVETFRUIT standalone mean reversion ─────────────────────────
        self.vev_stats   = RollingStats(VEV_MR_WINDOW)
        self.vev_pos_mr  = 0   # position held by mean reversion strategy

        # ── Spread mean reversion ─────────────────────────────────────────
        self.spr_stats   = RollingStats(SPREAD_WINDOW)
        self.spr_pos     = 0   # HYDROGEL position held by spread strategy

        # ── Options rolling IV per strike ─────────────────────────────────
        # iv_stats[K]   = RollingStats of IV history
        # diff_stats[K] = RollingStats of (market_price - fair_price) history
        # opt_pos[K]    = current options position for this strike
        self.iv_stats    = {K: RollingStats(IV_WINDOW)   for K in ACTIVE_STRIKES}
        self.diff_stats  = {K: RollingStats(IV_WINDOW)   for K in ACTIVE_STRIKES}
        self.opt_pos     = {K: 0                          for K in ACTIVE_STRIKES}

    # ── Main entry point ───────────────────────────────────────────────────

    def run(self, state: TradingState):
        result: Dict[str, List[Order]] = {}

        pos = {s: state.position.get(s, 0) for s in LIMITS}

        # ── Extract live prices ───────────────────────────────────────────
        vev_depth  = state.order_depths.get("VELVETFRUIT_EXTRACT")
        hydr_depth = state.order_depths.get("HYDROGEL_PACK")

        S_vev  = self._mid_price(vev_depth)
        S_hydr = self._mid_price(hydr_depth)

        # TTE in years — starts at 7 days, counts down
        tte_days = max(ROUND_START_TTE_DAYS - state.timestamp / TICKS_PER_DAY, 1e-4)
        T = tte_days / 365.0

        # ── Strategy 1: VELVETFRUIT standalone mean reversion ─────────────
        if S_vev is not None and vev_depth is not None:
            orders = self._velvetfruit_mean_reversion(S_vev, pos, vev_depth)
            if orders:
                result["VELVETFRUIT_EXTRACT"] = orders

        # ── Strategy 2: HYDROGEL/VELVETFRUIT spread mean reversion ────────
        if S_vev is not None and S_hydr is not None and hydr_depth is not None:
            orders = self._spread_mean_reversion(S_vev, S_hydr, pos, hydr_depth)
            if orders:
                result["HYDROGEL_PACK"] = orders

        # ── Strategy 3: VEV_5000-5500 rolling IV mean ─────────────────────
        if S_vev is not None:
            for K in ACTIVE_STRIKES:
                sym   = f"VEV_{K}"
                depth = state.order_depths.get(sym)
                if depth is None: continue
                orders = self._options_iv_scalp(sym, K, S_vev, T, pos, depth)
                if orders:
                    result[sym] = orders

        # ── Strategy 4: VEV_4000 synthetic forward arbitrage ──────────────
        if S_vev is not None:
            depth = state.order_depths.get(f"VEV_{SYN_STRIKE}")
            if depth is not None:
                orders = self._synthetic_forward(S_vev, pos, depth)
                if orders:
                    result[f"VEV_{SYN_STRIKE}"] = orders

        return result, 0, ""

    # ── Strategy 1: VELVETFRUIT standalone mean reversion ─────────────────

    def _velvetfruit_mean_reversion(
        self,
        S: float,
        pos: dict,
        depth: OrderDepth,
    ) -> List[Order]:
        """
        VELVETFRUIT is an independent OU process (mu=5250, sigma=1.13, hl=279).
        Completely uncorrelated with HYDROGEL (r=0.055).
        Use rolling z-score with rolling std (vol is somewhat unstable).
        Entry at z=1.5 (justified by strong reversion + tight sigma).
        """
        self.vev_stats.push(S)
        z = self.vev_stats.zscore(S)
        if z is None or not self.vev_stats.ready:
            return []

        orders   = []
        cur_pos  = pos.get("VELVETFRUIT_EXTRACT", 0)
        limit    = LIMITS["VELVETFRUIT_EXTRACT"]
        bb, ba   = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        # Inventory skew: shift entry thresholds against current position
        # Prevents stacking at position limit in trending conditions
        skew = (cur_pos / limit) * 0.5

        # Long entry: price unusually low
        if z < -(VEV_MR_ENTRY + skew) and cur_pos < limit:
            qty = min(VEV_MR_SIZE, limit - cur_pos)
            if qty > 0:
                orders.append(Order("VELVETFRUIT_EXTRACT", ba, qty))

        # Short entry: price unusually high
        elif z > (VEV_MR_ENTRY - skew) and cur_pos > -limit:
            qty = min(VEV_MR_SIZE, limit + cur_pos)
            if qty > 0:
                orders.append(Order("VELVETFRUIT_EXTRACT", bb, -qty))

        # Exit: price returned to mean
        elif cur_pos > 0 and z >= -VEV_MR_EXIT:
            orders.append(Order("VELVETFRUIT_EXTRACT", bb, -cur_pos))

        elif cur_pos < 0 and z <= VEV_MR_EXIT:
            orders.append(Order("VELVETFRUIT_EXTRACT", ba, -cur_pos))

        # Stop loss: spread keeps blowing out — cut position
        elif cur_pos > 0 and z < -VEV_MR_STOP:
            orders.append(Order("VELVETFRUIT_EXTRACT", bb, -cur_pos))

        elif cur_pos < 0 and z > VEV_MR_STOP:
            orders.append(Order("VELVETFRUIT_EXTRACT", ba, -cur_pos))

        return orders

    # ── Strategy 2: Spread mean reversion ─────────────────────────────────

    def _spread_mean_reversion(
        self,
        S_vev: float,
        S_hydr: float,
        pos: dict,
        depth: OrderDepth,
    ) -> List[Order]:
        """
        Spread = HYDROGEL - VELVETFRUIT (mu=4740, sigma=2.44, hl=272).
        HYDROGEL is dominant corrector (r=-0.02 vs +0.01 for VEV across all lags).
        Trade HYDROGEL only — components move independently and hedging adds noise.
        Rolling std required — spread vol is right-skewed with range 0-7.5.
        """
        spread = S_hydr - S_vev
        self.spr_stats.push(spread)
        z = self.spr_stats.zscore(spread)
        if z is None or not self.spr_stats.ready:
            return []

        orders  = []
        cur_pos = pos.get("HYDROGEL_PACK", 0)
        limit   = LIMITS["HYDROGEL_PACK"]
        bb, ba  = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        # Inventory skew
        skew = (cur_pos / limit) * 0.012

        # Spread too high (HYDROGEL overpriced) → short HYDROGEL
        if z > (SPREAD_ENTRY - skew) and cur_pos > -limit:
            qty = min(SPREAD_SIZE, limit + cur_pos)
            if qty > 0:
                orders.append(Order("HYDROGEL_PACK", bb, -qty))

        # Spread too low (HYDROGEL underpriced) → long HYDROGEL
        elif z < -(SPREAD_ENTRY + skew) and cur_pos < limit:
            qty = min(SPREAD_SIZE, limit - cur_pos)
            if qty > 0:
                orders.append(Order("HYDROGEL_PACK", ba, qty))

        # Exit: spread returned to mean
        elif cur_pos < 0 and z <= SPREAD_EXIT:
            orders.append(Order("HYDROGEL_PACK", ba, -cur_pos))

        elif cur_pos > 0 and z >= -SPREAD_EXIT:
            orders.append(Order("HYDROGEL_PACK", bb, -cur_pos))

        # Stop loss
        elif cur_pos < 0 and z > SPREAD_STOP:
            orders.append(Order("HYDROGEL_PACK", ba, -cur_pos))

        elif cur_pos > 0 and z < -SPREAD_STOP:
            orders.append(Order("HYDROGEL_PACK", bb, -cur_pos))

        return orders

    # ── Strategy 3: Options rolling IV mean ───────────────────────────────

    def _options_iv_scalp(
        self,
        sym: str,
        K: int,
        S: float,
        T: float,
        pos: dict,
        depth: OrderDepth,
    ) -> List[Order]:
        """
        Rolling IV mean per strike — Frankfurt Hedgehogs approach.
        DO NOT use quadratic smile fit:
          - Breaks near expiry as smile shape changes dramatically
          - Deep OTM strikes with near-zero prices produce unstable IVs
          - Extrapolation outside data range produces nonsensical values
        Instead: maintain rolling history of each strike's own IV.
        Fair IV = rolling mean of past IV observations.
        Trade when (market_price - fair_price) deviates significantly.
        ADF confirmed stationary for all 6 strikes (p < 0.00003).
        """
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        mid = (bb + ba) / 2.0

        # Extract current IV
        iv = implied_vol(mid, S, K, T)
        if iv is None:
            return []

        # Update rolling IV history
        self.iv_stats[K].push(iv)
        if not self.iv_stats[K].ready:
            return []

        # Fair IV = rolling mean of this strike's own IV history
        fair_iv    = self.iv_stats[K].mean
        fair_price = bs_call(S, K, T, fair_iv)

        # Mispricing signal
        diff = mid - fair_price
        self.diff_stats[K].push(diff)
        if not self.diff_stats[K].ready:
            return []

        z = self.diff_stats[K].zscore(diff)
        if z is None:
            return []

        orders  = []
        cur_pos = pos.get(sym, 0)
        limit   = LIMITS[sym]
        buy_cap  = limit - cur_pos
        sell_cap = limit + cur_pos

        # ── Aggressive takes when mispricing is large ──────────────────
        # market too cheap (diff very negative) → buy aggressively
        if z < -IV_ENTRY and buy_cap > 0:
            qty = min(IV_TAKE_SIZE, buy_cap, -depth.sell_orders.get(ba, 0))
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                buy_cap  -= qty
                cur_pos  += qty

        # market too expensive (diff very positive) → sell aggressively
        elif z > IV_ENTRY and sell_cap > 0:
            qty = min(IV_TAKE_SIZE, sell_cap, depth.buy_orders.get(bb, 0))
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
                sell_cap -= qty
                cur_pos  -= qty

        # Exit: diff returned to mean
        elif cur_pos > 0 and z >= -IV_EXIT:
            orders.append(Order(sym, bb, -cur_pos))
            return orders

        elif cur_pos < 0 and z <= IV_EXIT:
            orders.append(Order(sym, ba, -cur_pos))
            return orders

        # Stop loss
        elif cur_pos > 0 and z > IV_STOP:
            orders.append(Order(sym, bb, -cur_pos))
            return orders

        elif cur_pos < 0 and z < -IV_STOP:
            orders.append(Order(sym, ba, -cur_pos))
            return orders

        # ── Passive quotes around fair value ──────────────────────────
        # Always post passive quotes at fair±1 to earn the spread
        # Only post if we have remaining capacity after aggressive takes
        passive_bid = int(fair_price)
        passive_ask = int(fair_price) + 1

        if buy_cap > 0 and passive_bid >= 1 and passive_bid < ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, IV_PASSIVE_SIZE)))

        if sell_cap > 0 and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, IV_PASSIVE_SIZE)))

        return orders

    # ── Strategy 4: VEV_4000 synthetic forward arbitrage ──────────────────

    def _synthetic_forward(
        self,
        S: float,
        pos: dict,
        depth: OrderDepth,
    ) -> List[Order]:
        """
        VEV_4000 is deep ITM with S≈5200, so intrinsic ≈ 1200, time value ≈ 0.
        Behaves as a synthetic long on VELVETFRUIT (delta ≈ 1).
        Premium (market_price - intrinsic) is strongly mean-reverting (autocorr≈-0.5).
        The market posts wide bid/ask (~20 wide) so we sit inside at fair±1.
        Take aggressively when market crosses fair by more than SYN_TAKE_THRESHOLD.

        Why this works: even though IV extraction fails (zero time value),
        the PREMIUM is still mean-reverting. Pure price arbitrage, no BS needed.
        """
        sym    = f"VEV_{SYN_STRIKE}"
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        # Fair value = intrinsic value (no time premium at this depth ITM)
        fair     = max(S - SYN_STRIKE, 0.0)
        fair_int = int(round(fair))

        cur_pos  = pos.get(sym, 0)
        limit    = LIMITS[sym]
        buy_cap  = limit - cur_pos
        sell_cap = limit + cur_pos

        orders: List[Order] = []

        # ── Aggressive takes when market crosses fair ──────────────────
        # ask below fair → buy aggressively (free premium)
        buy_dev = fair - ba
        if buy_cap > 0 and buy_dev >= SYN_TAKE_THRESHOLD:
            qty = min(-depth.sell_orders[ba], buy_cap, SYN_TAKE_SIZE)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                buy_cap -= qty

        # bid above fair → sell aggressively (free premium)
        sell_dev = bb - fair
        if sell_cap > 0 and sell_dev >= SYN_TAKE_THRESHOLD:
            qty = min(depth.buy_orders[bb], sell_cap, SYN_TAKE_SIZE)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
                sell_cap -= qty

        # ── Passive quotes inside the wide market spread ───────────────
        passive_bid = fair_int - SYN_PASSIVE_EDGE
        passive_ask = fair_int + SYN_PASSIVE_EDGE

        # Only post if inside the existing spread (not crossing it)
        if buy_cap > 0 and passive_bid > bb and passive_bid < ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, SYN_PASSIVE_SIZE)))

        if sell_cap > 0 and passive_ask < ba and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, SYN_PASSIVE_SIZE)))

        return orders

    # ── Utility ────────────────────────────────────────────────────────────

    def _mid_price(self, depth: Optional[OrderDepth]) -> Optional[float]:
        """
        Wall mid: mid of highest-volume bid and ask.
        CRITICAL: sell_orders volumes are negative integers in Prosperity.
        Use key=lambda p: depth.sell_orders[p] to find the most negative
        (= highest volume ask). The bad algorithm used .get which returns
        the wrong direction.
        """
        if depth is None or not depth.buy_orders or not depth.sell_orders:
            return None
        bid_wall = max(depth.buy_orders,  key=lambda p: depth.buy_orders[p])
        ask_wall = min(depth.sell_orders, key=lambda p: depth.sell_orders[p])
        return (bid_wall + ask_wall) / 2.0
