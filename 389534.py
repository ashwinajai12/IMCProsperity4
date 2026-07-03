"""
Round 3 Algorithm — VARIANT B (EWMA + autocorr gate)
Options priced by per-strike EWMA of recent mids. Trading only enabled on
strikes whose recent 1-tick returns show negative lag-1 autocorrelation
(the FH mean-reversion test). No smile assumptions anywhere.

State persisted via traderData as JSON (rolling mid history per symbol).
"""

import json
import math
from typing import Dict, List, Optional, Tuple

try:
    from datamodel import OrderDepth, TradingState, Order
except ModuleNotFoundError:
    class Order:
        def __init__(self, symbol, price, quantity):
            self.symbol = symbol; self.price = price; self.quantity = quantity
    class OrderDepth:
        def __init__(self): self.buy_orders = {}; self.sell_orders = {}
    class TradingState:
        def __init__(self):
            self.order_depths = {}; self.position = {}
            self.own_trades = {}; self.market_trades = {}
            self.traderData = ""; self.timestamp = 0

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

POSITION_LIMITS: Dict[str, int] = {
    "HYDROGEL_PACK": 200,
    "VELVETFRUIT_EXTRACT": 200,
    **{f"VEV_{k}": 300 for k in [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]},
}

SMILE_STRIKES = [5000, 5100, 5200, 5300, 5400, 5500]
TRADE_STRIKES = [5000, 5100, 5200, 5300, 5400, 5500]

# ── Module enable flags (for isolation A/B testing in live) ───────────────
# Flip these to test individual strategies in isolation. Keep all True for
# normal operation.
ENABLE_HYDROGEL    = True
ENABLE_VELVETFRUIT = True
ENABLE_VEV_4000    = True
ENABLE_OPTIONS     = True

ROUND_START_TTE_DAYS = 5   # TTE at start of Round 3
IV_THRESHOLD = 2.0         # legacy; dynamic threshold now used in _trade_option_ewma
OPTION_PASSIVE_SIZE = 20   # base passive quote size per side per option
OPTION_TAKE_CAP    = 60    # cap aggressive take size per side per tick
# Dynamic take threshold (from teammate's algo): scale to local volatility of
# each strike. Keeps statistical significance consistent across regimes.
EWMA_TAKE_SIGMA_MULT = 0.25   # take threshold = SIGMA_MULT * rolling_std(window)
EWMA_TAKE_MIN_THRESH = 1.0    # floor on dynamic threshold

# HYDROGEL_PACK anchor. Historical data oscillated around 10000, but live round
# drifted −51 in 100k ticks, so a hard anchor got us trapped long at position limit.
# Instead of fair = 10000, we blend: 30% toward 10000, 70% toward the current
# wall_mid. Keeps some mean-reversion bias, but follows the market when it drifts.
HYDROGEL_FAIR = 10000.0
HYDROGEL_ANCHOR_WEIGHT = 0.3

# Market-making safety: cap passive size per side, and skew fair against inventory
# so we don't stack longs (or shorts) in a trending market.
MM_PASSIVE_SIZE   = 30
MM_INVENTORY_SKEW = 2.0    # max price-tick shift of fair at 100% position

# EWMA / autocorr config for option trading
EWMA_HISTORY_LEN     = 60     # number of recent mids kept per symbol
EWMA_ALPHA           = 0.15   # EWMA weight on newest observation
AUTOCORR_WINDOW      = 30     # lookback for lag-1 autocorr test
AUTOCORR_GATE        = -0.05  # strike must show negative autocorr to trade
MIN_HISTORY_TO_TRADE = 20     # require at least this many observations

# VELVETFRUIT_EXTRACT z-score mean reversion (replaces MM on this product)
# Big-window OU exploit — lag-1 autocorr of −0.17 makes MR tradeable.
# 3000-tick window ≈ 10× half-life: wide enough to ignore tick noise,
# slow enough to track slow macro drift.
VEV_MR_WINDOW  = 3000
VEV_MR_ENTRY   = 2.0
VEV_MR_EXIT    = 0.5
VEV_MR_SIZE    = 30

