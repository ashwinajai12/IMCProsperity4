"""
Round 4 Algorithm — Mark-aware strategies on top of Round 3 base.

Key changes vs round3.py:
  1. Mark 22 fixed-sigma pricing — replace noisy real-time smile fit with
     empirically measured per-strike sigma (0.233–0.248) from Round 4 data.
     Mark 22 consistently prices at this sigma, making it the reliable fair-value
     anchor. Eliminates smile-fitting noise and stale-mid-price problems.
  2. Undercut via formula — passive sell posted at BS(S,K,T,σ22)−1 tick,
     positioning us just below where Mark 22 will appear rather than
     blindly at current ask−1. Mark 01's buy flow then fills us first.
  3. Mark 55 VEF bias — EMA of Mark 55 net VEF flow shifts our VEF fair.
  4. Mark 67 follow — when Mark 67 is buying VEF, lean bullish by MARK67_BIAS.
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

TRADE_STRIKES  = [5200, 5300, 5400, 5500]  # undercut Mark 22 (Mark 01 buy flow)
EWMA_STRIKES   = [5000, 5100]               # EWMA scalp (port from 467230_marks)
EWMA_HISTORY_LEN     = 60
EWMA_ALPHA           = 0.15
AUTOCORR_WINDOW      = 30
AUTOCORR_GATE        = -0.05
MIN_HISTORY_TO_TRADE = 20
EWMA_TAKE_SIGMA_MULT = 0.25
EWMA_TAKE_MIN_THRESH = 1.0
EWMA_PASSIVE_SIZE    = 20
EWMA_TAKE_CAP        = 60
EWMA_INVENTORY_SKEW  = 1.0
EWMA_PASSIVE_EDGE    = 0

ROUND_START_TTE_DAYS = 5

# Mark 22's implied volatility per strike, measured from Round 4 data.
# They consistently price with sigma ~0.235–0.248 (much more stable than
# a real-time smile fit from noisy mid-prices).
MARK22_SIGMA_BY_STRIKE: Dict[int, float] = {
    5000: 0.235, 5100: 0.235, 5200: 0.235,
    5300: 0.238, 5400: 0.228, 5500: 0.240,
}
MARK22_UNDERCUT_TICKS = 2   # post passive sell this many ticks below Mark 22's predicted ask

IV_THRESHOLD   = 0.15
OPTION_PASSIVE_SIZE = 40
OPTION_TAKE_CAP     = 5
OPTION_SCALE_UNIT   = 1.0

HYDROGEL_FAIR          = 10000.0
HYDROGEL_ANCHOR_WEIGHT = 0.44

MM_PASSIVE_SIZE   = 30
MM_INVENTORY_SKEW = 3.7
VEF_INVENTORY_SKEW = 1.0

SYN_FORWARD_STRIKES = [4000, 4500]  # deep ITM calls traded at ~intrinsic value
SYN_TAKE_THRESHOLD = 1.0
SYN_PASSIVE_EDGE   = 9
SYN_PASSIVE_SIZE   = 40
SYN_TAKE_SIZE      = 80
# Feature toggles ported from 467230_marks (per-strike)
# Test in isolation: the +$6k VEV_4000 gap could come from any/all of these.
SYN_ENABLE_IMBALANCE   = {4000: True, 4500: True}
SYN_IMBALANCE_SCALE    = 1.0
SYN_ENABLE_MULTILEVEL  = {4000: False, 4500: False}
SYN_ENABLE_PASSIVE_CAP = {4000: False, 4500: False}

# VEF z-score mean reversion (port from 467230_marks _trade_velvet)
VEF_MR_WINDOW       = 3000
VEF_MR_ENTRY_LONG   = 2.0
VEF_MR_ENTRY_SHORT  = 1.75
VEF_MR_EXIT         = 0.25
VEF_MR_SIZE         = 30
VEF_MR_SIZE_SCALE   = 3.0
VEF_MR_SIZE_MAX     = 60
VEF_SURFACE_MAX     = 2     # require tight option surface (5200/5300 spread<=2) to enter
VEF_CAP_TO_L1       = True

# Mark-aware knobs
MARK01_AMPLIFY_MULT    = 1.0  # multiply passive sell size when Mark 01 was active
MARK55_BIAS_SCALE      = 0.005 # VEF fair shift per unit of Mark 55 net qty
MARK67_BIAS            = 1.1  # extra VEF fair shift (up) when Mark 67 is buying
MARK55_DECAY           = 0.85 # EMA decay for running Mark 55 net signal

# Trade-tape bias (Mark-signed flow). Per-trade contribution into a leaky
# integrator: tape_bias = TAPE_DECAY * tape_bias + Σ_trade qty * (M[buyer] - M[seller]).
# Apply TAPE_SCALE * tape_bias as fair-value shift.
MARK_SIGNAL = {
    "Mark 14":  1.0,
    "Mark 01":  0.3,
    "Mark 67":  0.2,
    "Mark 38": -1.0,
    "Mark 55": -0.4,
}
TAPE_DECAY        = 0.80   # per-tick (~3-tick half-life; signal realizes fast)
TAPE_SCALE_HG     = 0.05
TAPE_SCALE_VEF    = 0.05
TAPE_BIAS_CLIP    = 2.0    # max absolute fair shift in ticks
APPLY_TAPE_HG     = True
APPLY_TAPE_VEF    = False  # per-product signal contradicts aggregate (Mark 14 VEF buy → VEF drops)

# ---------------------------------------------------------------------------
# Math helpers
# ---------------------------------------------------------------------------

_SQRT2   = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)


def _N(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / _SQRT2))


def _n(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT2PI


def bs_call(S: float, K: float, T: float, sigma: float) -> float:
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
    if C <= max(0.0, S - K) + 0.05:
        return None
    sigma = 0.5
    for _ in range(100):
        price = bs_call(S, K, T, sigma)
        vega  = _bs_vega(S, K, T, sigma)
        diff  = price - C
        if abs(diff) < 1e-5:
            return sigma if 0.01 < sigma < 5.0 else None
        if vega < 1e-10:
            break
        sigma -= diff / vega
        if sigma <= 0.0:
            sigma = 1e-6
    return sigma if 0.01 < sigma < 5.0 else None


def _polyfit2(xs: List[float], ys: List[float]) -> Optional[Tuple[float, float, float]]:
    n = len(xs)
    if n < 3:
        return None
    s0 = n
    s1 = sum(xs)
    s2 = sum(x**2 for x in xs)
    s3 = sum(x**3 for x in xs)
    s4 = sum(x**4 for x in xs)
    t0 = sum(ys)
    t1 = sum(xs[i]*ys[i] for i in range(n))
    t2 = sum(xs[i]**2*ys[i] for i in range(n))
    A = [[s4, s3, s2], [s3, s2, s1], [s2, s1, s0]]
    b_vec = [t2, t1, t0]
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
    if not depth.buy_orders or not depth.sell_orders:
        return None
    bid_wall = max(depth.buy_orders, key=depth.buy_orders.get)
    ask_wall = min(depth.sell_orders, key=depth.sell_orders.get)
    return (bid_wall + ask_wall) / 2.0


def _best_bid_ask(depth: OrderDepth) -> Tuple[Optional[int], Optional[int]]:
    bb = max(depth.buy_orders) if depth.buy_orders else None
    ba = min(depth.sell_orders) if depth.sell_orders else None
    return bb, ba


def _ewma(history: List[float], alpha: float) -> float:
    if not history:
        return 0.0
    e = history[0]
    for x in history[1:]:
        e = alpha * x + (1 - alpha) * e
    return e


def _imbalance(depth: OrderDepth) -> float:
    if not depth.buy_orders or not depth.sell_orders:
        return 0.0
    bb = max(depth.buy_orders); ba = min(depth.sell_orders)
    bv = depth.buy_orders[bb]; av = abs(depth.sell_orders[ba])
    total = bv + av
    return (bv - av) / total if total else 0.0

# ---------------------------------------------------------------------------
# Trader
# ---------------------------------------------------------------------------


class Trader:

    def run(self, state: TradingState) -> Tuple[Dict[str, List[Order]], int, str]:
        result: Dict[str, List[Order]] = {}

        # ── Load persistent state ─────────────────────────────────────────
        td: dict = {}
        if state.traderData:
            try:
                td = json.loads(state.traderData)
            except (json.JSONDecodeError, ValueError):
                td = {}

        # Running EMA of Mark 55 net VEF flow (positive = net buyer)
        m55_ema: float = td.get("m55_ema", 0.0)
        # Tracks whether Mark 01 bought options last tick (per strike)
        m01_active_last: Dict[str, bool] = td.get("m01_active", {})
        # Trade-tape leaky integrator (qty-weighted Mark-signed flow)
        tape_bias: float = td.get("tape_bias", 0.0)
        # VEF mid-price history for z-score MR (capped at VEF_MR_WINDOW)
        vef_history: List[float] = td.get("vef_history", [])
        # EWMA mid-price history per EWMA strike
        ewma_history: Dict[str, List[float]] = td.get("ewma_history", {})

        # Day tracking: backtester resets state.timestamp to 0 each day, so we detect
        # day transitions by watching for timestamp going backwards.
        last_ts: int = td.get("last_ts", 0)
        round_day: int = td.get("round_day", 1)
        if state.timestamp < last_ts - 100_000:
            round_day += 1
        td["last_ts"] = state.timestamp
        td["round_day"] = round_day

        # ── Parse Mark activity from this tick ────────────────────────────
        marks = self._parse_marks(state)

        # Mark 55 VEF net this tick → update EMA
        m55_vef_buy  = marks.get("Mark 55", {}).get("VEF_buy", 0)
        m55_vef_sell = marks.get("Mark 55", {}).get("VEF_sell", 0)
        m55_net_tick = m55_vef_buy - m55_vef_sell
        m55_ema = MARK55_DECAY * m55_ema + (1 - MARK55_DECAY) * m55_net_tick

        # Mark 67 active as VEF buyer this tick?
        m67_buying = marks.get("Mark 67", {}).get("VEF_buy", 0) > 0

        # Mark 01 active on options this tick?
        m01_active_now: Dict[str, bool] = {}
        for sym in [f"VEV_{k}" for k in TRADE_STRIKES]:
            m01_active_now[sym] = marks.get("Mark 01", {}).get(f"buy_{sym}", 0) > 0

        # Tape bias: integrate this tick's Mark-signed market flow, decay prior.
        tick_signal = 0.0
        for trades_for_sym in (state.market_trades or {}).values():
            for tr in trades_for_sym:
                buyer = getattr(tr, "buyer", "") or ""
                seller = getattr(tr, "seller", "") or ""
                qty = getattr(tr, "quantity", 0)
                if buyer in MARK_SIGNAL:
                    tick_signal += MARK_SIGNAL[buyer] * qty
                if seller in MARK_SIGNAL:
                    tick_signal -= MARK_SIGNAL[seller] * qty
        tape_bias = TAPE_DECAY * tape_bias + tick_signal
        # Cap to avoid runaway shifts in degenerate ticks
        capped_bias = max(-TAPE_BIAS_CLIP / max(TAPE_SCALE_HG, TAPE_SCALE_VEF, 1e-9),
                          min(TAPE_BIAS_CLIP / max(TAPE_SCALE_HG, TAPE_SCALE_VEF, 1e-9), tape_bias))
        tape_bias = capped_bias

        hg_tape_shift  = TAPE_SCALE_HG  * tape_bias if APPLY_TAPE_HG  else 0.0
        vef_tape_shift = TAPE_SCALE_VEF * tape_bias if APPLY_TAPE_VEF else 0.0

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
            # Append VEF mid to history (use simple mid not wall mid for stability)
            bb, ba = _best_bid_ask(vev_depth)
            if bb is not None and ba is not None:
                vef_history.append((bb + ba) / 2.0)
                vef_history = vef_history[-VEF_MR_WINDOW:]

        # ── TTE ───────────────────────────────────────────────────────────
        # Backtester resets timestamp each day; subtract elapsed days from TTE.
        tte_days = max(ROUND_START_TTE_DAYS - (round_day - 1) - state.timestamp / 1_000_000.0, 1e-3)
        T = tte_days / 365.0

        # ── HYDROGEL_PACK ─────────────────────────────────────────────────
        if "HYDROGEL_PACK" in state.order_depths:
            orders = self._market_make(state, "HYDROGEL_PACK", m55_ema=0.0, m67_buying=False,
                                       tape_shift=hg_tape_shift)
            if orders:
                result["HYDROGEL_PACK"] = orders

        # ── VELVETFRUIT_EXTRACT (z-score MR, port from 467230_marks) ──────
        if vev_depth is not None:
            orders = self._trade_velvet_mr(state, vef_history)
            if orders:
                result["VELVETFRUIT_EXTRACT"] = orders

        # ── Options: Mark 22 formula-based fair + undercut passive sell ───
        for K in TRADE_STRIKES:
            sym = f"VEV_{K}"
            if sym not in state.order_depths:
                continue
            orders = self._trade_option(state, sym, K, S, T,
                                        m01_was_active=m01_active_last.get(sym, False))
            if orders:
                result[sym] = orders

        # ── EWMA scalp on 5000/5100 ───────────────────────────────────────
        for K in EWMA_STRIKES:
            sym = f"VEV_{K}"
            if sym not in state.order_depths:
                continue
            depth = state.order_depths[sym]
            bb, ba = _best_bid_ask(depth)
            if bb is not None and ba is not None:
                hist = ewma_history.get(sym, [])
                hist.append((bb + ba) / 2.0)
                ewma_history[sym] = hist[-EWMA_HISTORY_LEN:]
            orders = self._trade_option_ewma(state, sym, ewma_history.get(sym, []))
            if orders:
                result[sym] = orders

        # ── Synthetic forwards (deep ITM calls ≈ intrinsic) ─────────────────
        for syn_k in SYN_FORWARD_STRIKES:
            orders = self._trade_synthetic_forward(state, S, syn_k)
            if orders:
                result[f"VEV_{syn_k}"] = orders

        # ── Save state ────────────────────────────────────────────────────
        td["m55_ema"]   = m55_ema
        td["m01_active"] = m01_active_now
        td["tape_bias"] = tape_bias
        td["vef_history"] = vef_history
        td["ewma_history"] = ewma_history

        return result, 0, json.dumps(td)

    # ── Mark activity parser ──────────────────────────────────────────────

    # ── EWMA + autocorr option scalp (port from 467230_marks) ─────────────

    def _trade_option_ewma(self, state: TradingState, sym: str, hist: List[float]) -> List[Order]:
        orders: List[Order] = []
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders
        if len(hist) < MIN_HISTORY_TO_TRADE:
            return orders

        ewma = _ewma(hist, EWMA_ALPHA)

        window = hist[-AUTOCORR_WINDOW:]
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

        w_mean = sum(window) / len(window)
        w_var = sum((x - w_mean) ** 2 for x in window) / len(window)
        w_std = math.sqrt(w_var)
        dyn_thresh = max(EWMA_TAKE_MIN_THRESH, EWMA_TAKE_SIGMA_MULT * w_std)

        fair = ewma - (pos / limit) * EWMA_INVENTORY_SKEW
        buy_cap = limit - pos
        sell_cap = limit + pos

        for ask_p in sorted(depth.sell_orders.keys()):
            if buy_cap <= 0: break
            if (fair - ask_p) >= dyn_thresh:
                qty = min(-depth.sell_orders[ask_p], buy_cap, EWMA_TAKE_CAP)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_cap -= qty
            else:
                break
        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            if sell_cap <= 0: break
            if (bid_p - fair) >= dyn_thresh:
                qty = min(depth.buy_orders[bid_p], sell_cap, EWMA_TAKE_CAP)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_cap -= qty
            else:
                break

        fair_int = int(round(fair))
        passive_bid = min(fair_int - EWMA_PASSIVE_EDGE, ba - 1)
        passive_ask = max(fair_int + 1 + EWMA_PASSIVE_EDGE, bb + 1)
        if buy_cap > 0 and passive_bid > bb:
            orders.append(Order(sym, passive_bid, min(buy_cap, EWMA_PASSIVE_SIZE)))
        if sell_cap > 0 and passive_ask < ba:
            orders.append(Order(sym, passive_ask, -min(sell_cap, EWMA_PASSIVE_SIZE)))

        return orders

    # ── VEF z-score mean reversion (port from 467230_marks._trade_velvet) ──

    def _trade_velvet_mr(self, state: TradingState, history: List[float]) -> List[Order]:
        sym = "VELVETFRUIT_EXTRACT"
        depth = state.order_depths[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        n = len(history)
        if n < min(VEF_MR_WINDOW // 4, 200):
            return orders

        mu = sum(history) / n
        var = sum((x - mu) ** 2 for x in history) / n
        sigma = var ** 0.5
        if sigma < 1e-9:
            return orders

        mid = (bb + ba) / 2.0
        z = (mid - mu) / sigma
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        # Surface tightness gate: require the option surface to be trading cleanly.
        def _spread(d):
            if d is None:
                return float("inf")
            b, a = _best_bid_ask(d)
            return float("inf") if b is None or a is None else a - b
        sp_5200 = _spread(state.order_depths.get("VEV_5200"))
        sp_5300 = _spread(state.order_depths.get("VEV_5300"))
        surface_tight = sp_5200 <= VEF_SURFACE_MAX and sp_5300 <= VEF_SURFACE_MAX

        excess = max(0.0, abs(z) - VEF_MR_ENTRY_LONG)
        scaled_size = int(round(VEF_MR_SIZE * (1.0 + excess * VEF_MR_SIZE_SCALE)))
        scaled_size = min(scaled_size, VEF_MR_SIZE_MAX)

        if z < -VEF_MR_ENTRY_LONG and pos < limit and surface_tight:
            avail = -depth.sell_orders.get(ba, 0)
            qty = min(scaled_size, limit - pos, avail) if VEF_CAP_TO_L1 else min(scaled_size, limit - pos)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
        elif z > VEF_MR_ENTRY_SHORT and pos > -limit and surface_tight:
            avail = depth.buy_orders.get(bb, 0)
            qty = min(scaled_size, limit + pos, avail) if VEF_CAP_TO_L1 else min(scaled_size, limit + pos)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
        elif pos > 0 and z >= -VEF_MR_EXIT:
            avail = depth.buy_orders.get(bb, 0)
            qty = min(pos, avail) if VEF_CAP_TO_L1 else pos
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
        elif pos < 0 and z <= VEF_MR_EXIT:
            avail = -depth.sell_orders.get(ba, 0)
            qty = min(-pos, avail) if VEF_CAP_TO_L1 else -pos
            if qty > 0:
                orders.append(Order(sym, ba, qty))

        return orders

    def _parse_marks(self, state: TradingState) -> Dict[str, Dict[str, float]]:
        """Returns {mark_id: {key: quantity}} for this tick's market trades."""
        out: Dict[str, Dict[str, float]] = {}
        for sym, trades in (state.market_trades or {}).items():
            for trade in trades:
                buyer  = getattr(trade, "buyer", "")  or ""
                seller = getattr(trade, "seller", "") or ""
                qty    = getattr(trade, "quantity", 0)
                if buyer and not buyer.startswith("SUBMISSION"):
                    b = out.setdefault(buyer, {})
                    if sym == "VELVETFRUIT_EXTRACT":
                        b["VEF_buy"] = b.get("VEF_buy", 0) + qty
                    else:
                        k = f"buy_{sym}"
                        b[k] = b.get(k, 0) + qty
                if seller and not seller.startswith("SUBMISSION"):
                    s = out.setdefault(seller, {})
                    if sym == "VELVETFRUIT_EXTRACT":
                        s["VEF_sell"] = s.get("VEF_sell", 0) + qty
                    else:
                        k = f"sell_{sym}"
                        s[k] = s.get(k, 0) + qty
        return out

    # ── Option scalping: Mark 22 formula-based fair ───────────────────────

    def _trade_option(
        self,
        state: TradingState,
        sym: str,
        K: int,
        S: float,
        T: float,
        m01_was_active: bool = False,
    ) -> List[Order]:
        orders: List[Order] = []
        depth = state.order_depths[sym]
        pos   = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        buy_cap  = limit - pos
        sell_cap = limit + pos

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        # Use Mark 22's measured per-strike sigma as fair value anchor.
        # More stable than a real-time smile fit and correctly reflects who
        # is actually setting the book (Mark 22 with consistent sigma ~0.24).
        sigma  = MARK22_SIGMA_BY_STRIKE.get(K, 0.245)
        fair_p = bs_call(S, K, T, sigma)

        buy_dev  = fair_p - ba   # positive → ask is below fair (cheap)
        sell_dev = bb - fair_p   # positive → bid is above fair (expensive)

        def _scaled_qty(deviation: float, cap: int) -> int:
            if deviation <= IV_THRESHOLD:
                return 0
            size = int(OPTION_PASSIVE_SIZE * deviation / OPTION_SCALE_UNIT)
            return min(size, cap, OPTION_TAKE_CAP)

        # Aggressive takes
        if buy_cap > 0 and buy_dev > IV_THRESHOLD:
            qty = min(-depth.sell_orders[ba], _scaled_qty(buy_dev, buy_cap))
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                pos += qty; buy_cap -= qty

        if sell_cap > 0 and sell_dev > IV_THRESHOLD:
            qty = min(depth.buy_orders[bb], _scaled_qty(sell_dev, sell_cap))
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
                pos -= qty; sell_cap -= qty

        passive_size = OPTION_PASSIVE_SIZE
        if m01_was_active and K >= 5200:
            passive_size = int(passive_size * MARK01_AMPLIFY_MULT)

        # Passive sell: post 1 tick below Mark 22's predicted ask.
        # This makes us the best offer so Mark 01's buy flow fills us first.
        passive_ask = int(fair_p) - MARK22_UNDERCUT_TICKS
        if sell_cap > 0 and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, passive_size)))

        # Passive bid: 1 further tick below passive_ask (guaranteed bid < ask)
        passive_bid = passive_ask - 1
        if buy_cap > 0 and passive_bid >= 1 and passive_bid < ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, passive_size)))

        return orders

    # ── Synthetic forward (deep ITM calls) ───────────────────────────────

    def _trade_synthetic_forward(self, state: TradingState, S: float, strike: int = 4000) -> List[Order]:
        sym   = f"VEV_{strike}"
        depth = state.order_depths.get(sym)
        if depth is None:
            return []
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        use_imbalance  = SYN_ENABLE_IMBALANCE.get(strike, False)
        use_multilevel = SYN_ENABLE_MULTILEVEL.get(strike, False)
        use_passive_cap = SYN_ENABLE_PASSIVE_CAP.get(strike, False)

        fair = max(S - strike, 0.0)
        if use_imbalance:
            fair += SYN_IMBALANCE_SCALE * _imbalance(depth)
        fair_int = int(round(fair))
        pos      = state.position.get(sym, 0)
        limit    = POSITION_LIMITS[sym]
        buy_cap  = limit - pos
        sell_cap = limit + pos
        orders: List[Order] = []

        if use_multilevel:
            for ask_p in sorted(depth.sell_orders.keys()):
                if buy_cap <= 0: break
                if (fair - ask_p) >= SYN_TAKE_THRESHOLD:
                    qty = min(-depth.sell_orders[ask_p], buy_cap, SYN_TAKE_SIZE)
                    if qty > 0:
                        orders.append(Order(sym, ask_p, qty)); buy_cap -= qty
                else:
                    break
            for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
                if sell_cap <= 0: break
                if (bid_p - fair) >= SYN_TAKE_THRESHOLD:
                    qty = min(depth.buy_orders[bid_p], sell_cap, SYN_TAKE_SIZE)
                    if qty > 0:
                        orders.append(Order(sym, bid_p, -qty)); sell_cap -= qty
                else:
                    break
        else:
            buy_dev  = fair - ba
            if buy_cap > 0 and buy_dev >= SYN_TAKE_THRESHOLD:
                qty = min(-depth.sell_orders[ba], buy_cap, SYN_TAKE_SIZE)
                if qty > 0:
                    orders.append(Order(sym, ba, qty)); buy_cap -= qty
            sell_dev = bb - fair
            if sell_cap > 0 and sell_dev >= SYN_TAKE_THRESHOLD:
                qty = min(depth.buy_orders[bb], sell_cap, SYN_TAKE_SIZE)
                if qty > 0:
                    orders.append(Order(sym, bb, -qty)); sell_cap -= qty

        if use_passive_cap:
            passive_bid = min(fair_int - SYN_PASSIVE_EDGE, ba - 1)
            passive_ask = max(fair_int + SYN_PASSIVE_EDGE, bb + 1)
            if buy_cap > 0 and passive_bid > bb:
                orders.append(Order(sym, passive_bid, min(buy_cap, SYN_PASSIVE_SIZE)))
            if sell_cap > 0 and passive_ask < ba:
                orders.append(Order(sym, passive_ask, -min(sell_cap, SYN_PASSIVE_SIZE)))
        else:
            passive_bid = fair_int - SYN_PASSIVE_EDGE
            passive_ask = fair_int + SYN_PASSIVE_EDGE
            if buy_cap > 0 and passive_bid > bb and passive_bid < ba:
                orders.append(Order(sym, passive_bid, min(buy_cap, SYN_PASSIVE_SIZE)))
            if sell_cap > 0 and passive_ask < ba and passive_ask > bb:
                orders.append(Order(sym, passive_ask, -min(sell_cap, SYN_PASSIVE_SIZE)))

        return orders

    # ── Market making (HYDROGEL + VEF) ───────────────────────────────────

    def _market_make(
        self,
        state: TradingState,
        sym: str,
        m55_ema: float,
        m67_buying: bool,
        tape_shift: float = 0.0,
    ) -> List[Order]:
        depth = state.order_depths[sym]
        pos   = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        wall = _wall_mid(depth) or (bb + ba) / 2.0

        if sym == "HYDROGEL_PACK":
            fair_raw = HYDROGEL_ANCHOR_WEIGHT * HYDROGEL_FAIR + (1 - HYDROGEL_ANCHOR_WEIGHT) * wall
            mark_bias = 0.0
        else:
            fair_raw  = wall
            # Strategy 4: Mark 55 EMA shifts fair in direction of their net flow
            mark_bias = m55_ema * MARK55_BIAS_SCALE
            # Strategy 5: Mark 67 buying → lean bullish by extra fixed amount
            if m67_buying:
                mark_bias += MARK67_BIAS

        skew_to_use = VEF_INVENTORY_SKEW if sym == "VELVETFRUIT_EXTRACT" else MM_INVENTORY_SKEW
        # Apply tape bias clipped to TAPE_BIAS_CLIP ticks for safety
        clipped_tape = max(-TAPE_BIAS_CLIP, min(TAPE_BIAS_CLIP, tape_shift))
        fair = fair_raw + mark_bias + clipped_tape - (pos / limit) * skew_to_use

        pos_start = pos
        buy_used  = 0
        sell_used = 0

        # Aggressive takes
        for ask_p in sorted(depth.sell_orders.keys()):
            room = limit - pos_start - buy_used
            if room <= 0:
                break
            if ask_p < fair - 1:
                qty = min(-depth.sell_orders[ask_p], room)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_used += qty

        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            room = limit + pos_start - sell_used
            if room <= 0:
                break
            if bid_p > fair + 1:
                qty = min(depth.buy_orders[bid_p], room)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_used += qty

        buy_cap  = limit - pos_start - buy_used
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