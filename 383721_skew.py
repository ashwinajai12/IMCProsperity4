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

ROUND_START_TTE_DAYS = 5   # TTE at start of Round 3
IV_THRESHOLD = 2.0         # price-space deviation to trigger aggressive take
OPTION_PASSIVE_SIZE = 20   # base passive quote size per side per option
OPTION_TAKE_CAP    = 60    # cap aggressive take size per side per tick (was cap = position limit)
# Conviction scaling: deviation measured in units of this baseline before clamping
OPTION_SCALE_UNIT = 1.0    # 1 price unit of deviation = 1x base size

# HYDROGEL_PACK anchor. Historical data oscillated around 10000, but live round
# drifted −51 in 100k ticks, so a hard anchor got us trapped long at position limit.
# Instead of fair = 10000, we blend: 30% toward 10000, 70% toward the current
# wall_mid. Keeps some mean-reversion bias, but follows the market when it drifts.
HYDROGEL_FAIR = 10000.0
HYDROGEL_ANCHOR_WEIGHT = 0.4

# Market-making safety: cap passive size per side, and skew fair against inventory
# so we don't stack longs (or shorts) in a trending market.
MM_PASSIVE_SIZE   = 30
MM_INVENTORY_SKEW = 1.0    # default skew for VELVETFRUIT MM and option EWMA scalp
HYDROGEL_INVENTORY_SKEW = 5.0   # stronger skew for HYDROGEL — protects against price drift overruns

# EWMA / autocorr config for option trading
EWMA_HISTORY_LEN     = 60     # number of recent mids kept per symbol
EWMA_ALPHA           = 0.15   # EWMA weight on newest observation
AUTOCORR_WINDOW      = 30     # lookback for lag-1 autocorr test
AUTOCORR_GATE        = -0.05  # strike must have autocorr below this to trade
MIN_HISTORY_TO_TRADE = 20     # require at least this many observations
EWMA_TAKE_SIGMA_MULT = 0.25   # take threshold = SIGMA_MULT * rolling_std(history)
EWMA_TAKE_MIN_THRESH = 1.0    # floor on dynamic threshold (binds in normal vol; MULT scales up during spikes)

# Option aggregate-level overlay — tested but disabled.
# Sweep of LEVEL_SCALE ∈ [0.0, 0.5] on 3-day backtest showed no monotonic signal:
# best +$747 at 0.15, worst −$3,407 at 0.5. Random walk around baseline — no real alpha.
# Left as flag-disabled; re-test if we ever get more data.
ENABLE_LEVEL_OVERLAY = False
LEVEL_ALPHA          = 0.05
LEVEL_SCALE          = 0.15

# VELVETFRUIT_EXTRACT mean-reversion (large-window OU exploit; replaces MM on this product)
# WIN=3000 = 10× half-life: stable mean that still tracks the slow macro drift.
VEV_MR_WINDOW = 3000
VEV_MR_ENTRY  = 2.0
VEV_MR_EXIT   = 0.5
VEV_MR_SIZE   = 30

# VEV_4000 synthetic-forward arbitrage
SYN_FORWARD_STRIKE = 4000
SYN_TAKE_THRESHOLD = 0.5   # ba below fair (or bb above fair) by this much → take
SYN_PASSIVE_EDGE   = 3     # passive quotes sit this far from fair on each side
SYN_PASSIVE_SIZE   = 40    # base passive quote size per side
SYN_TAKE_SIZE      = 80    # cap on aggressive take size per side per tick