# VEV_4000 synthetic-forward arbitrage (teammate's more aggressive params)
SYN_FORWARD_STRIKE = 4000
SYN_TAKE_THRESHOLD = 0.5   # was 1.0; fires more often, small +58 in live
SYN_PASSIVE_EDGE   = 3     # was 1; wider quotes to capture more of the ~20-wide market spread
SYN_PASSIVE_SIZE   = 40    # base passive quote size per side
SYN_TAKE_SIZE      = 80    # cap on aggressive take size per side per tick

# Empirical long-window betas (effective deltas) measured on Day 2 historical.
# Used both for the (disabled) beta-catchup module and for delta hedging.
BETA_DELTA = {
    4000: 1.00,  # deep ITM synthetic forward, full delta
    4500: 1.00,  # deep ITM (sparsely traded but still ~1)
    5000: 0.95,
    5100: 0.85,
    5200: 0.64,
    5300: 0.38,
    5400: 0.15,
    5500: 0.04,
    6000: 0.00,  # OTM, pinned at 0/1
    6500: 0.00,
}

# Delta hedging — DISABLED. Backtest sweep showed hedging at every ratio degrades
# PnL (60k → 38k at full hedge). The hedge displaces the natural VELVETFRUIT MM
# spread capture with directional positions that bleed against the underlying drift.
# Code retained behind flag for future experimentation.
ENABLE_DELTA_HEDGE = False
DELTA_HEDGE_RATIO  = 0.3

# Smile-based fair with bias correction. The parabolic smile fit has structural
# error per strike — leave-one-out analysis on Day 2 historical showed each strike
# sits at a stable IV offset from the quadratic prediction. We bake those biases
# in so that the corrected fair = BS(S, K, T, smile_iv + bias_K) is closer to
# the actual market IV on average.
SMILE_BIAS = {
    5000:  +0.0030,
    5100:  -0.0054,
    5200:  +0.0053,
    5300:  +0.0115,
    5400:  -0.0180,
    5500:  +0.0265,
}
ENABLE_SMILE_FAIR = False

# Level overlay: the AGGREGATE smile level (avg IV across strikes) has return
# lag-1 autocorr ≈ −0.46 — strongly mean-reverting in changes. When level is
# above its EWMA, all option fair prices shift down (we sell more, buy less).
# When level is below EWMA, fairs shift up. Per-strike adjustment is vega-weighted.
ENABLE_LEVEL_OVERLAY = True
LEVEL_ALPHA          = 0.05   # slow EWMA on aggregate level
LEVEL_SCALE          = 0.1    # conservative: backtest sweep showed +314 at 0.1, degrades at higher
BETA_CATCHUP_WINDOW    = 200   # ticks of S/V history (longer = lower noise)
BETA_CATCHUP_THRESHOLD = 3.0   # require larger lag (was 1.0) to overcome idio noise
BETA_CATCHUP_SIZE      = 10    # smaller take size (was 20) — overlay, not primary
BETA_CATCHUP_MIN_DELTA = 0.20  # only trade strikes with non-trivial sensitivity
BETA_CATCHUP_MIN_DS    = 8.0   # require |ΔS| ≥ this to trigger — gates noise
ENABLE_BETA_CATCHUP    = False  # disabled — pattern doesn't survive trading mechanics

# ---------------------------------------------------------------------------
# Math helpers — pure stdlib, no scipy
# ---------------------------------------------------------------------------

_SQRT2 = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)


def _N(x: float) -> float:
    """Standard normal CDF via math.erf."""
    return 0.5 * (1.0 + math.erf(x / _SQRT2))


def _n(x: float) -> float:
    """Standard normal PDF."""
    return math.exp(-0.5 * x * x) / _SQRT2PI


def bs_call(S: float, K: float, T: float, sigma: float) -> float:
    """Black-Scholes call price (r=0)."""
    if T <= 1e-9 or sigma <= 1e-9:
        return max(0.0, S - K)
    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T
    return S * _N(d1) - K * _N(d2)


def _bs_vega(S: float, K: float, T: float, sigma: float) -> float:
    if T <= 1e-9 or sigma <= 1e-9:
        return 0.0
    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / (sigma * sqrt_T)
    return S * _n(d1) * sqrt_T


