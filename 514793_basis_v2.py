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

TRADE_STRIKES  = [5200, 5300, 5400, 5500, 6000, 6500]  # +deep wings (3-tier exit)

ROUND_START_TTE_DAYS = 5

# Mark 22's implied volatility per strike, measured from Round 4 data.
# They consistently price with sigma ~0.235–0.248 (much more stable than
# a real-time smile fit from noisy mid-prices).
MARK22_SIGMA_BY_STRIKE: Dict[int, float] = {
    5000: 0.235, 5100: 0.235, 5200: 0.235,
    5300: 0.238, 5400: 0.228, 5500: 0.240,
}
MARK22_UNDERCUT_TICKS = 2   # post passive sell this many ticks below Mark 22's predicted ask
# Mark 22's sigma for passive order placement, calibrated per strike at TTE=5 (day 1).
# Their sigma increases by ~0.015/day as TTE decreases — matched dynamically in code.
# This lets us post exactly 2 ticks below Mark 22 each day, capturing full premium.
MARK22_SIGMA_PASSIVE_BASE: Dict[int, float] = {
    5200: 0.292, 5300: 0.293, 5400: 0.272, 5500: 0.294,
}
MARK22_SIGMA_PASSIVE_SLOPE = 0.015  # legacy, used as fallback only

# Online σ tracking: each Mark 22 sell on V5200/V5300/V5400/V5500 updates
# rolling EMA σ per strike. Replaces static + day-drift formula.
ENABLE_DYNAMIC_SIGMA = True
DYNAMIC_SIGMA_ALPHA = 0.05  # EMA weight on each new implied σ observation  # sigma increase per day of TTE decrease

# EWMA + autocorr scalp: own-history fair value with mean-reversion gate.
# Trades only when lag-1 autocorr passes the gate (negative = MR signal valid).
# Used for 5000/5100 strikes where Mark 22 sigma anchor is unreliable.
EWMA_STRIKES         = [5000, 5100]
EWMA_HISTORY_LEN     = 60
EWMA_ALPHA           = 0.11
AUTOCORR_WINDOW      = 30
AUTOCORR_GATE        = -0.05
MIN_HISTORY_TO_TRADE = 20
EWMA_TAKE_SIGMA_MULT = 0.25
EWMA_TAKE_MIN_THRESH = 1.0
EWMA_PASSIVE_SIZE    = 20
EWMA_TAKE_CAP        = 60
EWMA_INVENTORY_SKEW  = 0.0

IV_THRESHOLD   = 0.12
OPTION_PASSIVE_SIZE = 60
OPTION_TAKE_CAP     = 5
OPTION_SCALE_UNIT   = 1.0

HYDROGEL_FAIR          = 10000.0
HYDROGEL_ANCHOR_WEIGHT = 0.46
VEF_FAIR               = 5248.0   # long-run mean from round 4 data
VEF_ANCHOR_WEIGHT      = 0.22     # gentle anchor toward VEF fair

MM_PASSIVE_SIZE   = 10
MM_INVENTORY_SKEW = 1.5
MM_INVENTORY_SKEW_SHORT = 2.0  # asymmetric: stronger skew when HG is short (+$360)
VEF_INVENTORY_SKEW = -0.3  # negative skew: lean into VEF position (+$908)
VEF_PASSIVE_OFFSET = 3  # post VEF passives further from fair (HG stays at 1)
HG_TAKE_CAP        = 15  # cap HG aggressive takes per tick — bounds short-window accumulation
OBI_SCALE_HG       = 1.0  # OBI fair shift in ticks per unit of OBI (-1..+1)
OBI_SCALE_VEF      = 5.0

SYN_FORWARD_STRIKES = [4000, 4500]  # deep ITM calls traded at ~intrinsic value
SYN_TAKE_THRESHOLD = 0.5
SYN_PASSIVE_EDGE   = 9
SYN_PASSIVE_SIZE   = 40
SYN_TAKE_SIZE      = 80

# Mark-aware knobs
MARK01_AMPLIFY_MULT    = 1.0  # multiply passive sell size when Mark 01 was active
MARK55_BIAS_SCALE      = 0.025 # VEF fair shift per unit of Mark 55 net qty
MARK67_BIAS            = 1.4  # extra VEF fair shift (up) when Mark 67 is buying
MARK55_DECAY           = 0.85 # EMA decay for running Mark 55 net signal

