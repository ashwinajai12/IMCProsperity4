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

# HYDROGEL aggressive takes profiling (live 393781): aggressive averaged
# −$15.92/share over 100 ticks but full-day MTM net is positive due to
# completed reversions. Tested gating by surface-tight: backtest -23k.
# Tested disabling entirely: backtest -90k. Conclusion: HYDROGEL takes are
# NET POSITIVE in expectation but high variance — leave them on.
HYDROGEL_TAKES_ENABLED = True
HYDROGEL_TAKES_GATED_BY_SURFACE = False

# EWMA / autocorr config for option trading
EWMA_HISTORY_LEN     = 60     # number of recent mids kept per symbol
EWMA_ALPHA           = 0.15   # EWMA weight on newest observation
AUTOCORR_WINDOW      = 30     # lookback for lag-1 autocorr test
AUTOCORR_GATE        = -0.05  # strike must have autocorr below this to trade
MIN_HISTORY_TO_TRADE = 20     # require at least this many observations
EWMA_TAKE_SIGMA_MULT = 0.25   # take threshold = SIGMA_MULT * rolling_std(history)
EWMA_TAKE_MIN_THRESH = 1.0    # floor on dynamic threshold (binds in normal vol; MULT scales up during spikes)

# Lagged EWMA: when True, compute EWMA fair on history[:-1] (excluding current
# tick). Hypothesis: current-tick inclusion dampens the deviation signal because
# the fair partially tracks the price we're evaluating against.
# Sweep results (2026-04-26):
#   - All strikes lagged:    -$9,075 vs baseline ($225,207). ATM strikes (5100,
#     5200) lost combined $6.9k — damping was protective vs noisy mids.
#   - K=5000 only lagged:    +$322 net vs baseline ($234,604). D1+D2 gained
#     +$1.9k but D0 (calm) lost -$1.6k. Drift-favored signal but D0 cost makes
#     the net win below noise threshold.
# Decision: keep OFF. Infrastructure preserved for re-enabling with a regime
# switch if drift becomes the dominant pattern.
ENABLE_LAGGED_EWMA = False
LAGGED_EWMA_STRIKES = (5000,)  # only used when ENABLE_LAGGED_EWMA = True

# Autocorr gate scope: when True, the autocorr gate only blocks aggressive
# takes — passive quotes still post even on strikes failing the mean-revert
# test.
# Result (2026-04-26): +$2 vs baseline ($234,284 vs $234,282). The autocorr-
# failed strikes (5300+) trade so rarely that loosening the gate has no real
# effect. No harm but no benefit; keeping OFF for simplicity.
ENABLE_AUTOCORR_PASSIVE = False

# ATM-spread gate — DISABLED. Backtest said -14k (211 vs 226), live confirmed -580
# (2.5k vs 3.1k). Lesson: community comment was about THEIR event-detection signal,
# not our continuous autocorr-MR strategy. Gating a continuous strategy throws away
# too many small wins. See discussion in chat for full analysis.
ENABLE_ATM_SPREAD_GATE = False
ATM_SPREAD_MAX         = 2
ATM_GATED_STRIKES      = (5000, 5100, 5200)

# Gap-reversal signal — DISABLED. Statistical analysis showed 69.5% reversal
# probability on VEV_5000 with surface-tight gate, but backtest implementation
# lost -28k. Reason: probability ≠ magnitude. Mean reversal is ~1-2 ticks but
# crossing VEV_5000's 6-wide spread costs ~3 ticks. Net negative per trade.
# Could be made tradeable by either (a) passive entry instead of aggressive,
# (b) larger sigma threshold to filter bigger gaps, or (c) longer hold horizon.
ENABLE_GAP_REVERSAL    = False
GAP_STD_WINDOW         = 50
GAP_SIGMA_THRESHOLD    = 2.0
GAP_TRADE_SIZE         = 20
GAP_GATED_STRIKES      = (5000, 5100, 5200)

