"""
Round 3 Algorithm — HYDROGEL-ONLY VARIANT (for isolated live PnL measurement).

Trades only HYDROGEL_PACK. All other products (VELVETFRUIT_EXTRACT, VEV_*) are
no-ops. Live PnL on this submission == Hydrogel PnL.

Adds dynamic anchor weight on Hydrogel via DYNAMIC_ANCHOR_VARIANT:
    "STATIC": fixed 0.4  (matches 383721_tuned.py baseline; sanity check)
    "E1":     0.4 + 0.4 × |pos|/limit         (smooth ramp, max 0.8 at limit)
    "E3":     E1 ramp, but only when position and price misalign for revert
              (long AND below 10000, or short AND above 10000)
    "C":      Asymmetric by price level — HYDROGEL_ANCHOR_BELOW when wall_mid
              < 10000, HYDROGEL_ANCHOR_ABOVE when wall_mid >= 10000.
              Hypothesis: drops mostly revert by EOD, so lean MORE on anchor
              when below mean. Above mean = leave at baseline.
    "CT":     Tiered C — apply BELOW boost only in shallow dips (wall in
              [10000-DEEP_DRIFT_TICKS, 10000)). When wall drops further,
              fall back to baseline (0.4) to avoid stacking inventory into
              deep drifts. Driven by live observation in 431987.log: peak
              of +$6.5k was wiped by an 85-tick drift drawdown.

Backtest results (3 days, vs STATIC = $150,767 baseline):
    E1:           $123,287 (-$27,480) — buy-take pathology when long-and-below
    E3:           $133,875 (-$16,892) — same pathology, less frequent
    C 0.5/0.3:    $139,252 (-$11,515) — below=0.5 fine, above=0.3 hurts
    C 0.45/0.4:   $153,515 (+$2,748)
    C 0.50/0.4:   $152,846 (+$2,079)  ← chosen for live (mid-plateau)
    C 0.55/0.4:   $151,843 (+$1,076)
    C 0.60/0.4:   $153,004 (+$2,237)
    C 0.70/0.4:   $152,999 (+$2,232)

Wide plateau across below ∈ [0.45, 0.7]: all beat STATIC by $1k–$3k. Pattern
is consistent — Day 0 (calm) loses, Day 1+2 (drift) gain. Asymmetric below
captures more of the drop-revert at the cost of slightly worse calm-day
performance. None beats STATIC on every day, so this is a deliberate
"insurance against drift days" trade.

CT (tiered) threshold sweep (with below=0.5, above=0.4, vs plain C $152,846):
    thr=30: $153,089 (+$243)  — narrow boost zone [9970, 10000)
    thr=40: $152,846 (+$0)
    thr=50: $152,846 (+$0)    ← chosen for live (50 ticks ≈ 1.5σ)
    thr=60: $152,846 (+$0)
    thr=70: $152,846 (+$0)
    thr=80: $152,846 (+$0)

CT shows no backtest cost vs plain C for thr ≥ 40 — but ALSO no live benefit.
Position trajectory analysis confirmed: by the time wall < 9950, position
is already at +200 limit on 100% of ticks. CT can't unwind anything. C
and CT placed LITERALLY identical 434 trades on day 2 backtest.

Position-cap-by-depth experiments (vs plain C $152,846):
Symmetric cap (both long and short reduced during drift):
    cap=100 thr=20: $97,110  (-$55,736)
    cap=150 thr=20: $126,346 (-$26,500)
    cap=190 thr=30: $150,750 (-$2,096)
Asymmetric cap (long-side only, drift-down only):
    cap=100 thr=30: $151,822 (-$1,024) ← best meaningful protection
    cap=175 thr=30: $152,576 (-$270)   ← essentially no-op

Conclusion on caps: C's alpha comes from accumulating long during drops
to capture the revert. Any cap reduces both the drawdown AND the revert
capture, and the revert capture loss dominates. No sweet spot exists where
the cap helps backtest. The deep-drift drawdown ($52,749 peak-to-trough on
backtest day 2) is a structural feature — the strategy still finishes
+$42,531 because most drifts revert. Variance is real but average is
positive. Plain C is locally optimal.

Drift-cap left in code but DISABLED. EMA regime detector also tested and
all thresholds regressed — DISABLED.

Adaptive Anchor (multi-day mean tracking) — FIRST PROTECTION TO BEAT C:
Replaces fixed 10000 anchor with: blend × 10000 + (1-blend) × slow_EMA(wall).
Sweep results (vs plain C $152,846):
    span=2000 blend=0.8:  $156,140 (+$3,294) ← local peak
    span=1500 blend=0.85: $155,943 (+$3,097) ← chosen for live (mid-plateau)
    span=1500 blend=0.8:  $155,561 (+$2,715)
    span=1000 blend=0.8:  $155,390 (+$2,544)
Wide plateau across span ∈ [1000, 2500], blend ∈ [0.8, 0.9].

Mechanism: during sustained drift, the slow EMA tracks 1-3 ticks below
10000; effective anchor follows. We accumulate slightly less aggressively
since our perceived "fair" is now near 9997 rather than always 10000.
Pattern matches C vs STATIC: pay Day 0 calm-day PnL ($-2.3k), gain on
Day 1 ($+3k) and Day 2 ($+2.4k).

Why this beats prior protections (CT/cap/EMA): it's not REACTIVE drift
detection (which fires too late) and it doesn't CAP positions (which kills
alpha). It's a continuous, gentle adjustment of the anchor itself, applied
every tick. The strategy still accumulates, just at slightly more conservative
levels when sustained drift is happening.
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

# HYDROGEL_PACK anchor (soft mean-reversion toward 10000).
HYDROGEL_FAIR          = 10000.0
HYDROGEL_ANCHOR_WEIGHT = 0.4

# Dynamic anchor weight variant. Toggle this for backtests.
#   "STATIC": fixed 0.4 (baseline)
#   "E1":     0.4 + 0.4 × |pos|/limit  (smooth ramp, max 0.8 at limit)
#   "E3":     E1 ramp, but only when position and price misalign for revert
#   "C":      Asymmetric by price level — stronger anchor below 10000 (drops
#             revert), weaker above (spikes are rarer / less reverting)
DYNAMIC_ANCHOR_VARIANT = "C"
HYDROGEL_ANCHOR_MAX    = 0.8
HYDROGEL_ANCHOR_BELOW  = 0.5   # anchor weight in shallow-dip zone
HYDROGEL_ANCHOR_ABOVE  = 0.4   # anchor weight when wall_mid >= 10000
# CT (tiered C): below-anchor boost only applies in shallow dips. Once wall_mid
# drops more than HYDROGEL_DEEP_DRIFT_TICKS below 10000, fall back to baseline
# (0.4) to avoid stacking into deep-drift events. Live observation: 85-tick
# drift drawdown wiped a $6.5k peak.
HYDROGEL_DEEP_DRIFT_TICKS = 50

# Market-making safety: cap passive size per side, and skew fair against inventory
# so we don't stack longs (or shorts) in a trending market.
MM_PASSIVE_SIZE         = 30
HYDROGEL_INVENTORY_SKEW = 5.0   # stronger skew for HYDROGEL — protects against price drift overruns

# Drift-mode position cap. When |wall_mid - 10000| > THRESHOLD, shrink the
# effective long/short cap from POSITION_LIMITS (200) to DRIFT_CAP. Asymmetric
# long-only. Live test 434110.log confirmed: the cap fires too late (position
# already past the cap by the time wall crosses threshold). Disabled.
HYDROGEL_DRIFT_THRESHOLD = 9999  # disabled
HYDROGEL_DRIFT_CAP       = 200   # disabled (no-op when threshold never triggers)

# EMA Divergence Regime Detector (velocity-based, replaces depth-based caps).
# Hypothesis: drift events show as fast EMA tearing away from slow EMA before
# the depth threshold is reached. When |fast - slow| > DIVERGENCE_THRESHOLD,
# treat as drift regime: kill the anchor and ratchet skew up to dump inventory.
# Backtest-tested: all thresholds regress (5→-$50k, 10→-$32k, 20→-$1k, 30→-$0).
ENABLE_EMA_REGIME    = False
FAST_EMA_SPAN        = 20
SLOW_EMA_SPAN        = 150
DIVERGENCE_THRESHOLD = 30.0
DRIFT_SKEW_MULT      = 1.5

# Adaptive Anchor (multi-day mean tracking). Replaces the fixed 10000 anchor
# with a blend of the structural prior (10000) and a slow EMA of wall_mid.
# Hypothesis: if the "true mean" really shifts, the anchor follows; if not,
# it stays near 10000 and behaves like the static version.
ENABLE_ADAPTIVE_ANCHOR = True
ANCHOR_EMA_SPAN        = 1500
ANCHOR_PRIOR_BLEND     = 0.85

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


def _hydrogel_caps(wall: float, base_limit: int) -> Tuple[int, int]:
    """Return (long_cap, short_cap) — max long / max short positions allowed.

    Asymmetric: cap LONG only when wall is far below anchor (drift down where
    the C boost causes over-accumulation). Short side stays at base_limit.
    """
    long_cap = base_limit
    short_cap = base_limit
    if wall < HYDROGEL_FAIR - HYDROGEL_DRIFT_THRESHOLD:
        long_cap = HYDROGEL_DRIFT_CAP
    return long_cap, short_cap


def _hydrogel_anchor_weight(pos: int, limit: int, wall: float) -> float:
    """Compute the anchor weight for HYDROGEL given current position and wall_mid.

    See module docstring for the three variants.
    """
    base_w = HYDROGEL_ANCHOR_WEIGHT
    max_w  = HYDROGEL_ANCHOR_MAX

    if DYNAMIC_ANCHOR_VARIANT == "E1":
        return base_w + (max_w - base_w) * abs(pos) / limit

    if DYNAMIC_ANCHOR_VARIANT == "E3":
        misaligned = (pos > 0 and wall < HYDROGEL_FAIR) or \
                     (pos < 0 and wall > HYDROGEL_FAIR)
        if misaligned:
            return base_w + (max_w - base_w) * abs(pos) / limit
        return base_w

    if DYNAMIC_ANCHOR_VARIANT == "C":
        return HYDROGEL_ANCHOR_BELOW if wall < HYDROGEL_FAIR else HYDROGEL_ANCHOR_ABOVE

    if DYNAMIC_ANCHOR_VARIANT == "CT":
        # Tiered C: shallow-dip boost only. Deep drift falls back to baseline
        # so we don't stack inventory into a sustained drop.
        if wall < HYDROGEL_FAIR - HYDROGEL_DEEP_DRIFT_TICKS:
            return base_w  # deep drift — no boost
        if wall < HYDROGEL_FAIR:
            return HYDROGEL_ANCHOR_BELOW  # shallow dip — boost on
        return HYDROGEL_ANCHOR_ABOVE

    return base_w  # STATIC

# ---------------------------------------------------------------------------
# Trader
# ---------------------------------------------------------------------------

class Trader:

    def run(self, state: TradingState) -> Tuple[Dict[str, List[Order]], int, str]:
        result: Dict[str, List[Order]] = {}

        # Restore EMA state for the regime detector.
        try:
            state_obj = json.loads(state.traderData) if state.traderData else {}
        except Exception:
            state_obj = {}
        hydro_state = state_obj.get("HYDROGEL", {"fast_ema": None, "slow_ema": None})

        if "HYDROGEL_PACK" in state.order_depths:
            orders = self._market_make(state, "HYDROGEL_PACK", hydro_state)
            if orders:
                result["HYDROGEL_PACK"] = orders

        state_obj["HYDROGEL"] = hydro_state
        return result, 0, json.dumps(state_obj)

    # ── Market making (HYDROGEL_PACK) ─────────────────────────────────────

    def _market_make(self, state: TradingState, sym: str, hydro_state: dict = None) -> List[Order]:
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        wall = _wall_mid(depth) or (bb + ba) / 2.0

        # HYDROGEL soft-anchors toward 10000 but follows the market when it drifts.
        # Anchor weight is dynamic per DYNAMIC_ANCHOR_VARIANT.
        if sym == "HYDROGEL_PACK":
            in_drift = False
            effective_anchor = HYDROGEL_FAIR

            # Adaptive anchor: blend fixed prior with slow EMA of wall_mid.
            if ENABLE_ADAPTIVE_ANCHOR and hydro_state is not None:
                anchor_ema = hydro_state.get("anchor_ema", HYDROGEL_FAIR)
                a_anchor = 2.0 / (ANCHOR_EMA_SPAN + 1)
                anchor_ema = a_anchor * wall + (1 - a_anchor) * anchor_ema
                hydro_state["anchor_ema"] = anchor_ema
                effective_anchor = (ANCHOR_PRIOR_BLEND * HYDROGEL_FAIR
                                    + (1 - ANCHOR_PRIOR_BLEND) * anchor_ema)

            # EMA divergence regime overlay (velocity-based protection).
            if ENABLE_EMA_REGIME and hydro_state is not None:
                fast_ema = hydro_state.get("fast_ema")
                slow_ema = hydro_state.get("slow_ema")
                a_fast = 2.0 / (FAST_EMA_SPAN + 1)
                a_slow = 2.0 / (SLOW_EMA_SPAN + 1)
                if fast_ema is None or slow_ema is None:
                    fast_ema = wall
                    slow_ema = wall
                else:
                    fast_ema = a_fast * wall + (1 - a_fast) * fast_ema
                    slow_ema = a_slow * wall + (1 - a_slow) * slow_ema
                hydro_state["fast_ema"] = fast_ema
                hydro_state["slow_ema"] = slow_ema
                in_drift = abs(fast_ema - slow_ema) > DIVERGENCE_THRESHOLD

            if in_drift:
                # DRIFT REGIME: kill the anchor (don't fight the move) and
                # ratchet skew up to dump inventory faster.
                aw = 0.0
                skew_mult = DRIFT_SKEW_MULT
            else:
                # CHOP REGIME: use the configured variant (C / CT / etc.).
                # For C, compare wall vs effective_anchor (not the raw 10000 prior).
                if DYNAMIC_ANCHOR_VARIANT == "C":
                    aw = HYDROGEL_ANCHOR_BELOW if wall < effective_anchor else HYDROGEL_ANCHOR_ABOVE
                else:
                    aw = _hydrogel_anchor_weight(pos, limit, wall)
                skew_mult = 1.0

            fair_raw = aw * effective_anchor + (1 - aw) * wall
            long_cap, short_cap = _hydrogel_caps(wall, limit)
        else:
            fair_raw = wall
            long_cap, short_cap = limit, limit
            skew_mult = 1.0

        # Inventory skew: shift fair against current position so longs want to sell
        # and shorts want to buy.
        skew = (HYDROGEL_INVENTORY_SKEW if sym == "HYDROGEL_PACK" else 1.0) * skew_mult
        fair = fair_raw - (pos / limit) * skew

        pos_start = pos
        buy_used = 0
        sell_used = 0

        # ── Aggressive takes ──────────────────────────────────────────────
        for ask_p in sorted(depth.sell_orders.keys()):
            room = long_cap - pos_start - buy_used
            if room <= 0:
                break
            if ask_p < fair - 1:
                qty = min(-depth.sell_orders[ask_p], room)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty))
                    buy_used += qty

        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            room = short_cap + pos_start - sell_used
            if room <= 0:
                break
            if bid_p > fair + 1:
                qty = min(depth.buy_orders[bid_p], room)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty))
                    sell_used += qty

        # ── Passive quotes (bounded size) ─────────────────────────────────
        buy_cap = long_cap - pos_start - buy_used
        sell_cap = short_cap + pos_start - sell_used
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