# Basis Z-score (trade-price V4000 vs VEF)
BASIS_HISTORY_LEN      = 100   # rolling window for mean/std
BASIS_MIN_HISTORY      = 20    # need at least this many ticks before trading
BASIS_Z_THRESHOLD      = 2.0   # |Z| > this triggers fair shift
BASIS_Z_THRESHOLD_M67  = 3.0   # raised threshold when Mark 67 active on VEF
BASIS_V4K_SHIFT_TICKS  = 3.0   # fair shift on V4000 (opposite to Z direction)
BASIS_VEF_SHIFT_TICKS  = 1.0   # fair shift on VEF (same direction as Z, for hedge)
BASIS_NUDGE_TTL        = 50    # ticks Mark 67 nudge persists


# Spread-conditional signals: only fire when product's spread is "tight",
# which is when informed flow dominates over noise. Found by per-spread
# bucketing of next-100-tick mid changes after Mark trades.
M22_VEF_TIGHT_SPREAD   = 3    # VEF spread <= this triggers M22 SELL contrarian bullish
M22_VEF_SCALE          = 3.0  # ticks per (qty/50) with size filter
M22_VEF_MIN_QTY        = 3    # only M22 sells with qty>=3 carry signal — +$656 with skew=-0.3
M14_HG_TIGHT_SPREAD    = 16   # HG spread <= this triggers M14 SELL informed bearish
M14_HG_SCALE           = 1.0  # ticks per (qty/50)

# Trade-tape bias: Mark-signed order flow EMA shifts HYDROGEL fair value.
# Mark 14 is an informed HYDROGEL buyer (+1.0); Mark 38 is contrarian (buy → bearish, −1.0).
MARK_SIGNAL: Dict[str, float] = {
    "Mark 14":  2.0,
    "Mark 01":  0.3,
    "Mark 67":  0.36,
    "Mark 38":  1.0,
    "Mark 55":  0.8,
}
TAPE_DECAY      = 0.80   # EMA decay per tick
TAPE_SCALE_HG   = 0.05   # applied shift = TAPE_SCALE_HG * tape_bias (clipped)
TAPE_BIAS_CLIP  = 5.5    # max fair-value shift in ticks
APPLY_TAPE_HG   = True
APPLY_TAPE_VEF  = False  # Mark 14 VEF buys contradict aggregate signal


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