# Premium-deviation aggressive takes — DISABLED. Best backtest was σ=3.0 at
# 227,467 (vs 228,307 baseline = -840). Same root cause as earlier premium-MR
# test: signal exists statistically (premium reverts) but trading via aggressive
# option takes loses to S-exposure (intrinsic loss > premium reversion gain).
# Would need delta hedging to realize the edge — and our hedge tests all hurt.
ENABLE_PREMIUM_TAKES = False
PREMIUM_TRADE_STRIKES = (5100, 5200, 5300, 5400)
PREMIUM_EWMA_ALPHA   = 0.01     # slow — tracks daily decay
PREMIUM_SIGMA_MULT   = 2.0
PREMIUM_TRADE_SIZE   = 40
PREMIUM_STD = {5100: 2.4, 5200: 5.9, 5300: 7.1, 5400: 3.0}
PREMIUM_MIN_HISTORY  = 30  # capped by EWMA_HISTORY_LEN=60; require half of that

# Option aggregate-level overlay — tested but disabled.
# Sweep of LEVEL_SCALE ∈ [0.0, 0.5] on 3-day backtest showed no monotonic signal:
# best +$747 at 0.15, worst −$3,407 at 0.5. Random walk around baseline — no real alpha.
# Left as flag-disabled; re-test if we ever get more data.
ENABLE_LEVEL_OVERLAY = False
LEVEL_ALPHA          = 0.05
LEVEL_SCALE          = 0.15

# Smile-relative bias on option scalp — DISABLED. Re-fits a degree-2 polynomial
# in log-moneyness (m = ln(S/K)) to current IVs across SMILE_STRIKES every tick,
# then biases each strike's fair by (market_iv − smile_iv) × vega × scale.
# Sweep of SMILE_BIAS_SCALE ∈ [0.05, 1.0] showed random walk around baseline
# at small scales, monotonic loss at larger scales:
#   0.05 → -$20    0.10 → -$490   0.15 → +$190 (noise)  0.20 → -$499
#   0.30 → -$2,215  0.50 → -$3,804  1.00 → -$7,520
# Same pattern as the (also disabled) LEVEL_OVERLAY: residual cross-IV signal
# exists but the spread cost on options eats the edge. Per-strike EWMA already
# captures the cross-section signal implicitly via co-movement of option prices.
ENABLE_SMILE_BIAS = False
SMILE_BIAS_SCALE  = 0.15  # marker for the (unusable) sweet spot

# VELVETFRUIT_EXTRACT mean-reversion (large-window OU exploit; replaces MM on this product)
# WIN=3000 = 10× half-life: stable mean that still tracks the slow macro drift.
VEV_MR_WINDOW = 3000
VEV_MR_ENTRY  = 2.0
VEV_MR_EXIT   = 0.5
VEV_MR_SIZE   = 30

# VEV_4000 synthetic-forward arbitrage
SYN_FORWARD_STRIKE = 4000
SYN_TAKE_THRESHOLD = 0.5   # ba below fair (or bb above fair) by this much → take
SYN_PASSIVE_EDGE   = 9
SYN_PASSIVE_SIZE   = 40    # base passive quote size per side
SYN_TAKE_SIZE      = 80    # cap on aggressive take size per side per tick

# Order book imbalance signal — biases fair toward direction of book pressure.
# Day 2 historical correlations of imbalance with NEXT-tick mid change:
#   VEV_4000:   +0.481  (highest — strongest signal)
#   HYDROGEL:   +0.300
#   VELVETFRUIT: +0.280
#   VEV options: +0.20 to +0.32
# imbalance ∈ [-1, +1]; fair_adjustment = SCALE × imbalance.
ENABLE_IMBALANCE_BIAS = True
IMBALANCE_SHIFT_SCALE = 1.0   # peak from backtest sweep (+2,321 at 1.0; degrades beyond 1.5)