def implied_vol(C: float, S: float, K: float, T: float) -> Optional[float]:
    """Newton-Raphson IV solve. Returns None when option has negligible extrinsic value."""
    if C <= max(0.0, S - K) + 0.05:
        return None
    sigma = 0.5
    for _ in range(100):
        price = bs_call(S, K, T, sigma)
        vega = _bs_vega(S, K, T, sigma)
        diff = price - C
        if abs(diff) < 1e-5:
            return sigma if 0.01 < sigma < 5.0 else None
        if vega < 1e-10:
            break
        sigma -= diff / vega
        if sigma <= 0.0:
            sigma = 1e-6
    return sigma if 0.01 < sigma < 5.0 else None


def _polyfit2(xs: List[float], ys: List[float]) -> Optional[Tuple[float, float, float]]:
    """Least-squares fit of degree-2 poly y = a*x^2 + b*x + c without numpy."""
    n = len(xs)
    if n < 3:
        return None
    # Build normal equations for [a, b, c]
    s0 = n
    s1 = sum(xs)
    s2 = sum(x**2 for x in xs)
    s3 = sum(x**3 for x in xs)
    s4 = sum(x**4 for x in xs)
    t0 = sum(ys)
    t1 = sum(xs[i]*ys[i] for i in range(n))
    t2 = sum(xs[i]**2*ys[i] for i in range(n))
    # Matrix A = [[s4,s3,s2],[s3,s2,s1],[s2,s1,s0]], solve A*[a,b,c]=t
    A = [[s4, s3, s2], [s3, s2, s1], [s2, s1, s0]]
    b_vec = [t2, t1, t0]
    # Gaussian elimination with partial pivoting
    for col in range(3):
        pivot = max(range(col, 3), key=lambda r: abs(A[r][col]))
        A[col], A[pivot] = A[pivot], A[col]
        b_vec[col], b_vec[pivot] = b_vec[pivot], b_vec[col]
        if abs(A[col][col]) < 1e-12:
            return None
        for row in range(col + 1, 3):
            factor = A[row][col] / A[col][col]
            for k in range(col, 3):
                A[row][k] -= factor * A[col][k]
            b_vec[row] -= factor * b_vec[col]
    # Back-substitution
    coef = [0.0, 0.0, 0.0]
    for row in range(2, -1, -1):
        coef[row] = b_vec[row]
        for k in range(row + 1, 3):
            coef[row] -= A[row][k] * coef[k]
        coef[row] /= A[row][row]
    return coef[0], coef[1], coef[2]


def _polyval2(coeffs: Tuple[float, float, float], x: float) -> float:
    a, b, c = coeffs
    return a * x * x + b * x + c

# ---------------------------------------------------------------------------
# Order book helpers
# ---------------------------------------------------------------------------

def _wall_mid(depth: OrderDepth) -> Optional[float]:
    """Mid of highest-volume bid and highest-volume ask levels."""
    if not depth.buy_orders or not depth.sell_orders:
        return None
    bid_wall = max(depth.buy_orders, key=depth.buy_orders.get)
    ask_wall = min(depth.sell_orders, key=depth.sell_orders.get)  # most negative = largest volume
    return (bid_wall + ask_wall) / 2.0


def _best_bid_ask(depth: OrderDepth) -> Tuple[Optional[int], Optional[int]]:
    bb = max(depth.buy_orders) if depth.buy_orders else None
    ba = min(depth.sell_orders) if depth.sell_orders else None
    return bb, ba

# ---------------------------------------------------------------------------
# Trader
# ---------------------------------------------------------------------------