def _obi(depth: OrderDepth) -> float:
    """Order book imbalance: (bid_vol - ask_vol) / (bid_vol + ask_vol)."""
    if not depth.buy_orders or not depth.sell_orders:
        return 0.0
    bv = sum(depth.buy_orders.values())
    av = sum(-q for q in depth.sell_orders.values())
    if bv + av == 0:
        return 0.0
    return (bv - av) / (bv + av)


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
        # Leaky EMA of Mark-signed cross-product order flow (positive = bullish HG)
        tape_bias: float = td.get("tape_bias", 0.0)
        # Tracks whether Mark 01 bought options last tick (per strike)
        m01_active_last: Dict[str, bool] = td.get("m01_active", {})
        # M14 HG net flow EMA — slower-acting bias (+$1,082)
        m14_hg_ema: float = td.get("m14_hg_ema", 0.0)
        # M38 HG net flow EMA — contrarian (M38 is dumb taker, opposite to M14)
        m38_hg_ema: float = td.get("m38_hg_ema", 0.0)
        # Rolling mid history for EWMA scalp on 5000/5100
        ewma_history: Dict[str, List[float]] = td.get("ewma_history", {})

        # Day tracking: live round persists traderData across days; we detect day
        # transitions when timestamp goes backward (e.g. 99900 → 0 between days).
        # Threshold of 1000 catches both live (max ts ~99900) and backtest (max ~999900)
        # without false-triggering on normal forward progress.
        last_ts: int = td.get("last_ts", 0)
        round_day: int = td.get("round_day", 1)
        # Basis Z state
        basis_history: list = td.get("basis_history", [])
        last_trade_v4k = td.get("last_trade_v4k", None)
        last_trade_vef = td.get("last_trade_vef", None)
        mark67_vef_ttl: int = max(0, td.get("mark67_vef_ttl", 0) - 1)
        if state.timestamp < last_ts - 1000:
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

        # M14 HG net flow EMA: slow accumulator of M14 HG buy/sell direction.
        # M14 is the smart MM in HG; their net flow direction predicts mid drift.
        _m14_hg_b = sum(getattr(t, 'quantity', 0) for t in (state.market_trades or {}).get('HYDROGEL_PACK', []) if getattr(t, 'buyer', '') == 'Mark 14')
        _m14_hg_s = sum(getattr(t, 'quantity', 0) for t in (state.market_trades or {}).get('HYDROGEL_PACK', []) if getattr(t, 'seller', '') == 'Mark 14')
        m14_hg_ema = 0.9 * m14_hg_ema + 0.1 * (_m14_hg_b - _m14_hg_s)
        _m38_hg_b = sum(getattr(t, 'quantity', 0) for t in (state.market_trades or {}).get('HYDROGEL_PACK', []) if getattr(t, 'buyer', '') == 'Mark 38')
        _m38_hg_s = sum(getattr(t, 'quantity', 0) for t in (state.market_trades or {}).get('HYDROGEL_PACK', []) if getattr(t, 'seller', '') == 'Mark 38')
        m38_hg_ema = 0.95 * m38_hg_ema + 0.05 * (_m38_hg_b - _m38_hg_s)

        # Mark 67 active as VEF buyer this tick?
        m67_buying = marks.get("Mark 67", {}).get("VEF_buy", 0) > 0

        # Mark 01 active on options this tick?
        m01_active_now: Dict[str, bool] = {}
        for sym in [f"VEV_{k}" for k in TRADE_STRIKES]:
            m01_active_now[sym] = marks.get("Mark 01", {}).get(f"buy_{sym}", 0) > 0

        # Tape bias: accumulate Mark-signed flow across ALL products this tick
        tick_signal = 0.0
        for sym, trades in (state.market_trades or {}).items():
            for trade in trades:
                buyer  = getattr(trade, "buyer",  "") or ""
                seller = getattr(trade, "seller", "") or ""
                qty    = getattr(trade, "quantity", 0)
                if buyer in MARK_SIGNAL:
                    tick_signal += MARK_SIGNAL[buyer] * qty
                if seller in MARK_SIGNAL:
                    tick_signal -= MARK_SIGNAL[seller] * qty
        tape_bias = TAPE_DECAY * tape_bias + tick_signal
        # Cap accumulator so it doesn't drift unboundedly
        _tape_cap = TAPE_BIAS_CLIP / max(TAPE_SCALE_HG, 1e-9)
        tape_bias = max(-_tape_cap, min(_tape_cap, tape_bias))
        hg_tape_shift = TAPE_SCALE_HG * tape_bias if APPLY_TAPE_HG else 0.0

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

        # ── TTE ───────────────────────────────────────────────────────────
        # Backtester resets timestamp each day; subtract elapsed days from TTE.
        tte_days = max(ROUND_START_TTE_DAYS - (round_day - 1) - state.timestamp / 1_000_000.0, 1e-3)
        T = tte_days / 365.0

        # Order book imbalance (OBI) signal: short-horizon directional bias
        # from resting order quantities. Helps capture micro price-pressure
        # that mean-reversion alone misses.
        hg_depth = state.order_depths.get("HYDROGEL_PACK")
        hg_obi_shift  = max(-5.0, min(5.0, OBI_SCALE_HG  * (_obi(hg_depth)  if hg_depth  is not None else 0.0)))
        # OBI_VEF time-of-day: stronger mid-day (peak directional flow) +$215
        # TOD removed (Stage 2 EDA: rate is uniform within day)
        _obi_vef_scale = OBI_SCALE_VEF  # single value (=5.0)
        vef_obi_shift = max(-5.0, min(5.0, _obi_vef_scale * (_obi(vev_depth) if vev_depth is not None else 0.0)))

        # M22 VEF directional signal removed: contributed -$160 (noise/slightly negative).
        # Mark 22's option sigma anchor (5200-5500) is kept — that's structural to option pricing.
        m22_vef_signal = 0.0

        # M14 SELL HG (tight spread): informed bearish (-$0.13 next-100 vs +$1.08 wide).
        m14_hg_signal = 0.0
        if hg_depth is not None:
            _hbb, _hba = _best_bid_ask(hg_depth)
            if _hbb is not None and _hba is not None and (_hba - _hbb) <= M14_HG_TIGHT_SPREAD:
                # M14 scale time-of-day: stronger mid-day +$352
                # TOD removed (Stage 2 EDA: rate is uniform within day)
                _m14_scale_tod = 1.0  # single value (avg of prior 0.5/1.5)
                for trade in (state.market_trades or {}).get('HYDROGEL_PACK', []):
                    qty_t = getattr(trade, 'quantity', 0)
                    if getattr(trade, 'seller', '') == 'Mark 14':
                        m14_hg_signal -= _m14_scale_tod * qty_t / 50.0
                    # M14 BUY HG is bullish (informed buyer): +$128 at scale=2.0
                    if getattr(trade, 'buyer', '') == 'Mark 14':
                        m14_hg_signal += 2.0 * qty_t / 50.0
        m14_hg_signal = max(-5.0, min(5.0, m14_hg_signal))

        # ── Basis Z-score (trade-price V4000 vs VEF) ────────────────────────
        # Update last trade prices from market_trades
        for _t in (state.market_trades or {}).get("VEV_4000", []):
            last_trade_v4k = getattr(_t, "price", last_trade_v4k)
        for _t in (state.market_trades or {}).get("VELVETFRUIT_EXTRACT", []):
            last_trade_vef = getattr(_t, "price", last_trade_vef)
            # Mark 67 detection on VEF (buy side)
            if getattr(_t, "buyer", "") == "Mark 67":
                mark67_vef_ttl = BASIS_NUDGE_TTL

        # Compute basis if we have both trade prices
        basis_z = 0.0
        if last_trade_v4k is not None and last_trade_vef is not None:
            current_basis = last_trade_v4k - (last_trade_vef - 4000.0)
            basis_history.append(current_basis)
            if len(basis_history) > BASIS_HISTORY_LEN:
                basis_history = basis_history[-BASIS_HISTORY_LEN:]
            if len(basis_history) >= BASIS_MIN_HISTORY:
                _b_mean = sum(basis_history) / len(basis_history)
                _b_var = sum((x - _b_mean) ** 2 for x in basis_history) / len(basis_history)
                _b_std = max(0.5, _b_var ** 0.5)
                basis_z = (current_basis - _b_mean) / _b_std

        # Determine fair-value shifts based on Z and Mark 67 nudge
        _z_thr = BASIS_Z_THRESHOLD_M67 if mark67_vef_ttl > 0 else BASIS_Z_THRESHOLD
        v4k_basis_shift = 0.0
        vef_basis_shift = 0.0
        if basis_z > _z_thr:
            # Basis too high → V4000 expensive → sell-bias → lower V4000 fair, raise VEF
            v4k_basis_shift = -BASIS_V4K_SHIFT_TICKS
            vef_basis_shift = +BASIS_VEF_SHIFT_TICKS
        elif basis_z < -_z_thr:
            v4k_basis_shift = +BASIS_V4K_SHIFT_TICKS
            vef_basis_shift = -BASIS_VEF_SHIFT_TICKS

        # ── Online σ tracking for TRADE_STRIKES (V5200-V5500) ───────────
        # Each Mark 22 sell observation contributes an implied-σ data point.
        # EMA-update the dynamic σ estimate per strike.
        sigma_dyn: Dict[str, float] = td.get("sigma_dyn", {})
        if ENABLE_DYNAMIC_SIGMA:
            for _K in [5200, 5300, 5400, 5500]:
                _sym = f"VEV_{_K}"
                _trades = (state.market_trades or {}).get(_sym, [])
                for _t in _trades:
                    if getattr(_t, "seller", "") != "Mark 22":
                        continue
                    _price = getattr(_t, "price", None)
                    if _price is None or _price <= 0:
                        continue
                    _iv = implied_vol(_price, S, _K, T)
                    if _iv is None or not (0.10 < _iv < 0.80):
                        continue
                    _key = str(_K)
                    _prev = sigma_dyn.get(_key, MARK22_SIGMA_PASSIVE_BASE.get(_K, 0.294))
                    sigma_dyn[_key] = (1 - DYNAMIC_SIGMA_ALPHA) * _prev + DYNAMIC_SIGMA_ALPHA * _iv
        td["sigma_dyn"] = sigma_dyn

        # M01 in VEF is INFORMED: M01 BUY → +0.23, SELL → -0.21.
        # M14 VEF signal removed: contributed only $214 (~noise level), mechanism unclear.
        m14_vef_signal = 0.0
        m01_vef_signal = 0.0
        if vev_depth is not None:
            for trade in (state.market_trades or {}).get('VELVETFRUIT_EXTRACT', []):
                qty = getattr(trade, 'quantity', 0)
                buyer_t = getattr(trade, 'buyer', '') or ''
                seller_t = getattr(trade, 'seller', '') or ''
                # M49 VEF: M49 is the M67-supplier (sells VEF to M67). Large M49 sells
                # signal active M67 demand → bullish. Two-tier scaling: small contribution
                # for any qty, larger for qty≥11 (avoids binary cliff overfit risk).
                _m49_s = 0.5 if qty < 11 else 2.0
                if seller_t == 'Mark 49':
                    m14_vef_signal += _m49_s * qty / 50.0
                elif buyer_t == 'Mark 49':
                    m14_vef_signal -= _m49_s * qty / 50.0
                if buyer_t == 'Mark 01':
                    m01_vef_signal += 1.0 * qty / 50.0
                elif seller_t == 'Mark 01':
                    m01_vef_signal -= 1.0 * qty / 50.0
        m14_vef_signal = max(-3.0, min(3.0, m14_vef_signal))
        m01_vef_signal = max(-3.0, min(3.0, m01_vef_signal))

        # ── HYDROGEL_PACK ─────────────────────────────────────────────────
        # M14 HG EMA bias — slower drift signal stacks with single-tick m14_hg_signal
        m14_hg_ema_bias = max(-3.0, min(3.0, 0.05 * m14_hg_ema))
        m38_hg_ema_bias = max(-3.0, min(3.0, -0.1 * m38_hg_ema))  # contrarian: dumb taker, opposite signal
        if "HYDROGEL_PACK" in state.order_depths:
            # Cross-product: VEF OBI as HG signal (negative scale = contrarian)
            vef_obi_hg_bias = max(-2.0, min(2.0, -1.0 * (_obi(vev_depth) if vev_depth is not None else 0.0)))
            orders = self._market_make(state, "HYDROGEL_PACK", m55_ema=0.0, m67_buying=False,
                                       delta_bias=hg_obi_shift + m14_hg_signal + m14_hg_ema_bias + m38_hg_ema_bias + vef_obi_hg_bias, tape_shift=hg_tape_shift)
            if orders:
                result["HYDROGEL_PACK"] = orders

        # ── VELVETFRUIT_EXTRACT ───────────────────────────────────────────
        # Cross-product: HG OBI as VEF signal (negative scale = contrarian)
        hg_obi_vef_bias = max(-2.0, min(2.0, -0.3 * (_obi(hg_depth) if hg_depth is not None else 0.0)))
        if vev_depth is not None:
            orders = self._market_make(state, "VELVETFRUIT_EXTRACT",
                                       m55_ema=m55_ema, m67_buying=m67_buying,
                                       delta_bias=vef_obi_shift + m22_vef_signal + m14_vef_signal + m01_vef_signal + hg_obi_vef_bias + vef_basis_shift)
            if orders:
                result["VELVETFRUIT_EXTRACT"] = orders

        # ── Options: Mark 22 formula-based fair + undercut passive sell ───
        # On days 4-5 (close to expiry), switch to close-out mode:
        # stop accumulating new shorts and aggressively buy back.
        option_close_mode = round_day >= 4
        for K in TRADE_STRIKES:
            sym = f"VEV_{K}"
            if sym not in state.order_depths:
                continue
            orders = self._trade_option(state, sym, K, S, T,
                                        m01_was_active=m01_active_last.get(sym, False),
                                        close_mode=option_close_mode,
                                        td=td)
            if orders:
                result[sym] = orders

        # ── Synthetic forwards (deep ITM calls ≈ intrinsic) ─────────────────
        for syn_k in SYN_FORWARD_STRIKES:
            _syn_shift = v4k_basis_shift if syn_k == 4000 else 0.0
            orders = self._trade_synthetic_forward(state, S, syn_k, fair_shift=_syn_shift)
            if orders:
                result[f"VEV_{syn_k}"] = orders

        # ── EWMA scalp on 5000/5100 (autocorr-gated mean reversion) ────────
        for K in EWMA_STRIKES:
            sym = f"VEV_{K}"
            if sym not in state.order_depths:
                continue
            depth_e = state.order_depths[sym]
            bb_e, ba_e = _best_bid_ask(depth_e)
            if bb_e is not None and ba_e is not None:
                hist = ewma_history.get(sym, [])
                hist.append((bb_e + ba_e) / 2.0)
                ewma_history[sym] = hist[-EWMA_HISTORY_LEN:]
            orders = self._trade_option_ewma(state, sym, ewma_history.get(sym, []))
            if orders:
                result[sym] = orders

        # ── Save state ────────────────────────────────────────────────────
        td["m55_ema"]    = m55_ema
        td["tape_bias"]  = tape_bias
        td["m01_active"] = m01_active_now
        td["m14_hg_ema"]  = m14_hg_ema
        td["basis_history"] = basis_history
        td["last_trade_v4k"] = last_trade_v4k
        td["last_trade_vef"] = last_trade_vef
        td["mark67_vef_ttl"] = mark67_vef_ttl
        td["m38_hg_ema"]  = m38_hg_ema
        td["ewma_history"] = ewma_history

        return result, 0, json.dumps(td)

    # ── Mark activity parser ──────────────────────────────────────────────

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
        close_mode: bool = False,
        td: dict = None,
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

        # ── Deep-wing tail bid + 3-tier exit (K >= 6000) ──────────────────
        # Asymmetric tail bet: pay $1 to lift the ask, hold for tail event.
        # Tier 1: trailing stop on 50% retrace from peak BS
        # Tier 2: round-end forcing in last 10-20% of day
        # Tier 3: patient offer at int(BS) + 1
        if K >= 6000:
            sigma_k = MARK22_SIGMA_BY_STRIKE.get(K, 0.245)
            fair_p_k = bs_call(S, K, T, sigma_k)

            # Track peak BS via td (persists across ticks)
            peak_bs = fair_p_k
            if td is not None:
                peaks = td.setdefault("opt_peaks", {})
                key = str(K)
                peak_bs = max(peaks.get(key, 0.0), fair_p_k)
                peaks[key] = peak_bs

            # ENTRY: bid at 1 (lift the ask) when we have buy_cap
            if buy_cap > 0:
                orders.append(Order(sym, 1, min(buy_cap, OPTION_PASSIVE_SIZE)))

            # EXIT logic — 3 tiers, first match wins
            if pos > 0 and sell_cap > 0:
                ts_in_day = state.timestamp % 1_000_000
                last_decile  = ts_in_day > 900_000   # last 10% of day
                last_quintile = ts_in_day > 800_000  # last 20% of day

                # Tier 1: trailing stop — peak retraced 50%, hit bid
                # Only fires if peak_bs > 5 (meaningful spike) AND bid >= 1.
                if peak_bs > 5.0 and fair_p_k < 0.5 * peak_bs and bb is not None and bb >= 1:
                    orders.append(Order(sym, bb, -min(sell_cap, pos)))
                    return orders

                # Tier 2a: last 10% of day — hit bid at any price >= 1
                if last_decile and bb is not None and bb >= 1:
                    orders.append(Order(sym, bb, -min(sell_cap, pos)))
                    return orders

                # Tier 2b: last 20% of day — drop premium, sell at int(BS)
                if last_quintile and fair_p_k > 1.0:
                    sell_px = max(1, int(fair_p_k))
                    orders.append(Order(sym, sell_px, -min(sell_cap, pos)))
                    return orders

                # Tier 3: patient default — offer at int(BS) + 1
                if fair_p_k > 1.0:
                    sell_px = int(fair_p_k) + 1
                    orders.append(Order(sym, sell_px, -min(sell_cap, pos)))

            return orders


        # Use Mark 22's measured per-strike sigma as fair value anchor.
        # More stable than a real-time smile fit and correctly reflects who
        # is actually setting the book (Mark 22 with consistent sigma ~0.24).
        sigma  = MARK22_SIGMA_BY_STRIKE.get(K, 0.245)
        fair_p = bs_call(S, K, T, sigma)

        buy_dev  = fair_p - ba   # positive → ask is below fair (cheap)
        sell_dev = bb - fair_p   # positive → bid is above fair (expensive)

        if close_mode:
            # Days 4-5: stop accumulating shorts, close existing positions.
            # Use the day-adjusted sigma (same as passive pricing) for fair value here
            # so our close bids are at realistic market prices, not the low σ=0.235 anchor.
            tte_from_T_cm = T * 365.0
            if ENABLE_DYNAMIC_SIGMA and td is not None:
                _sd_cm = td.get("sigma_dyn", {})
                sigma_p_cm = _sd_cm.get(str(K), None)
                if sigma_p_cm is None:
                    sigma_p_cm = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                                  + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T_cm))
            else:
                sigma_p_cm = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                              + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T_cm))
            fair_close = bs_call(S, K, T, sigma_p_cm)
            # Aggressive close: buy back if ask is at or below dynamic fair
            if pos < 0 and buy_cap > 0 and ba <= int(fair_close) + 1:
                close_qty = min(-depth.sell_orders[ba], buy_cap, OPTION_PASSIVE_SIZE)
                if close_qty > 0:
                    orders.append(Order(sym, ba, close_qty))
                    pos += close_qty; buy_cap -= close_qty
            # Passive close bid: 2 ticks below our fair to attract sellers
            if pos < 0 and buy_cap > 0 and bb is not None:
                close_bid = min(bb + 1, int(fair_close) - 2)
                if close_bid >= 1 and close_bid < ba:
                    orders.append(Order(sym, close_bid, min(buy_cap, OPTION_PASSIVE_SIZE)))
            return orders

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

        # Passive sell: dynamic sigma matches Mark 22's day-adjusted pricing
        # (base + 0.015/day as TTE decreases) so we're exactly 2 ticks below them.
        tte_from_T = T * 365.0
        # Online σ if available, else fallback to static + day-drift formula
        if ENABLE_DYNAMIC_SIGMA and td is not None:
            _sd = td.get("sigma_dyn", {})
            sigma_p = _sd.get(str(K), None)
            if sigma_p is None:
                sigma_p = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                           + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T))
        else:
            sigma_p = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                       + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T))
        fair_passive = bs_call(S, K, T, sigma_p)
        passive_ask = int(fair_passive) - MARK22_UNDERCUT_TICKS
        if sell_cap > 0 and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, passive_size)))
        # No passive bid — keeps position one-sided short, avoiding long accumulation.

        return orders

    # ── EWMA + autocorr option scalp (5000/5100) ─────────────────────────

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

        # Per-strike inventory skew: VEV_5000 uses negative skew (lean into position).
        # Time-of-day adaptive: stronger negative mid-day (peak EWMA edge), milder ends.
        # Found by sweep: tod=[-0.1, -0.5, -0.1] +$1,048 vs uniform -0.3.
        # TOD removed (Stage 2 EDA: rate is uniform within day)
        if sym == "VEV_5000":
            _ewma_skew = -0.3  # single value (avg of prior -0.1/-0.5)
        else:
            _ewma_skew = EWMA_INVENTORY_SKEW
        fair = ewma - (pos / limit) * _ewma_skew
        buy_cap = limit - pos
        sell_cap = limit + pos

        for ask_p in sorted(depth.sell_orders.keys()):
            if buy_cap <= 0:
                break
            if (fair - ask_p) >= dyn_thresh:
                qty = min(-depth.sell_orders[ask_p], buy_cap, EWMA_TAKE_CAP)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_cap -= qty
            else:
                break
        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            if sell_cap <= 0:
                break
            if (bid_p - fair) >= dyn_thresh:
                qty = min(depth.buy_orders[bid_p], sell_cap, EWMA_TAKE_CAP)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_cap -= qty
            else:
                break

        fair_int = int(round(fair))
        passive_bid = min(fair_int, ba - 1)
        passive_ask = max(fair_int + 1, bb + 1)
        if buy_cap > 0 and passive_bid > bb:
            orders.append(Order(sym, passive_bid, min(buy_cap, EWMA_PASSIVE_SIZE)))
        if sell_cap > 0 and passive_ask < ba:
            orders.append(Order(sym, passive_ask, -min(sell_cap, EWMA_PASSIVE_SIZE)))

        return orders

    # ── Synthetic forward (deep ITM calls) ───────────────────────────────

    def _trade_synthetic_forward(self, state: TradingState, S: float, strike: int = 4000, fair_shift: float = 0.0) -> List[Order]:
        sym   = f"VEV_{strike}"
        depth = state.order_depths.get(sym)
        if depth is None:
            return []
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        fair     = max(S - strike, 0.0) + fair_shift
        fair_int = int(round(fair))
        pos      = state.position.get(sym, 0)
        limit    = POSITION_LIMITS[sym]
        buy_cap  = limit - pos
        sell_cap = limit + pos
        orders: List[Order] = []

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

        # AT-bb/ba for VEV_4000 (mirrors HG: M14 vs M38 paired counterparties).
        # M14 sits at top of book; matching their level captures M38's flow without undercut tax. +$1,294.
        if strike == 4000:
            passive_bid = bb
            passive_ask = ba
        else:
            passive_bid = fair_int - SYN_PASSIVE_EDGE
            passive_ask = fair_int + SYN_PASSIVE_EDGE
        if buy_cap > 0 and passive_bid >= 1 and passive_bid <= ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, SYN_PASSIVE_SIZE)))
        if sell_cap > 0 and passive_ask <= ba and passive_ask >= bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, SYN_PASSIVE_SIZE)))

        return orders

    # ── Market making (HYDROGEL + VEF) ───────────────────────────────────

    def _market_make(
        self,
        state: TradingState,
        sym: str,
        m55_ema: float,
        m67_buying: bool,
        delta_bias: float = 0.0,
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
            mark_bias = tape_shift + delta_bias
        else:
            fair_raw  = VEF_ANCHOR_WEIGHT * VEF_FAIR + (1 - VEF_ANCHOR_WEIGHT) * wall
            # Strategy 4: Mark 55 EMA shifts fair in direction of their net flow
            mark_bias = m55_ema * MARK55_BIAS_SCALE
            # Strategy 5: Mark 67 buying → lean bullish by extra fixed amount
            if m67_buying:
                mark_bias += MARK67_BIAS
            # Delta hedge: lean bullish when we're net short options
            mark_bias += delta_bias
            # Tape signal for VEF (if enabled)
            mark_bias += tape_shift

        # Asymmetric HG skew: stronger skew when short (back off short faster, +$360).
        # When long, normal skew encourages mean-reversion to anchor.
        if sym == "VELVETFRUIT_EXTRACT":
            # TOD removed (Stage 2 EDA: rate is uniform within day)
            skew_to_use = -0.4  # single value (avg of prior -0.3/-0.5)
        else:
            skew_to_use = MM_INVENTORY_SKEW if pos > 0 else MM_INVENTORY_SKEW_SHORT
        fair = fair_raw + mark_bias - (pos / limit) * skew_to_use

        pos_start = pos
        buy_used  = 0
        sell_used = 0

        # Aggressive takes — HG capped at HG_TAKE_CAP per tick to bound short-window
        # accumulation. In short scoring windows (~1k ticks) the algo otherwise hits
        # max-short during drift before mean-reversion completes; cap=15 hedges that
        # at -$3k full-day cost, +$0.4k 1k-tick gain.
        hg_cap_remaining = HG_TAKE_CAP if sym == "HYDROGEL_PACK" else None
        for ask_p in sorted(depth.sell_orders.keys()):
            room = limit - pos_start - buy_used
            if room <= 0:
                break
            if ask_p < fair - 1:
                qty = min(-depth.sell_orders[ask_p], room)
                if hg_cap_remaining is not None:
                    qty = min(qty, hg_cap_remaining)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_used += qty
                    if hg_cap_remaining is not None:
                        hg_cap_remaining -= qty
                        if hg_cap_remaining <= 0:
                            break

        hg_cap_remaining = HG_TAKE_CAP if sym == "HYDROGEL_PACK" else None
        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            room = limit + pos_start - sell_used
            if room <= 0:
                break
            if bid_p > fair + 1:
                qty = min(depth.buy_orders[bid_p], room)
                if hg_cap_remaining is not None:
                    qty = min(qty, hg_cap_remaining)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_used += qty
                    if hg_cap_remaining is not None:
                        hg_cap_remaining -= qty
                        if hg_cap_remaining <= 0:
                            break

        buy_cap  = limit - pos_start - buy_used
        sell_cap = limit + pos_start - sell_used
        fair_int = int(round(fair))

        offset = VEF_PASSIVE_OFFSET if sym == "VELVETFRUIT_EXTRACT" else 1
        # HG: match M14's level (bb/ba) instead of bb+1/ba-1. M14 is the smart MM in HG;
        # quoting AT M14 gives us competitive priority for M38's flow without paying the
        # 1-tick "undercut tax". Found by sweep: +$1,339.
        _hg_at_top = (sym == "HYDROGEL_PACK")
        if buy_cap > 0:
            if _hg_at_top:
                passive_b = min(bb, fair_int - offset)
            else:
                passive_b = min(bb + 1, fair_int - offset)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, MM_PASSIVE_SIZE)))

        if sell_cap > 0:
            if _hg_at_top:
                passive_a = max(ba, fair_int + offset)
            else:
                passive_a = max(ba - 1, fair_int + offset)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, MM_PASSIVE_SIZE)))

        return orders