# OBI bias on EWMA option scalp. Ridge regression (2026-04-25) showed own_obi
# has positive coefficient on every strike, but uniform sweep showed it HURTS
# on ATM strikes (5100-5300) where EWMA + autocorr gate already implicitly
# captures the same signal — adding explicit OBI bias double-counts and
# overshoots into momentum. On VEV_5000 (deep ITM) the EWMA scalp is weak
# (option behaves more like delta-1) so OBI adds genuinely additive signal.
# Apply only to strikes in OPTION_OBI_STRIKES.
OPTION_IMBALANCE_SCALE = 1.5  # peak from sweep; dominates baseline on all 3 days (+$2,320 total, D0+152 D1+1,044 D2+1,124)
OPTION_OBI_STRIKES = (5000,)  # apply OBI bias only on these strikes

# VEV-OBI delta bias on the option chain: convert the underlying's book OBI
# (which predicts next-tick VEV move with R²≈0.08, beta≈+0.80) into per-strike
# fair-value bias scaled by each option's BS delta:
#   fair_K += delta(K) × VEV_OBI × VEV_OBI_DELTA_SCALE
# Sweep results (2026-04-26):
#   scale=0.0  $234,282 (baseline)
#   scale=0.1  $234,868 (+$586 noise — non-monotonic shape)
#   scale=0.2  $231,202 (-$3,080)
#   scale=0.3  $230,637 (-$3,645)
#   scale=0.4  $232,031 (-$2,251)
#   scale=0.6  $229,807 (-$4,475)
#   scale=1.0  $229,694 (-$4,588)
#   scale=1.5  $225,491 (-$8,791)
# Decision: keep OFF. Likely cause: per-strike EWMA already absorbs OBI-induced
# directional info indirectly (option mids move with VEV → EWMA tracks it).
# Explicit delta-propagation double-counts. Non-monotonic shape confirms no
# real signal — pure noise.
ENABLE_VEV_OBI_BIAS = False
VEV_OBI_DELTA_SCALE = 0.0
VEV_OBI_REF_VOL     = 0.20  # reference IV for delta computation (R3 ATM IV ≈ 0.2-0.3)

# Spread-regime detection on HYDROGEL.
# Bot signature analysis (2026-04-26): 92.7% of ticks have spread = 16; 96.7%
# have offset = 8 from mid both sides. The default wide-spread (≥16) is the
# uninformed bot regime. Narrow-spread ticks (≤9, only 3.3% of all ticks) show:
#   - |ret| at h=1 = 4.07 vs 1.58 wide  (~2.5x higher volatility)
#   - signed ret at h=1 = +0.29 vs -0.01 wide  (directional bias UP)
# Sweep results:
#   Variant A (suppress passive size in narrow): no win — backtest unchanged
#     down to size=15, marginal loss at 0/5. Position-based cap usually
#     dominates the size cap, so suppression rarely binds.
#   Variant B (fair bias UP in narrow): SMOOTH PEAK at bias=1.0:
#     bias=0.0  $234,282 (baseline)
#     bias=0.3  $234,958 (+$676)
#     bias=0.5  $235,118 (+$836)
#     bias=1.0  $236,596 (+$2,314) ← peak
#     bias=2.0  $236,532 (+$2,250)
#     bias=3.0  $235,113 (+$831)
# Decision: ENABLE with bias=1.0, size=30 (no suppression).
HYDROGEL_NARROW_SPREAD_THRESHOLD = 9
HYDROGEL_NARROW_PASSIVE_SIZE     = 30
HYDROGEL_NARROW_FAIR_BIAS        = 1.0
ENABLE_NARROW_SPREAD_LOGIC       = True

# HYDROGEL rolling-mean anchor: replace the static HYDROGEL_FAIR=10000 with a
# streaming long-EWMA of HYDROGEL mid. Stored as O(1) state (one float for
# mean) instead of full history (would be ~80KB for 10k-window). Hypothesis:
# if the structural mean drifts (e.g. live shifts from 10000 → 9950), a
# rolling anchor adapts; the static anchor would mislead. Memory note: short-
# window rolling means failed historically — drift events tug the mean down,
# triggering even more buying. Very long windows (10000+) should be immune
# because single 100-tick drift events barely move them.
# α = 1/N approximates an N-tick rolling window (half-life ≈ 0.69 × N).
ENABLE_HYDROGEL_ROLLING_ANCHOR = False
HYDROGEL_ANCHOR_ALPHA          = 0.0001  # ≈10000-tick window

