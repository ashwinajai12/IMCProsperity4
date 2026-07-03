"""
Round 3 COMBINED submission.
Merges three standalone strategies into one Trader for live submission:
  - HYDROGEL_PACK    : MM with soft anchor at 10000 + skew + imbalance bias
  - VELVETFRUIT_EXTRACT : z-score MR (3000-window) gated by 5200/5300 surface tightness
  - VEV_4000         : synthetic forward arb (passive inside wide spread + takes)
  - VEV_5000..5500   : per-strike EWMA + autocorr-gate scalp

State persisted via traderData as JSON.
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
# Position limits
# ---------------------------------------------------------------------------

POSITION_LIMITS: Dict[str, int] = {
    "HYDROGEL_PACK": 200,
    "VELVETFRUIT_EXTRACT": 200,
    **{f"VEV_{k}": 300 for k in [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]},
}

# ---------------------------------------------------------------------------
# HYDROGEL_PACK config
# ---------------------------------------------------------------------------

HG_FAIR              = 10000.0
HG_ANCHOR_WEIGHT     = 0.4
# Lowered 5.0 → 3.0: teammate's 466161 booked +$2,123 HG live vs prior 5.0 setup.
# Backtest shows +$1,698 net (gains D0/D2, loses D1, but net positive). The change
# is a generic risk knob (not a fitted constant like BS_OFFSET) so overfit risk is low.
HG_INVENTORY_SKEW    = 3.0
MM_PASSIVE_SIZE      = 30
HG_TAKES_ENABLED     = True

# HG z-score MR (REPLACES anchored MM when ENABLE_HG_MR=True)
ENABLE_HG_MR         = True
HG_MR_WINDOW         = 5000
HG_MR_ENTRY          = 2.0
HG_MR_EXIT           = 0.25
HG_MR_SIZE           = 30
HG_MR_SIZE_SCALE     = 3.0
HG_MR_SIZE_MAX       = 60
ENABLE_IMBALANCE_BIAS = True
IMBALANCE_SHIFT_SCALE = 1.0
# L2-leader bias REVERTED (was 0.75). Backtest predicted +$1,828; live (453564)
# delivered -$301 on HG. Statistical signal real (+0.32 corr 3 days), but exploiting
# it via fair-shift loses to adverse selection — we become counterparty to informed
# flow that's also reading L2. Disabled until we find a non-MM way to use the signal.
HG_L2_LEADER_SCALE   = 0.0

# ---------------------------------------------------------------------------
# VELVETFRUIT_EXTRACT config
# ---------------------------------------------------------------------------

VEV_MR_WINDOW           = 3000
# Asymmetric entry thresholds (teammate's variant, +$522 live on 454731 vs ours).
# Long requires deeper z (VELVET drifts up over the day, longs are riskier);
# short triggers at shallower z (more aggressive on shorts).
VEV_MR_ENTRY_LONG       = 2.0
VEV_MR_ENTRY_SHORT      = 1.75
VEV_MR_ENTRY            = 2.0    # base used for size-scaling excess
VEV_MR_EXIT             = 0.25
# Conviction-weighted sizing: size = BASE × (1 + max(0, |z| - ENTRY) × SCALE), capped MAX
VEV_MR_SIZE             = 30
VEV_MR_SIZE_SCALE       = 3.0
VEV_MR_SIZE_MAX         = 60
SURFACE_SPREAD_MAX      = 2
VEV_CAP_TO_L1           = True   # cap aggressive MR qty to L1 available volume (no resting leftover)
# Imbalance filter REMOVED — teammate's variant doesn't have it and beat us live by $522.
# Filter was blocking profitable entries when book imbalance disagreed with z-score.

# ---------------------------------------------------------------------------
# Voucher options config
# ---------------------------------------------------------------------------

TRADE_STRIKES         = [4500, 5000, 5100, 5200, 5300, 5400, 5500]
EWMA_HISTORY_LEN      = 60
EWMA_ALPHA            = 0.15
AUTOCORR_WINDOW       = 30
AUTOCORR_GATE         = -0.05
MIN_HISTORY_TO_TRADE  = 20
EWMA_TAKE_SIGMA_MULT  = 0.25
EWMA_TAKE_MIN_THRESH  = 1.0
OPTION_PASSIVE_SIZE   = 20
OPTION_TAKE_CAP       = 60
OPTION_INVENTORY_SKEW = 1.0
OPTION_PASSIVE_EDGE   = 0

# VEV_4000 synthetic forward
SYN_FORWARD_STRIKE = 4000
SYN_TAKE_THRESHOLD = 0.5
SYN_PASSIVE_EDGE   = 9
SYN_PASSIVE_SIZE   = 40
SYN_TAKE_SIZE      = 80

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _best_bid_ask(depth: OrderDepth) -> Tuple[Optional[int], Optional[int]]:
    bb = max(depth.buy_orders) if depth.buy_orders else None
    ba = min(depth.sell_orders) if depth.sell_orders else None
    return bb, ba


def _wall_mid(depth: OrderDepth) -> Optional[float]:
    if not depth.buy_orders or not depth.sell_orders:
        return None
    bid_wall = max(depth.buy_orders, key=depth.buy_orders.get)
    ask_wall = min(depth.sell_orders, key=depth.sell_orders.get)
    return (bid_wall + ask_wall) / 2.0


def _l1_mid(depth: OrderDepth) -> Optional[float]:
    bids = sorted(depth.buy_orders.keys(), reverse=True)
    asks = sorted(depth.sell_orders.keys())
    if not bids or not asks:
        return None
    return (bids[0] + asks[0]) / 2.0


def _l2_mid(depth: OrderDepth) -> Optional[float]:
    bids = sorted(depth.buy_orders.keys(), reverse=True)
    asks = sorted(depth.sell_orders.keys())
    if len(bids) < 2 or len(asks) < 2:
        return None
    return (bids[1] + asks[1]) / 2.0


def _imbalance(depth: OrderDepth) -> float:
    if not depth.buy_orders or not depth.sell_orders:
        return 0.0
    bb = max(depth.buy_orders); ba = min(depth.sell_orders)
    bv = depth.buy_orders[bb]; av = abs(depth.sell_orders[ba])
    total = bv + av
    return (bv - av) / total if total else 0.0


def _spread(depth: Optional[OrderDepth]) -> float:
    if depth is None:
        return float("inf")
    bb, ba = _best_bid_ask(depth)
    if bb is None or ba is None:
        return float("inf")
    return ba - bb


def _mid(depth: OrderDepth) -> Optional[float]:
    bb, ba = _best_bid_ask(depth)
    if bb is None or ba is None:
        return None
    return (bb + ba) / 2.0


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

        try:
            state_obj = json.loads(state.traderData) if state.traderData else {}
        except Exception:
            state_obj = {}
        history: Dict[str, List[float]] = state_obj.get("history", {})

        # Update history with current mids for all tracked symbols.
        # VELVETFRUIT_EXTRACT keeps a long history (VEV_MR_WINDOW); others use EWMA_HISTORY_LEN.
        TRACKED = (["VELVETFRUIT_EXTRACT", "HYDROGEL_PACK"]
                   + [f"VEV_{k}" for k in
                      [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]])
        for sym in TRACKED:
            depth = state.order_depths.get(sym)
            if depth is None:
                continue
            m = _mid(depth)
            if m is None:
                continue
            hist = history.get(sym, [])
            hist.append(m)
            if sym == "VELVETFRUIT_EXTRACT":
                cap = VEV_MR_WINDOW
            elif sym == "HYDROGEL_PACK":
                cap = HG_MR_WINDOW
            else:
                cap = EWMA_HISTORY_LEN
            history[sym] = hist[-cap:]

        # ── Underlying for VEV_4000 fair ──
        S = 5260.0
        ve_depth = state.order_depths.get("VELVETFRUIT_EXTRACT")
        if ve_depth is not None:
            m = _mid(ve_depth)
            if m is not None:
                S = m

        # ── HYDROGEL_PACK ──
        if "HYDROGEL_PACK" in state.order_depths:
            if ENABLE_HG_MR:
                ords = self._trade_hg_mr(state, history.get("HYDROGEL_PACK", []))
            else:
                ords = self._trade_hg(state)
            if ords:
                result["HYDROGEL_PACK"] = ords

        # ── VELVETFRUIT_EXTRACT z-score MR ──
        if "VELVETFRUIT_EXTRACT" in state.order_depths:
            ords = self._trade_velvet(state, history.get("VELVETFRUIT_EXTRACT", []))
            if ords:
                result["VELVETFRUIT_EXTRACT"] = ords

        # ── VEV_4000 synthetic forward ──
        ords = self._trade_synthetic_forward(state, S)
        if ords:
            result[f"VEV_{SYN_FORWARD_STRIKE}"] = ords

        # ── VEV_5000-5500 EWMA scalp ──
        for K in TRADE_STRIKES:
            sym = f"VEV_{K}"
            if sym not in state.order_depths:
                continue
            ords = self._trade_option_ewma(state, sym, history.get(sym, []))
            if ords:
                result.setdefault(sym, []).extend(ords)

        state_obj["history"] = history
        return result, 0, json.dumps(state_obj)

    # ── HYDROGEL MM ────────────────────────────────────────────────────────

    def _trade_hg(self, state: TradingState) -> List[Order]:
        sym = "HYDROGEL_PACK"
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        wall = _wall_mid(depth) or (bb + ba) / 2.0
        # Bias toward L2 bot's quote (leads L1 with +0.32 corr at K=1)
        l1m = _l1_mid(depth)
        l2m = _l2_mid(depth)
        if l1m is not None and l2m is not None:
            true_price = wall + HG_L2_LEADER_SCALE * (l2m - l1m)
        else:
            true_price = wall
        fair_raw = HG_ANCHOR_WEIGHT * HG_FAIR + (1 - HG_ANCHOR_WEIGHT) * true_price
        fair = fair_raw - (pos / limit) * HG_INVENTORY_SKEW
        if ENABLE_IMBALANCE_BIAS:
            fair += IMBALANCE_SHIFT_SCALE * _imbalance(depth)

        pos_start = pos
        buy_used = sell_used = 0

        # Dynamic skew during takes: recompute fair as position evolves within tick.
        # Without this, sweeping multiple levels overpays as inventory shifts dampens
        # the desire to keep buying/selling.
        def _dyn_fair():
            sim_pos = pos_start + buy_used - sell_used
            f = fair_raw - (sim_pos / limit) * HG_INVENTORY_SKEW
            if ENABLE_IMBALANCE_BIAS:
                f += IMBALANCE_SHIFT_SCALE * _imbalance(depth)
            return f

        if HG_TAKES_ENABLED:
            for ask_p in sorted(depth.sell_orders.keys()):
                room = limit - pos_start - buy_used
                if room <= 0: break
                if ask_p < _dyn_fair() - 1:
                    qty = min(-depth.sell_orders[ask_p], room)
                    if qty > 0:
                        orders.append(Order(sym, ask_p, qty)); buy_used += qty
                else:
                    break  # asks ascending — once one fails, deeper ones do too
            for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
                room = limit + pos_start - sell_used
                if room <= 0: break
                if bid_p > _dyn_fair() + 1:
                    qty = min(depth.buy_orders[bid_p], room)
                    if qty > 0:
                        orders.append(Order(sym, bid_p, -qty)); sell_used += qty
                else:
                    break

        # Forward-simulated fair for passive quotes: passive must reflect post-take
        # position, not pre-take, so quotes coordinate with sweeps.
        sim_pos_final = pos_start + buy_used - sell_used
        final_fair = fair_raw - (sim_pos_final / limit) * HG_INVENTORY_SKEW
        if ENABLE_IMBALANCE_BIAS:
            final_fair += IMBALANCE_SHIFT_SCALE * _imbalance(depth)

        buy_cap = limit - pos_start - buy_used
        sell_cap = limit + pos_start - sell_used
        fair_int = int(round(final_fair))

        # Anti-pennying defense: only penny bb+1 if a competitor is there with
        # significant size. If volume at bb ≤ our quote size, the visible volume
        # might be us from a previous tick — rejoin our level instead of walking up.
        bb_vol = depth.buy_orders.get(bb, 0)
        if buy_cap > 0:
            if bb_vol > MM_PASSIVE_SIZE:
                passive_b = min(bb + 1, fair_int - 1)
            else:
                passive_b = min(bb, fair_int - 1)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, MM_PASSIVE_SIZE)))
        ba_vol = abs(depth.sell_orders.get(ba, 0))
        if sell_cap > 0:
            if ba_vol > MM_PASSIVE_SIZE:
                passive_a = max(ba - 1, fair_int + 1)
            else:
                passive_a = max(ba, fair_int + 1)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, MM_PASSIVE_SIZE)))

        return orders

    # ── HG z-score MR (replacement for anchored MM) ────────────────────────

    def _trade_hg_mr(self, state: TradingState, history: List[float]) -> List[Order]:
        sym = "HYDROGEL_PACK"
        depth = state.order_depths[sym]
        orders: List[Order] = []
        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None: return orders

        n = len(history)
        if n < min(HG_MR_WINDOW // 4, 200):
            return orders

        mu = sum(history) / n
        var = sum((x - mu) ** 2 for x in history) / n
        sigma = var ** 0.5
        if sigma < 1e-9: return orders

        mid = (bb + ba) / 2.0
        z = (mid - mu) / sigma
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        excess = max(0.0, abs(z) - HG_MR_ENTRY)
        scaled_size = int(round(HG_MR_SIZE * (1.0 + excess * HG_MR_SIZE_SCALE)))
        scaled_size = min(scaled_size, HG_MR_SIZE_MAX)

        if z < -HG_MR_ENTRY and pos < limit:
            avail = -depth.sell_orders.get(ba, 0)
            qty = min(scaled_size, limit - pos, avail)
            if qty > 0: orders.append(Order(sym, ba, qty))
        elif z > HG_MR_ENTRY and pos > -limit:
            avail = depth.buy_orders.get(bb, 0)
            qty = min(scaled_size, limit + pos, avail)
            if qty > 0: orders.append(Order(sym, bb, -qty))
        elif pos > 0 and z >= -HG_MR_EXIT:
            avail = depth.buy_orders.get(bb, 0)
            qty = min(pos, avail)
            if qty > 0: orders.append(Order(sym, bb, -qty))
        elif pos < 0 and z <= HG_MR_EXIT:
            avail = -depth.sell_orders.get(ba, 0)
            qty = min(-pos, avail)
            if qty > 0: orders.append(Order(sym, ba, qty))

        return orders

    # ── VELVETFRUIT z-score MR ─────────────────────────────────────────────

    def _trade_velvet(self, state: TradingState, history: List[float]) -> List[Order]:
        sym = "VELVETFRUIT_EXTRACT"
        depth = state.order_depths[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        n = len(history)
        if n < min(VEV_MR_WINDOW // 4, 200):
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

        sp_5200 = _spread(state.order_depths.get("VEV_5200"))
        sp_5300 = _spread(state.order_depths.get("VEV_5300"))
        surface_tight = (sp_5200 <= SURFACE_SPREAD_MAX
                         and sp_5300 <= SURFACE_SPREAD_MAX)

        # Conviction-weighted size: ramp up when z is deeper than the base ENTRY
        excess = max(0.0, abs(z) - VEV_MR_ENTRY)
        scaled_size = int(round(VEV_MR_SIZE * (1.0 + excess * VEV_MR_SIZE_SCALE)))
        scaled_size = min(scaled_size, VEV_MR_SIZE_MAX)

        # Variant: cap aggressive qty to L1 available volume (no resting leftover)
        if z < -VEV_MR_ENTRY_LONG and pos < limit and surface_tight:
            avail = -depth.sell_orders.get(ba, 0)  # available at best ask
            qty = min(scaled_size, limit - pos, avail) if VEV_CAP_TO_L1 else min(scaled_size, limit - pos)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
        elif z > VEV_MR_ENTRY_SHORT and pos > -limit and surface_tight:
            avail = depth.buy_orders.get(bb, 0)  # available at best bid
            qty = min(scaled_size, limit + pos, avail) if VEV_CAP_TO_L1 else min(scaled_size, limit + pos)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
        elif pos > 0 and z >= -VEV_MR_EXIT:
            avail = depth.buy_orders.get(bb, 0)
            qty = min(pos, avail) if VEV_CAP_TO_L1 else pos
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
        elif pos < 0 and z <= VEV_MR_EXIT:
            avail = -depth.sell_orders.get(ba, 0)
            qty = min(-pos, avail) if VEV_CAP_TO_L1 else -pos
            if qty > 0:
                orders.append(Order(sym, ba, qty))

        return orders

    # ── VEV_4000 synthetic forward ─────────────────────────────────────────

    def _trade_synthetic_forward(self, state: TradingState, S: float) -> List[Order]:
        sym = f"VEV_{SYN_FORWARD_STRIKE}"
        depth = state.order_depths.get(sym)
        if depth is None:
            return []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        fair = max(S - SYN_FORWARD_STRIKE, 0.0)
        if ENABLE_IMBALANCE_BIAS:
            fair += IMBALANCE_SHIFT_SCALE * _imbalance(depth)
        fair_int = int(round(fair))

        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        buy_cap = limit - pos
        sell_cap = limit + pos
        orders: List[Order] = []

        # Loop through deeper book levels — take ALL profitable price levels, not just L1
        for ask_p in sorted(depth.sell_orders.keys()):
            if buy_cap <= 0: break
            if (fair - ask_p) >= SYN_TAKE_THRESHOLD:
                qty = min(-depth.sell_orders[ask_p], buy_cap, SYN_TAKE_SIZE)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_cap -= qty
            else:
                break  # asks are sorted ascending — once one fails threshold, deeper ones do too

        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            if sell_cap <= 0: break
            if (bid_p - fair) >= SYN_TAKE_THRESHOLD:
                qty = min(depth.buy_orders[bid_p], sell_cap, SYN_TAKE_SIZE)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_cap -= qty
            else:
                break  # bids are sorted descending — once one fails threshold, deeper ones do too

        # Clip passive quotes against inside spread so we always participate
        passive_bid = min(fair_int - SYN_PASSIVE_EDGE, ba - 1)
        passive_ask = max(fair_int + SYN_PASSIVE_EDGE, bb + 1)

        if buy_cap > 0 and passive_bid > bb:
            orders.append(Order(sym, passive_bid, min(buy_cap, SYN_PASSIVE_SIZE)))
        if sell_cap > 0 and passive_ask < ba:
            orders.append(Order(sym, passive_ask, -min(sell_cap, SYN_PASSIVE_SIZE)))

        return orders

    # ── VEV_5000-5500 EWMA + autocorr scalp ───────────────────────────────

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

        fair = ewma - (pos / limit) * OPTION_INVENTORY_SKEW

        buy_dev = fair - ba
        sell_dev = bb - fair
        buy_cap = limit - pos
        sell_cap = limit + pos

        # Loop through deeper book levels — take ALL profitable price levels
        for ask_p in sorted(depth.sell_orders.keys()):
            if buy_cap <= 0: break
            if (fair - ask_p) >= dyn_thresh:
                qty = min(-depth.sell_orders[ask_p], buy_cap, OPTION_TAKE_CAP)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_cap -= qty
            else:
                break

        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            if sell_cap <= 0: break
            if (bid_p - fair) >= dyn_thresh:
                qty = min(depth.buy_orders[bid_p], sell_cap, OPTION_TAKE_CAP)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_cap -= qty
            else:
                break

        fair_int = int(round(fair))
        # Clip passive quotes against inside spread so we always participate when fair allows
        passive_bid = min(fair_int - OPTION_PASSIVE_EDGE, ba - 1)
        passive_ask = max(fair_int + 1 + OPTION_PASSIVE_EDGE, bb + 1)

        if buy_cap > 0 and passive_bid > bb:
            orders.append(Order(sym, passive_bid, min(buy_cap, OPTION_PASSIVE_SIZE)))
        if sell_cap > 0 and passive_ask < ba:
            orders.append(Order(sym, passive_ask, -min(sell_cap, OPTION_PASSIVE_SIZE)))

        return orders