# Smile-skew MR: trade RR(5200-5300) = mid_5200 - mid_5300.
# Stationary across all 3 days (ADF t=-5 to -8, hl=51-116, σ=3-4.5, mean ~+48).
# 2σ amplitude (6-9 ticks) > round-trip cost (~5 ticks) → tradeable.
ENABLE_SKEW = True
SKEW_LEG_LONG  = 5200    # buy this strike when RR cheap (z<0)
SKEW_LEG_SHORT = 5300    # sell this strike when RR cheap
SKEW_WINDOW = 1000       # rolling window for RR mean/std (≈10× HL on D0/D1)
SKEW_ENTRY  = 2.0
SKEW_EXIT   = 0.5
SKEW_MAX_PAIRS = 50      # max pair size at once (caps exposure on each leg)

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
        # VELVETFRUIT_EXTRACT keeps a longer history (VEV_MR_WINDOW) for the MR strategy;
        # all other symbols keep EWMA_HISTORY_LEN.
        skew_legs = {f"VEV_{SKEW_LEG_LONG}", f"VEV_{SKEW_LEG_SHORT}"} if ENABLE_SKEW else set()
        for sym, depth in state.order_depths.items():
            bb, ba = _best_bid_ask(depth)
            if bb is not None and ba is not None:
                mid = (bb + ba) / 2.0
                hist = history.get(sym, [])
                hist.append(mid)
                if sym == "VELVETFRUIT_EXTRACT":
                    cap = VEV_MR_WINDOW
                elif sym in skew_legs:
                    cap = SKEW_WINDOW
                else:
                    cap = EWMA_HISTORY_LEN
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

        # ── HYDROGEL_PACK ─────────────────────────────────────────────────
        if "HYDROGEL_PACK" in state.order_depths:
            orders = self._market_make(state, "HYDROGEL_PACK")
            if orders:
                result["HYDROGEL_PACK"] = orders

        # ── VELVETFRUIT_EXTRACT — large-window MR (replaces MM) ───────────
        if vev_depth is not None:
            orders = self._trade_vev_mr(state, history.get("VELVETFRUIT_EXTRACT", []))
            if orders:
                result["VELVETFRUIT_EXTRACT"] = orders

        # ── Aggregate smile-level overlay ────────────────────────────────
        # Compute current aggregate IV across tradeable strikes; update slow EWMA.
        # level_dev > 0 → level above its EWMA → expect decline → bias fairs down
        # to sell more aggressively.
        level_dev = 0.0
        level_ewma_for_vega = state_obj.get("level_ewma", 0.24)
        if ENABLE_LEVEL_OVERLAY:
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
                level_ewma_for_vega = LEVEL_ALPHA * level_now + (1 - LEVEL_ALPHA) * level_ewma_for_vega
                state_obj["level_ewma"] = level_ewma_for_vega
                level_dev = level_now - level_ewma_for_vega

        # ── Smile-skew MR (RR 5200-5300) ─────────────────────────────────
        # Run BEFORE EWMA scalp so EWMA on these strikes is gated off.
        skew_orders_long, skew_orders_short = [], []
        if ENABLE_SKEW:
            skew_orders_long, skew_orders_short = self._trade_smile_skew(
                state,
                history.get(f"VEV_{SKEW_LEG_LONG}", []),
                history.get(f"VEV_{SKEW_LEG_SHORT}", []),
            )
            if skew_orders_long:
                result[f"VEV_{SKEW_LEG_LONG}"] = skew_orders_long
            if skew_orders_short:
                result[f"VEV_{SKEW_LEG_SHORT}"] = skew_orders_short

        # ── Options scalping ─────────────────────────────────────────────
        # When skew is enabled, skip 5200/5300 (skew owns those strikes).
        skew_owned = {SKEW_LEG_LONG, SKEW_LEG_SHORT} if ENABLE_SKEW else set()
        for K in TRADE_STRIKES:
            if K in skew_owned:
                continue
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

        # ── VEV_4000 synthetic forward ───────────────────────────────────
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
        """Trade an option using its own EWMA as fair and a lag-1 autocorr
        gate to confirm the price mean-reverts. Optional level overlay biases
        fair by −level_dev × vega × LEVEL_SCALE to exploit aggregate-IV mean
        reversion (lag-1 ≈ −0.46).
        """
        orders: List[Order] = []
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        if len(history) < MIN_HISTORY_TO_TRADE:
            return orders  # warm-up period

        # EWMA fair value
        ewma = history[0]
        for x in history[1:]:
            ewma = EWMA_ALPHA * x + (1 - EWMA_ALPHA) * ewma

        # Lag-1 autocorr of 1-tick returns (last AUTOCORR_WINDOW observations)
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
            return orders  # not mean-reverting enough — skip this strike

        # Dynamic take threshold: scale to local volatility of this strike.
        # Static threshold either over-trades in calm regimes or fails to fire
        # in volatile ones; scaling to rolling std keeps the trigger at a
        # consistent statistical significance level.
        w_mean = sum(window) / len(window)
        w_var  = sum((x - w_mean) ** 2 for x in window) / len(window)
        w_std  = math.sqrt(w_var)
        dyn_thresh = max(EWMA_TAKE_MIN_THRESH, EWMA_TAKE_SIGMA_MULT * w_std)

        # Inventory-skewed fair
        fair = ewma - (pos / limit) * MM_INVENTORY_SKEW

        # Aggregate-level overlay: shift fair by vega-weighted aggregate IV
        # deviation. level_dev > 0 → aggregate IV is above its slow EWMA →
        # expect reversion (lag-1 ≈ −0.46) → bias fair down to sell more.
        if ENABLE_LEVEL_OVERLAY and K > 0 and S > 0 and T > 0:
            vega = _bs_vega(S, K, T, max(level_ewma, 0.01))
            fair -= level_dev * vega * LEVEL_SCALE

        buy_dev = fair - ba
        sell_dev = bb - fair
        buy_cap = limit - pos
        sell_cap = limit + pos

        # Aggressive takes when market crosses fair by >= dyn_thresh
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

    # ── VELVETFRUIT mean-reversion (large-window OU) ──────────────────────

    def _trade_vev_mr(self, state: TradingState, history: List[float]) -> List[Order]:
        """Z-score MR on VELVETFRUIT_EXTRACT mids using a 3000-tick rolling
        mean & std (10× half-life). Wide enough to filter tick noise (avoids
        the Shredder), slow enough to track macro drift (avoids the Steamroller).
        Replaces the MM strategy on VEV — the MR captures more of the underlying
        OU process than passive spread capture does.
        """
        sym   = "VELVETFRUIT_EXTRACT"
        depth = state.order_depths.get(sym)
        orders: List[Order] = []
        if depth is None: return orders
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None: return orders

        n = len(history)
        if n < min(VEV_MR_WINDOW // 4, 200):
            return orders  # warm-up

        mu = sum(history) / n
        var = sum((x - mu) ** 2 for x in history) / n
        sigma = var ** 0.5
        if sigma < 1e-9:
            return orders

        mid = (bb + ba) / 2.0
        z = (mid - mu) / sigma

        pos   = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        # Surface-tightness gate for ENTRIES only (informed-flow signal).
        # When VEV_5200 and VEV_5300 spreads are both ≤ 2, an informed bot
        # can hedge into a tight surface — so flow is real and z-score has edge.
        # When either spread is wider, VEV moves are mostly noise → skip entries.
        # Exits/closes are NOT gated — we always close on z-revert to avoid
        # holding losing positions through wide-spread periods.
        sp_5200 = sp_5300 = float('inf')
        d52 = state.order_depths.get('VEV_5200')
        if d52 is not None:
            b52, a52 = _best_bid_ask(d52)
            if b52 is not None and a52 is not None:
                sp_5200 = a52 - b52
        d53 = state.order_depths.get('VEV_5300')
        if d53 is not None:
            b53, a53 = _best_bid_ask(d53)
            if b53 is not None and a53 is not None:
                sp_5300 = a53 - b53
        surface_tight = (sp_5200 <= 2) and (sp_5300 <= 2)

        if z < -VEV_MR_ENTRY and pos < limit and surface_tight:
            qty = min(VEV_MR_SIZE, limit - pos)
            if qty > 0: orders.append(Order(sym, ba, qty))
        elif z > VEV_MR_ENTRY and pos > -limit and surface_tight:
            qty = min(VEV_MR_SIZE, limit + pos)
            if qty > 0: orders.append(Order(sym, bb, -qty))
        elif pos > 0 and z >= -VEV_MR_EXIT:
            orders.append(Order(sym, bb, -pos))
        elif pos < 0 and z <= VEV_MR_EXIT:
            orders.append(Order(sym, ba, -pos))

        return orders

    # ── Smile-skew MR (RR 5200-5300) ──────────────────────────────────────

    def _trade_smile_skew(
        self, state: TradingState,
        hist_long: List[float], hist_short: List[float],
    ) -> Tuple[List[Order], List[Order]]:
        """Trade the risk reversal RR(t) = mid_5200(t) - mid_5300(t) on z-score MR.
        Returns (orders_for_long_leg, orders_for_short_leg)."""
        sym_long  = f"VEV_{SKEW_LEG_LONG}"
        sym_short = f"VEV_{SKEW_LEG_SHORT}"
        d1 = state.order_depths.get(sym_long)
        d2 = state.order_depths.get(sym_short)
        if d1 is None or d2 is None: return [], []

        bb1, ba1 = _best_bid_ask(d1)
        bb2, ba2 = _best_bid_ask(d2)
        if bb1 is None or ba1 is None or bb2 is None or ba2 is None: return [], []

        # Need aligned histories of equal length to compute the RR series
        n_align = min(len(hist_long), len(hist_short))
        if n_align < SKEW_WINDOW: return [], []
        h1 = hist_long[-n_align:]
        h2 = hist_short[-n_align:]
        rr_hist = [h1[i] - h2[i] for i in range(n_align)]
        mu = sum(rr_hist) / n_align
        var = sum((x - mu) ** 2 for x in rr_hist) / n_align
        sd = var ** 0.5
        if sd < 1e-9: return [], []

        mid1 = (bb1 + ba1) / 2.0
        mid2 = (bb2 + ba2) / 2.0
        rr_now = mid1 - mid2
        z = (rr_now - mu) / sd

        pos1 = state.position.get(sym_long,  0)
        pos2 = state.position.get(sym_short, 0)
        lim1 = POSITION_LIMITS[sym_long]
        lim2 = POSITION_LIMITS[sym_short]

        orders_long: List[Order] = []
        orders_short: List[Order] = []

        # Long pair (RR cheap): buy 5200, sell 5300
        if z < -SKEW_ENTRY:
            avail_ba1 = -d1.sell_orders.get(ba1, 0)
            avail_bb2 = d2.buy_orders.get(bb2, 0)
            qty = min(SKEW_MAX_PAIRS,
                      lim1 - pos1, lim2 + pos2,
                      avail_ba1, avail_bb2)
            if qty > 0:
                orders_long.append(Order(sym_long, ba1, qty))
                orders_short.append(Order(sym_short, bb2, -qty))
        # Short pair (RR rich): sell 5200, buy 5300
        elif z > SKEW_ENTRY:
            avail_bb1 = d1.buy_orders.get(bb1, 0)
            avail_ba2 = -d2.sell_orders.get(ba2, 0)
            qty = min(SKEW_MAX_PAIRS,
                      lim1 + pos1, lim2 - pos2,
                      avail_bb1, avail_ba2)
            if qty > 0:
                orders_long.append(Order(sym_long, bb1, -qty))
                orders_short.append(Order(sym_short, ba2, qty))
        # Close pair when z reverts inside |EXIT|
        elif abs(z) < SKEW_EXIT:
            if pos1 > 0 and pos2 < 0:
                close = min(pos1, -pos2)
                if close > 0:
                    orders_long.append(Order(sym_long, bb1, -close))
                    orders_short.append(Order(sym_short, ba2, close))
            elif pos1 < 0 and pos2 > 0:
                close = min(-pos1, pos2)
                if close > 0:
                    orders_long.append(Order(sym_long, ba1, close))
                    orders_short.append(Order(sym_short, bb2, -close))

        return orders_long, orders_short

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

    def _market_make(self, state: TradingState, sym: str) -> List[Order]:
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        wall = _wall_mid(depth) or (bb + ba) / 2.0

        # HYDROGEL soft-anchors toward 10000 but follows the market when it drifts.
        if sym == "HYDROGEL_PACK":
            fair_raw = HYDROGEL_ANCHOR_WEIGHT * HYDROGEL_FAIR + (1 - HYDROGEL_ANCHOR_WEIGHT) * wall
        else:
            fair_raw = wall

        # Inventory skew: shift fair against current position so longs want to sell
        # and shorts want to buy. HYDROGEL uses a stronger skew to back off faster
        # during price drift events (live data showed −76 tick drift overrunning
        # the small default skew).
        skew = HYDROGEL_INVENTORY_SKEW if sym == "HYDROGEL_PACK" else MM_INVENTORY_SKEW
        fair = fair_raw - (pos / limit) * skew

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