# Same regime detection on VEV (underlying). Default spread = 5, narrow ≤ 3.
# Narrow ticks (7.3% of total) show same +0.29 signed-ret-at-h=1 pattern but
# MR-style trading doesn't capture it.
# Sweep: bias=0.0/0.1/0.2/0.3/0.5/0.8/1.0/1.5/2.0 → -$0/-$5/-$33/-$45/-$403/-$436
# Monotonic loss. Why: VEV MR uses z-score with σ≈5, so 0.3 bias = 0.06 z-units,
# far below the 2.0 entry threshold. Directional info is too small to move MR
# decisions (which are large-scale oscillation entries, not short-term scalps).
ENABLE_VEV_NARROW_LOGIC      = False
VEV_NARROW_SPREAD_THRESHOLD  = 3
VEV_NARROW_MID_BIAS          = 0.3

# End-of-Round inventory bias. The instructions say positions are liquidated against
# a "hidden fair value" at end of round. For HYDROGEL, the structural mean is 10,000.
# In the last EOR_TS_THRESHOLD ticks of the last day, we override the anchor to 1.0
# (pure 10,000 prior) and zero the inventory skew so we naturally accumulate into
# whichever side the price level points toward — long if wall<10000, short if wall>10000.
# Liquidation at hidden fair pays the convergence.
# Day counting works via traderData: timestamp reset (current < previous) → new day.
# A 100k-tick submission test (single day starting at ts=0) sees day_count=0 and never
# triggers EOR. The full IMC submission spans 3 days continuously and DOES trigger.
ENABLE_EOR_BIAS                = True
EOR_DAY_INDEX                  = 0        # fire every day end (prosperity3bt sims days independently)
EOR_TS_THRESHOLD               = 990_000  # last 1% of each day (skew-only override)
HYDROGEL_EOR_ANCHOR_WEIGHT     = 0.4      # same as normal — anchor unchanged
HYDROGEL_EOR_INVENTORY_SKEW    = 0.0      # don't fight inventory accumulation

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


def _bs_delta(S: float, K: float, T: float, sigma: float) -> float:
    """Black-Scholes call delta = N(d1). Used to scale underlying directional
    signals (e.g. VEV-OBI) into per-strike option fair-value adjustments."""
    if S <= 0 or K <= 0:
        return 0.0
    if T <= 1e-9 or sigma <= 1e-9:
        return 1.0 if S > K else 0.0
    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / (sigma * sqrt_T)
    return _N(d1)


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