class Trader:

    def run(self, state: TradingState) -> Tuple[Dict[str, List[Order]], int, str]:
        result: Dict[str, List[Order]] = {}

        # ── Restore rolling mid history from traderData ───────────────────
        try:
            state_obj = json.loads(state.traderData) if state.traderData else {}
        except Exception:
            state_obj = {}
        history: Dict[str, List[float]] = state_obj.get("history", {})

        # ── Update history with current mids ──────────────────────────────
        # VELVETFRUIT keeps VEV_MR_WINDOW history for the z-score MR strategy;
        # everything else keeps EWMA_HISTORY_LEN.
        for sym, depth in state.order_depths.items():
            bb, ba = _best_bid_ask(depth)
            if bb is not None and ba is not None:
                mid = (bb + ba) / 2.0
                hist = history.get(sym, [])
                hist.append(mid)
                cap = VEV_MR_WINDOW if sym == "VELVETFRUIT_EXTRACT" else EWMA_HISTORY_LEN
                history[sym] = hist[-cap:]

        # ── Underlying price (VELVETFRUIT_EXTRACT) ────────────────────────
        vev_depth = state.order_depths.get("VELVETFRUIT_EXTRACT")
        S: float = 5250.0
        if vev_depth:
            wm = _wall_mid(vev_depth)
            if wm is not None:
                S = wm
            else:
                bb, ba = _best_bid_ask(vev_depth)
                if bb is not None and ba is not None:
                    S = (bb + ba) / 2.0

        # ── TTE (years) — still needed for VEV_4000 intrinsic check ───────
        tte_days = max(ROUND_START_TTE_DAYS - state.timestamp / 1_000_000.0, 1e-3)
        T = tte_days / 365.0

        # No smile fit in this variant
        smile = None

        # ── Compute aggregate option delta for hedging ────────────────────
        hedge_target = 0.0
        if ENABLE_DELTA_HEDGE:
            for K, delta in BETA_DELTA.items():
                opt_pos = state.position.get(f"VEV_{K}", 0)
                hedge_target -= delta * opt_pos
            hedge_target *= DELTA_HEDGE_RATIO
            # Clamp to position limit
            ve_limit = POSITION_LIMITS["VELVETFRUIT_EXTRACT"]
            hedge_target = max(-ve_limit, min(ve_limit, hedge_target))

        # ── HYDROGEL_PACK ─────────────────────────────────────────────────
        if ENABLE_HYDROGEL and "HYDROGEL_PACK" in state.order_depths:
            orders = self._market_make(state, "HYDROGEL_PACK")
            if orders:
                result["HYDROGEL_PACK"] = orders

        # ── VELVETFRUIT_EXTRACT — z-score mean reversion (replaces MM) ────
        # VELVETFRUIT has lag-1 return autocorr of −0.17: genuinely mean-reverting.
        # A wide-window MR strategy captures more edge than passive MM does.
        if ENABLE_VELVETFRUIT and vev_depth is not None:
            orders = self._trade_vev_mr(state, history.get("VELVETFRUIT_EXTRACT", []))
            if orders:
                result["VELVETFRUIT_EXTRACT"] = orders

        # ── Aggregate smile level overlay ─────────────────────────────────
        level_dev = 0.0
        if ENABLE_LEVEL_OVERLAY and ENABLE_OPTIONS:
            ivs_now_overlay = []
            for K in TRADE_STRIKES:
                sym = f"VEV_{K}"
                if sym not in state.order_depths:
                    continue
                bb_o, ba_o = _best_bid_ask(state.order_depths[sym])
                if bb_o is None or ba_o is None:
                    continue
                mid_o = (bb_o + ba_o) / 2.0
                v_o = implied_vol(mid_o, S, K, T)
                if v_o is not None:
                    ivs_now_overlay.append(v_o)
            if ivs_now_overlay:
                level_now = sum(ivs_now_overlay) / len(ivs_now_overlay)
                level_ewma = state_obj.get("level_ewma", level_now)
                level_ewma = LEVEL_ALPHA * level_now + (1 - LEVEL_ALPHA) * level_ewma
                state_obj["level_ewma"] = level_ewma
                level_dev = level_now - level_ewma

        # ── Options scalping ─────────────────────────────────────────────
        # Either smile-fair-with-bias (Option 2) or EWMA-fair (default), gated by flag.
        if ENABLE_OPTIONS:
            if ENABLE_SMILE_FAIR:
                # Compute IVs once per tick for leave-one-out smile fits
                ivs_now = {}
                for K in TRADE_STRIKES:
                    sym = f"VEV_{K}"
                    if sym not in state.order_depths:
                        continue
                    bb, ba = _best_bid_ask(state.order_depths[sym])
                    if bb is None or ba is None:
                        continue
                    mid = (bb + ba) / 2.0
                    iv = implied_vol(mid, S, K, T)
                    if iv is not None:
                        ivs_now[K] = iv
                for K in TRADE_STRIKES:
                    sym = f"VEV_{K}"
                    if sym not in state.order_depths or K not in ivs_now:
                        continue
                    orders = self._trade_option_smile(state, sym, K, S, T, ivs_now, history.get(sym, []))
                    if orders:
                        result[sym] = orders
            else:
                level_ewma_for_vega = state_obj.get("level_ewma", 0.24)
                for K in TRADE_STRIKES:
                    sym = f"VEV_{K}"
                    if sym not in state.order_depths:
                        continue
                    orders = self._trade_option_ewma(
                        state, sym, history.get(sym, []),
                        K=K, S=S, T=T,
                        level_dev=level_dev, level_ewma=level_ewma_for_vega,
                    )
                    if orders:
                        result[sym] = orders

        # ── Beta-catchup (cross-product) ─────────────────────────────────
        if ENABLE_BETA_CATCHUP and ENABLE_OPTIONS:
            S_hist = history.get("VELVETFRUIT_EXTRACT", [])
            for K in TRADE_STRIKES:
                sym = f"VEV_{K}"
                if sym not in state.order_depths:
                    continue
                bc_orders = self._trade_beta_catchup(state, sym, K, S_hist, history.get(sym, []))
                if bc_orders:
                    result.setdefault(sym, []).extend(bc_orders)

        # ── VEV_4000 synthetic forward ───────────────────────────────────
        if ENABLE_VEV_4000:
            orders = self._trade_synthetic_forward(state, S)
            if orders:
                result[f"VEV_{SYN_FORWARD_STRIKE}"] = orders

        # ── Persist rolling history ──────────────────────────────────────
        state_obj["history"] = history
        return result, 0, json.dumps(state_obj)

    # ── Smile ─────────────────────────────────────────────────────────────

    def _fit_smile(
        self, state: TradingState, S: float, T: float
    ) -> Optional[Tuple[float, float, float]]:
        ms: List[float] = []
        ivs: List[float] = []
        for K in SMILE_STRIKES:
            depth = state.order_depths.get(f"VEV_{K}")
            if depth is None:
                continue
            bb, ba = _best_bid_ask(depth)
            if bb is None or ba is None:
                continue
            mid = (bb + ba) / 2.0
            iv = implied_vol(mid, S, K, T)
            if iv is not None:
                ms.append(math.log(S / K))
                ivs.append(iv)
        return _polyfit2(ms, ivs)

    # ── Option trading (EWMA + autocorr gate) ─────────────────────────────

    def _trade_option_ewma(
        self,
        state: TradingState,
        sym: str,
        history: List[float],
        K: int = 0,
        S: float = 0.0,
        T: float = 0.0,
        level_dev: float = 0.0,
        level_ewma: float = 0.24,
    ) -> List[Order]:
        """Trade an option using its own EWMA mid as fair and a lag-1 autocorr
        gate. Optional level overlay biases fair by −level_dev × vega × scale,
        leveraging the aggregate-smile-level mean reversion (lag-1 ≈ −0.46).
        """
        orders: List[Order] = []
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        if len(history) < MIN_HISTORY_TO_TRADE:
            return orders

        # EWMA fair value
        ewma = history[0]
        for x in history[1:]:
            ewma = EWMA_ALPHA * x + (1 - EWMA_ALPHA) * ewma

        # Lag-1 autocorr of 1-tick returns
        window = history[-AUTOCORR_WINDOW:]
        if len(window) < 5:
            return orders
        rets = [window[i+1] - window[i] for i in range(len(window) - 1)]
        mean_r = sum(rets) / len(rets)
        dev = [r - mean_r for r in rets]
        num = sum(dev[i] * dev[i+1] for i in range(len(dev) - 1))
        den = sum(d * d for d in dev)
        if den < 1e-9:
            return orders
        autocorr = num / den
        if autocorr >= AUTOCORR_GATE:
            return orders

        # Dynamic take threshold (from teammate's algo): scale to local volatility
        # of this strike. Keeps trigger at consistent statistical significance.
        w_mean = sum(window) / len(window)
        w_var  = sum((x - w_mean) ** 2 for x in window) / len(window)
        w_std  = math.sqrt(w_var)
        dyn_thresh = max(EWMA_TAKE_MIN_THRESH, EWMA_TAKE_SIGMA_MULT * w_std)

        # Inventory-skewed fair
        fair = ewma - (pos / limit) * MM_INVENTORY_SKEW

        # Level overlay: when aggregate smile level is above its EWMA, all option
        # fairs shift down (vega-weighted) so we sell more aggressively. Mean
        # reversion of level (return lag-1 ≈ −0.46) means high level → expect drop.
        if ENABLE_LEVEL_OVERLAY and K > 0 and S > 0 and T > 0:
            vega = _bs_vega(S, K, T, max(level_ewma, 0.01))
            fair -= level_dev * vega * LEVEL_SCALE

        buy_dev = fair - ba
        sell_dev = bb - fair
        buy_cap = limit - pos
        sell_cap = limit + pos

        # Aggressive takes when market crosses fair by >= dyn_thresh.
        if buy_cap > 0 and buy_dev >= dyn_thresh:
            qty = min(-depth.sell_orders[ba], buy_cap, OPTION_TAKE_CAP)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                buy_cap -= qty

        if sell_cap > 0 and sell_dev >= dyn_thresh:
            qty = min(depth.buy_orders[bb], sell_cap, OPTION_TAKE_CAP)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
                sell_cap -= qty

        # Passive quotes around skewed fair
        fair_int = int(round(fair))
        passive_bid = fair_int
        passive_ask = fair_int + 1

        if buy_cap > 0 and passive_bid > bb and passive_bid < ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, OPTION_PASSIVE_SIZE)))

        if sell_cap > 0 and passive_ask < ba and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, OPTION_PASSIVE_SIZE)))

        return orders

    # ── Option trading (smile-fit fair with empirical bias correction) ────

    def _trade_option_smile(
        self,
        state: TradingState,
        sym: str,
        K: int,
        S: float,
        T: float,
        ivs_now: Dict[int, float],
        history: List[float],
    ) -> List[Order]:
        """Fair price = BS(S, K, T, smile_iv + bias_K) where smile is fit
        leave-one-out from the OTHER strikes' IVs and bias_K is the empirical
        offset of strike K from the parabolic smile (measured on Day 2).
        Autocorr gate from EWMA approach is reused — only trade strikes whose
        recent mid returns mean-revert.
        """
        orders: List[Order] = []
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        # Autocorr gate (reuses mid history for stability check)
        if len(history) < MIN_HISTORY_TO_TRADE:
            return orders
        window = history[-AUTOCORR_WINDOW:]
        if len(window) < 5:
            return orders
        rets = [window[i+1] - window[i] for i in range(len(window) - 1)]
        mean_r = sum(rets) / len(rets)
        dev_r = [r - mean_r for r in rets]
        num = sum(dev_r[i] * dev_r[i+1] for i in range(len(dev_r) - 1))
        den = sum(d * d for d in dev_r)
        if den < 1e-9:
            return orders
        autocorr = num / den
        if autocorr >= AUTOCORR_GATE:
            return orders

        # Leave-one-out smile fit
        others = [(k, v) for k, v in ivs_now.items() if k != K]
        if len(others) < 3:
            return orders
        ms = [math.log(S / k) for k, _ in others]
        vs = [v for _, v in others]
        coeffs = _polyfit2(ms, vs)
        if coeffs is None:
            return orders
        smile_iv = _polyval2(coeffs, math.log(S / K))
        corrected_iv = max(0.01, smile_iv + SMILE_BIAS.get(K, 0.0))
        fair_p = bs_call(S, K, T, corrected_iv)

        # Inventory skew applied to fair price (in price units)
        fair = fair_p - (pos / limit) * MM_INVENTORY_SKEW

        buy_dev = fair - ba
        sell_dev = bb - fair
        buy_cap = limit - pos
        sell_cap = limit + pos

        if buy_cap > 0 and buy_dev >= EWMA_TAKE_MIN_THRESH:
            qty = min(-depth.sell_orders[ba], buy_cap, OPTION_TAKE_CAP)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                buy_cap -= qty

        if sell_cap > 0 and sell_dev >= EWMA_TAKE_MIN_THRESH:
            qty = min(depth.buy_orders[bb], sell_cap, OPTION_TAKE_CAP)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
                sell_cap -= qty

        fair_int = int(round(fair))
        passive_bid = fair_int
        passive_ask = fair_int + 1
        if buy_cap > 0 and passive_bid > bb and passive_bid < ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, OPTION_PASSIVE_SIZE)))
        if sell_cap > 0 and passive_ask < ba and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, OPTION_PASSIVE_SIZE)))

        return orders

    # ── Beta-catchup (cross-product convergence) ──────────────────────────

    def _trade_beta_catchup(
        self,
        state: TradingState,
        sym: str,
        K: int,
        S_history: List[float],
        V_history: List[float],
    ) -> List[Order]:
        """Options under-respond to the underlying at short timescales but
        converge to BS delta over ~100 ticks. Detect the lag and trade the
        convergence: if the option is "behind" S by more than threshold, BUY;
        if it's "ahead", SELL.
        """
        if len(S_history) <= BETA_CATCHUP_WINDOW or len(V_history) <= BETA_CATCHUP_WINDOW:
            return []

        delta = BETA_DELTA.get(K, 0.0)
        if delta < BETA_CATCHUP_MIN_DELTA:
            return []

        dS = S_history[-1] - S_history[-BETA_CATCHUP_WINDOW - 1]
        dV = V_history[-1] - V_history[-BETA_CATCHUP_WINDOW - 1]

        # Gate: only trigger when S has moved meaningfully. Otherwise dV is dominated
        # by option-specific noise and our "lag" computation is meaningless.
        if abs(dS) < BETA_CATCHUP_MIN_DS:
            return []

        expected_dV = delta * dS
        lag = expected_dV - dV  # positive: option behind S, should rise → BUY

        if abs(lag) < BETA_CATCHUP_THRESHOLD:
            return []

        depth = state.order_depths.get(sym)
        if depth is None:
            return []
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        buy_cap = limit - pos
        sell_cap = limit + pos

        orders: List[Order] = []

        if lag > BETA_CATCHUP_THRESHOLD and buy_cap > 0:
            qty = min(-depth.sell_orders[ba], buy_cap, BETA_CATCHUP_SIZE)
            if qty > 0:
                orders.append(Order(sym, ba, qty))

        if lag < -BETA_CATCHUP_THRESHOLD and sell_cap > 0:
            qty = min(depth.buy_orders[bb], sell_cap, BETA_CATCHUP_SIZE)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))

        return orders

    # ── VELVETFRUIT mean reversion (large-window z-score) ─────────────────

    def _trade_vev_mr(self, state: TradingState, history: List[float]) -> List[Order]:
        """Z-score MR on VELVETFRUIT_EXTRACT mids using a 3000-tick rolling
        mean & std (10× half-life). Wide enough to filter tick noise, slow
        enough to track slow macro drift. Replaces passive MM — the MR exploit
        captures more of the underlying OU dynamics than spread capture does.
        Entry at |z| > 2.0, exit at |z| < 0.5.
        """
        sym = "VELVETFRUIT_EXTRACT"
        depth = state.order_depths.get(sym)
        orders: List[Order] = []
        if depth is None:
            return orders
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        n = len(history)
        if n < min(VEV_MR_WINDOW // 4, 200):
            return orders  # warm-up period

        mu = sum(history) / n
        var = sum((x - mu) ** 2 for x in history) / n
        sigma = var ** 0.5
        if sigma < 1e-9:
            return orders

        mid = (bb + ba) / 2.0
        z = (mid - mu) / sigma
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        if z < -VEV_MR_ENTRY and pos < limit:
            qty = min(VEV_MR_SIZE, limit - pos)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
        elif z > VEV_MR_ENTRY and pos > -limit:
            qty = min(VEV_MR_SIZE, limit + pos)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
        elif pos > 0 and z >= -VEV_MR_EXIT:
            orders.append(Order(sym, bb, -pos))
        elif pos < 0 and z <= VEV_MR_EXIT:
            orders.append(Order(sym, ba, -pos))

        return orders

    # ── Synthetic forward arbitrage (VEV_4000) ────────────────────────────

    def _trade_synthetic_forward(self, state: TradingState, S: float) -> List[Order]:
        """VEV_4000 is priced at ≈ intrinsic (S − K) with negligible time premium,
        so it behaves as a delta-1 synthetic long on VELVETFRUIT_EXTRACT. Its premium
        (mid − intrinsic) has lag-1 autocorr ≈ −0.5: strongly mean-reverting. The
        market posts a ~20-wide bid/ask around mid, so we sit inside that spread
        at fair ± SYN_PASSIVE_EDGE and lift/hit any quote that crosses fair.
        """
        sym = f"VEV_{SYN_FORWARD_STRIKE}"
        depth = state.order_depths.get(sym)
        if depth is None:
            return []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        fair = max(S - SYN_FORWARD_STRIKE, 0.0)
        fair_int = int(round(fair))

        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        buy_cap = limit - pos
        sell_cap = limit + pos

        orders: List[Order] = []

        # ── Aggressive takes when market crosses fair ────────────────────
        buy_dev = fair - ba        # ask below fair → free premium to buy
        if buy_cap > 0 and buy_dev >= SYN_TAKE_THRESHOLD:
            qty = min(-depth.sell_orders[ba], buy_cap, SYN_TAKE_SIZE)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                buy_cap -= qty

        sell_dev = bb - fair       # bid above fair → free premium to sell
        if sell_cap > 0 and sell_dev >= SYN_TAKE_THRESHOLD:
            qty = min(depth.buy_orders[bb], sell_cap, SYN_TAKE_SIZE)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
                sell_cap -= qty

        # ── Passive quotes inside the wide market spread ─────────────────
        passive_bid = fair_int - SYN_PASSIVE_EDGE
        passive_ask = fair_int + SYN_PASSIVE_EDGE

        if buy_cap > 0 and passive_bid > bb and passive_bid < ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, SYN_PASSIVE_SIZE)))

        if sell_cap > 0 and passive_ask < ba and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, SYN_PASSIVE_SIZE)))

        return orders

    # ── Market making (HYDROGEL_PACK and VELVETFRUIT_EXTRACT) ─────────────

    def _market_make(self, state: TradingState, sym: str, target_pos: float = 0.0) -> List[Order]:
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        wall = _wall_mid(depth) or (bb + ba) / 2.0

        # No hardcoded anchors. HYDROGEL and VELVETFRUIT both track wall_mid.
        # The 10000 anchor (Magritte thesis) held in historical data but the live
        # round drifted −51 ticks, which is exactly the failure mode of any fixed
        # fair. Let the market tell us where fair is.
        fair_raw = wall

        # Skew fair toward (pos − target_pos). For HYDROGEL target=0 (recovers
        # vanilla inventory skew). For VELVETFRUIT target=−Σ(δ_i × option_pos_i)
        # to encourage moving toward the hedge target.
        clamped = max(-1.0, min(1.0, (pos - target_pos) / limit))
        fair = fair_raw - clamped * MM_INVENTORY_SKEW

        pos_start = pos
        buy_used = 0
        sell_used = 0

        # ── Aggressive takes ──────────────────────────────────────────────
        for ask_p in sorted(depth.sell_orders.keys()):
            room = limit - pos_start - buy_used
            if room <= 0:
                break
            if ask_p < fair - 1:
                qty = min(-depth.sell_orders[ask_p], room)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty))
                    buy_used += qty

        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            room = limit + pos_start - sell_used
            if room <= 0:
                break
            if bid_p > fair + 1:
                qty = min(depth.buy_orders[bid_p], room)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty))
                    sell_used += qty

        # ── Passive quotes (bounded size) ─────────────────────────────────
        buy_cap = limit - pos_start - buy_used
        sell_cap = limit + pos_start - sell_used
        fair_int = int(round(fair))

        if buy_cap > 0:
            passive_b = min(bb + 1, fair_int - 1)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, MM_PASSIVE_SIZE)))

        if sell_cap > 0:
            passive_a = max(ba - 1, fair_int + 1)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, MM_PASSIVE_SIZE)))

        return orders