def _imbalance(depth: OrderDepth) -> float:
    """Order book imbalance ∈ [-1, +1] using best-level volumes.
    Positive = more buy pressure (predicts up moves)."""
    if not depth.buy_orders or not depth.sell_orders:
        return 0.0
    bb = max(depth.buy_orders)
    ba = min(depth.sell_orders)
    bv = depth.buy_orders[bb]
    av = abs(depth.sell_orders[ba])
    total = bv + av
    if total == 0:
        return 0.0
    return (bv - av) / total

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

        # ── Day counter (for end-of-round detection) ──────────────────────
        # Two timing models seen in IMC: (a) prosperity3bt backtester uses
        # CONTINUOUS timestamps 0 → 3M across days, (b) submission tests show
        # per-day reset (ts 0 → 100k). To handle both, derive day from BOTH
        # signals and take the max.
        prev_ts = state_obj.get("prev_ts", -1)
        day_count = state_obj.get("day_count", 0)
        if prev_ts >= 0 and state.timestamp < prev_ts:
            day_count += 1                                   # reset model
        day_count = max(day_count, state.timestamp // 1_000_000)  # continuous model
        state_obj["day_count"] = day_count
        state_obj["prev_ts"] = state.timestamp

        # EOR fires only on the last day of the round, in its final 5%.
        in_day_ts = state.timestamp % 1_000_000
        in_eor = (
            ENABLE_EOR_BIAS
            and day_count >= EOR_DAY_INDEX
            and in_day_ts >= EOR_TS_THRESHOLD
        )

        # ── Update history with current mids ──────────────────────────────
        # VELVETFRUIT_EXTRACT keeps a longer history (VEV_MR_WINDOW) for the MR strategy;
        # all other symbols keep EWMA_HISTORY_LEN.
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

        # Smile fit (re-fit each tick across SMILE_STRIKES). None if not enabled
        # or if too few strikes have valid IVs to fit a quadratic.
        smile = self._fit_smile(state, S, T) if ENABLE_SMILE_BIAS else None

        # VEV-OBI: book imbalance on the underlying. Predicts next-tick VEV move
        # with R²≈0.08 (Day 0,1,2). Propagated to options via BS delta below.
        vev_obi = _imbalance(vev_depth) if (vev_depth is not None and ENABLE_VEV_OBI_BIAS) else 0.0

        # ── HYDROGEL_PACK ─────────────────────────────────────────────────
        if "HYDROGEL_PACK" in state.order_depths:
            orders = self._market_make(state, "HYDROGEL_PACK", in_eor=in_eor)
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

        # ── Surface-tight detection (used by multiple modules) ──────────
        # 5200 and 5300 spreads both ≤ 2 = informed regime. This signal gates
        # both VELVETFRUIT MR entries (already wired in _trade_vev_mr) and the
        # gap-reversal signal on 5000/5100/5200 below.
        atm_gate = True
        surface_tight = False
        d5200 = state.order_depths.get("VEV_5200")
        d5300 = state.order_depths.get("VEV_5300")
        if d5200 and d5300:
            bb52, ba52 = _best_bid_ask(d5200)
            bb53, ba53 = _best_bid_ask(d5300)
            if bb52 is not None and ba52 is not None and bb53 is not None and ba53 is not None:
                if (ba52 - bb52) <= ATM_SPREAD_MAX and (ba53 - bb53) <= ATM_SPREAD_MAX:
                    surface_tight = True
        if ENABLE_ATM_SPREAD_GATE:
            atm_gate = surface_tight

        # ── Options scalping ─────────────────────────────────────────────
        for K in TRADE_STRIKES:
            sym = f"VEV_{K}"
            if sym not in state.order_depths:
                continue
            take_enabled = atm_gate if K in ATM_GATED_STRIKES else True
            orders = self._trade_option_ewma(
                state, sym, history.get(sym, []),
                K=K, S=S, T=T,
                level_dev=level_dev, level_ewma=level_ewma_for_vega,
                take_enabled=take_enabled,
                smile=smile,
                vev_obi=vev_obi,
            )
            if orders:
                result[sym] = orders

        # ── Gap-reversal signal (5000/5100/5200 only) ────────────────────
        if ENABLE_GAP_REVERSAL:
            for K in GAP_GATED_STRIKES:
                sym = f"VEV_{K}"
                if sym not in state.order_depths:
                    continue
                gap_orders = self._trade_option_gap(
                    state, sym, K, history.get(sym, []), surface_tight,
                )
                if gap_orders:
                    result.setdefault(sym, []).extend(gap_orders)

        # ── Premium-deviation aggressive takes ──────────────────────────
        # fair = intrinsic + avg_premium. Trade big deviations only.
        if ENABLE_PREMIUM_TAKES and surface_tight:
            S_hist = history.get("VELVETFRUIT_EXTRACT", [])
            premium_ewmas = state_obj.get("premium_ewma", {})
            for K in PREMIUM_TRADE_STRIKES:
                sym = f"VEV_{K}"
                if sym not in state.order_depths:
                    continue
                v_hist = history.get(sym, [])
                # Compute current premium and update EWMA
                n_joint = min(len(v_hist), len(S_hist))
                if n_joint < PREMIUM_MIN_HISTORY:
                    continue
                current_intrinsic = max(S - K, 0.0)
                current_premium = v_hist[-1] - current_intrinsic
                # Rolling EWMA of premium
                ewma = premium_ewmas.get(str(K))
                if ewma is None:
                    # Initialize from recent history
                    init_premiums = [v_hist[-n_joint+i] - max(S_hist[-n_joint+i] - K, 0)
                                      for i in range(n_joint)]
                    ewma = sum(init_premiums) / len(init_premiums)
                ewma = PREMIUM_EWMA_ALPHA * current_premium + (1 - PREMIUM_EWMA_ALPHA) * ewma
                premium_ewmas[str(K)] = ewma
                # Compute deviation
                dev = current_premium - ewma
                std = PREMIUM_STD.get(K, 5.0)
                threshold = PREMIUM_SIGMA_MULT * std
                if abs(dev) < threshold:
                    continue
                # Take aggressively against the deviation
                depth = state.order_depths[sym]
                bb, ba = _best_bid_ask(depth)
                if bb is None or ba is None:
                    continue
                pos = state.position.get(sym, 0)
                limit = POSITION_LIMITS[sym]
                if dev < -threshold and pos < limit:
                    # Premium below avg → option is cheap → BUY
                    qty = min(PREMIUM_TRADE_SIZE, -depth.sell_orders[ba], limit - pos)
                    if qty > 0:
                        result.setdefault(sym, []).append(Order(sym, ba, qty))
                elif dev > threshold and pos > -limit:
                    # Premium above avg → option is rich → SELL
                    qty = min(PREMIUM_TRADE_SIZE, depth.buy_orders[bb], limit + pos)
                    if qty > 0:
                        result.setdefault(sym, []).append(Order(sym, bb, -qty))
            state_obj["premium_ewma"] = premium_ewmas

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
        take_enabled: bool = True,
        smile: Optional[Tuple[float, float, float]] = None,
        vev_obi: float = 0.0,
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

        # EWMA fair value. Optionally lag by one tick (exclude current mid) on
        # strikes where the sharper signal helps; ATM strikes lose because their
        # mids are noisier and the dampening protected against adverse fills.
        use_lagged = ENABLE_LAGGED_EWMA and K in LAGGED_EWMA_STRIKES and len(history) >= 2
        ewma_input = history[:-1] if use_lagged else history
        ewma = ewma_input[0]
        for x in ewma_input[1:]:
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
        autocorr_pass = autocorr < AUTOCORR_GATE
        if not autocorr_pass and not ENABLE_AUTOCORR_PASSIVE:
            return orders  # not mean-reverting enough — skip this strike entirely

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

        # OBI bias on options — gated to specific strikes (deep ITM only).
        # Avoids double-counting with EWMA + autocorr gate on ATM strikes.
        if ENABLE_IMBALANCE_BIAS and K in OPTION_OBI_STRIKES:
            fair += OPTION_IMBALANCE_SCALE * _imbalance(depth)

        # VEV-OBI delta bias: propagate underlying book imbalance to this option
        # via BS delta. One signal, chain-wide. Strong on ATM/near-ATM (delta in
        # 0.4-0.7 range); muted on deep OTM (small delta).
        if ENABLE_VEV_OBI_BIAS and S > 0 and T > 0 and vev_obi != 0.0:
            d_K = _bs_delta(S, K, T, VEV_OBI_REF_VOL)
            fair += d_K * vev_obi * VEV_OBI_DELTA_SCALE

        # Smile-relative bias: if market_iv at this K is above the smile-fitted
        # IV, the option is "rich" relative to its peers — bias fair DOWN. This
        # is per-strike relative-value (cross-section), distinct from the
        # aggregate-level overlay (time-series mean reversion of overall IV).
        if ENABLE_SMILE_BIAS and smile is not None and S > 0 and T > 0:
            mid_now = (bb + ba) / 2.0
            market_iv = implied_vol(mid_now, S, K, T)
            if market_iv is not None:
                m_log = math.log(S / K)
                smile_iv = _polyval2(smile, m_log)
                residual_iv = market_iv - smile_iv  # +ve → rich vs smile
                vega_at_smile = _bs_vega(S, K, T, max(smile_iv, 0.01))
                fair -= residual_iv * vega_at_smile * SMILE_BIAS_SCALE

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

        # Aggressive takes when market crosses fair by >= dyn_thresh.
        # take_enabled=False (set by ATM-spread gate for lower strikes) skips these
        # while leaving passive quotes intact — gate filters conviction trades only.
        # Also blocked when autocorr fails (regardless of ENABLE_AUTOCORR_PASSIVE).
        takes_allowed = take_enabled and autocorr_pass
        if takes_allowed and buy_cap > 0 and buy_dev >= dyn_thresh:
            qty = min(-depth.sell_orders[ba], buy_cap, OPTION_TAKE_CAP)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                buy_cap -= qty

        if takes_allowed and sell_cap > 0 and sell_dev >= dyn_thresh:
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
        # Narrow-spread regime → subtract bias from mid so z is more negative,
        # biasing entries toward LONG and away from SHORT (narrow → up).
        if ENABLE_VEV_NARROW_LOGIC and (ba - bb) <= VEV_NARROW_SPREAD_THRESHOLD:
            mid -= VEV_NARROW_MID_BIAS
        z = (mid - mu) / sigma

        pos   = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        # Surface-tightness gate for ENTRIES only (informed-flow signal).
        # When VEV_5200 and VEV_5300 spreads are both ≤ 2, an informed bot can
        # hedge into a tight surface — so flow is real and z-score has edge.
        # When either spread is wider, VEV moves are mostly noise → skip entries.
        # Exits are NOT gated — always close on z-revert to avoid holding losing
        # positions through wide-spread periods.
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

    # ── Gap-reversal signal (option strikes 5000/5100/5200) ───────────────

    def _trade_option_gap(
        self,
        state: TradingState,
        sym: str,
        K: int,
        history: List[float],
        surface_tight: bool,
    ) -> List[Order]:
        """Detect single-tick mid gaps > GAP_SIGMA_THRESHOLD × σ. With surface
        gate, these reverse 55-70% of the time on lower strikes — analogous to
        VELVETFRUIT MR but on a 1-tick horizon.

        Trade contrarian to the gap direction at the next tick.
        """
        if K not in GAP_GATED_STRIKES:
            return []
        if not surface_tight:
            return []
        if len(history) < GAP_STD_WINDOW + 2:
            return []

        rets = [history[i+1] - history[i] for i in range(len(history) - 1)]
        last_ret = rets[-1]

        # Rolling std on previous returns (excluding the gap itself)
        prev_rets = rets[-(GAP_STD_WINDOW + 1):-1]
        if len(prev_rets) < 10:
            return []
        mean_r = sum(prev_rets) / len(prev_rets)
        var_r = sum((r - mean_r) ** 2 for r in prev_rets) / len(prev_rets)
        std_r = var_r ** 0.5
        if std_r < 1e-6:
            return []

        if abs(last_ret) <= GAP_SIGMA_THRESHOLD * std_r:
            return []

        depth = state.order_depths[sym]
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        if last_ret > 0:
            # mid went up → expect reversal down → SELL
            if pos > -limit:
                qty = min(GAP_TRADE_SIZE, depth.buy_orders[bb], limit + pos)
                if qty > 0:
                    orders.append(Order(sym, bb, -qty))
        else:
            # mid went down → expect reversal up → BUY
            if pos < limit:
                qty = min(GAP_TRADE_SIZE, -depth.sell_orders[ba], limit - pos)
                if qty > 0:
                    orders.append(Order(sym, ba, qty))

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

        # Imbalance bias: shift fair toward direction of book pressure (predicts
        # next-tick mid moves; corr = +0.481 on Day 2 — strongest signal).
        if ENABLE_IMBALANCE_BIAS:
            fair += IMBALANCE_SHIFT_SCALE * _imbalance(depth)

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

    def _market_make(self, state: TradingState, sym: str, in_eor: bool = False) -> List[Order]:
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        wall = _wall_mid(depth) or (bb + ba) / 2.0

        # HYDROGEL soft-anchors toward 10000 but follows the market when it drifts.
        # End-of-round override: pure 10,000 anchor (weight=1.0) so we lean toward
        # whichever side liquidation will pay out.
        if sym == "HYDROGEL_PACK":
            anchor_w = HYDROGEL_EOR_ANCHOR_WEIGHT if in_eor else HYDROGEL_ANCHOR_WEIGHT
            fair_raw = anchor_w * HYDROGEL_FAIR + (1 - anchor_w) * wall
        else:
            fair_raw = wall

        # Inventory skew: shift fair against current position so longs want to sell
        # and shorts want to buy. HYDROGEL uses a stronger skew to back off faster
        # during price drift events (live data showed −76 tick drift overrunning
        # the small default skew). End-of-round: zero skew so we keep inventory.
        if sym == "HYDROGEL_PACK":
            skew = HYDROGEL_EOR_INVENTORY_SKEW if in_eor else HYDROGEL_INVENTORY_SKEW
        else:
            skew = MM_INVENTORY_SKEW
        fair = fair_raw - (pos / limit) * skew

        # Imbalance bias: shift fair toward direction of book pressure.
        # Day 2 corr with next-tick mid: HYDROGEL +0.30, VELVETFRUIT +0.28.
        if ENABLE_IMBALANCE_BIAS:
            fair += IMBALANCE_SHIFT_SCALE * _imbalance(depth)

        # Narrow-spread regime detection (HYDROGEL only).
        # Default spread = 16 (bot regime). Spread ≤ NARROW_THRESHOLD = informed
        # regime: 2.5x volatility AND +0.29 directional bias UP at h=1.
        narrow_spread = (
            ENABLE_NARROW_SPREAD_LOGIC
            and sym == "HYDROGEL_PACK"
            and (ba - bb) <= HYDROGEL_NARROW_SPREAD_THRESHOLD
        )
        if narrow_spread:
            fair += HYDROGEL_NARROW_FAIR_BIAS

        pos_start = pos
        buy_used = 0
        sell_used = 0

        # ── Aggressive takes ──────────────────────────────────────────────
        # HYDROGEL aggressive takes have shown adverse selection: live trade
        # profile shows −$15.92/share over 100 ticks vs +$16.56/share for passive.
        # Two gates: HYDROGEL_TAKES_ENABLED kills takes entirely; the surface
        # gate skips takes when ATM market is wide (informed flow absent).
        takes_enabled = True
        if sym == "HYDROGEL_PACK":
            if not HYDROGEL_TAKES_ENABLED:
                takes_enabled = False
            elif HYDROGEL_TAKES_GATED_BY_SURFACE:
                # Check 5200 and 5300 spread — same gate as VELVETFRUIT MR entries.
                d52 = state.order_depths.get('VEV_5200')
                d53 = state.order_depths.get('VEV_5300')
                surface_tight = False
                if d52 is not None and d53 is not None:
                    b52, a52 = _best_bid_ask(d52)
                    b53, a53 = _best_bid_ask(d53)
                    if (b52 is not None and a52 is not None
                        and b53 is not None and a53 is not None):
                        surface_tight = (a52 - b52 <= 2) and (a53 - b53 <= 2)
                takes_enabled = surface_tight

        if takes_enabled:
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

        # Passive size override in narrow-spread (informed) regime
        passive_size = HYDROGEL_NARROW_PASSIVE_SIZE if narrow_spread else MM_PASSIVE_SIZE

        if buy_cap > 0 and passive_size > 0:
            passive_b = min(bb + 1, fair_int - 1)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, passive_size)))

        if sell_cap > 0 and passive_size > 0:
            passive_a = max(ba - 1, fair_int + 1)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, passive_size)))

        return orders