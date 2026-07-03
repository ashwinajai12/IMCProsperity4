"""
Round 4 submission with Mark-tag counterparty signals layered on 467230_struct.

Forensic verification on R4 trades_round_4_day_*.csv showed:
  - Mark 14 ↔ Mark 38 are 100% counterparties on HYDROGEL_PACK and VEV_4000.
    After Mark 14 buy: HG +0.61 ticks @ 50t. After sell: −1.14 @ 50t. (N≈500)
  - Mark 67 only ever buys VELVETFRUIT_EXTRACT.
    After Mark 67 buy: VEV +1.92 ticks @ 50t. (N=165, daily-stable)
  - Mark 67's whole-day PnL is NEGATIVE — edge is short-horizon impact, not directional;
    must use as TTL-decaying fair-value nudge, never "follow and hold".

Layered as fair-value nudges (not aggressive crosses) with linear decay over TTL.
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
# Mark-tag signal flags + magnitudes
# ---------------------------------------------------------------------------

USE_MARK_HG     = True   # +$2,387 R4 bt, per-day dominant, +$2,387 all on HG (clean attribution)
USE_MARK_VEV4K  = False  # -$435 R4 bt — overlaps with synthetic-forward imbalance bias
USE_MARK_VEV    = False  # -$10,160 R4 bt — Mark 67 nudge fights existing z-score MR (double-count)

MARK_HG_NUDGE_BUY  = 1.0  # +N when Mark 14 buys / Mark 38 sells (empirical edge +0.61 @ 50t)
MARK_HG_NUDGE_SELL = 1.0  # -N when Mark 14 sells / Mark 38 buys (empirical edge -1.14 @ 50t)
MARK_HG_TTL        = 50
MARK_VEV4K_NUDGE  = 0.5
MARK_VEV4K_TTL    = 50
MARK_VEV_NUDGE    = 2.0   # matches +1.92 @ 50t Mark 67 buy edge
MARK_VEV_TTL      = 50

# ---------------------------------------------------------------------------
# HYDROGEL_PACK config
# ---------------------------------------------------------------------------

HG_FAIR              = 10000.0
HG_ANCHOR_WEIGHT     = 0.4
HG_INVENTORY_SKEW    = 3.0
MM_PASSIVE_SIZE      = 30
HG_TAKES_ENABLED     = True
ENABLE_IMBALANCE_BIAS = True
IMBALANCE_SHIFT_SCALE = 1.0
HG_L2_LEADER_SCALE   = 0.0

# ---------------------------------------------------------------------------
# VELVETFRUIT_EXTRACT config
# ---------------------------------------------------------------------------

VEV_MR_WINDOW           = 3000
VEV_MR_ENTRY_LONG       = 2.0
VEV_MR_ENTRY_SHORT      = 1.75
VEV_MR_ENTRY            = 2.0
VEV_MR_EXIT             = 0.25
VEV_MR_SIZE             = 30
VEV_MR_SIZE_SCALE       = 3.0
VEV_MR_SIZE_MAX         = 60
SURFACE_SPREAD_MAX      = 2
VEV_CAP_TO_L1           = True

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
        nudges: Dict[str, Dict[str, float]] = state_obj.get("nudges", {})

        TRACKED = (["VELVETFRUIT_EXTRACT"]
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
            cap = VEV_MR_WINDOW if sym == "VELVETFRUIT_EXTRACT" else EWMA_HISTORY_LEN
            history[sym] = hist[-cap:]

        # Process Mark-tag market trades to refresh nudges (latest trade wins)
        if USE_MARK_HG:
            for t in state.market_trades.get("HYDROGEL_PACK", []):
                if t.buyer == "Mark 14" or t.seller == "Mark 38":
                    nudges["HG"] = {"v": +MARK_HG_NUDGE_BUY, "ttl": MARK_HG_TTL, "max_ttl": MARK_HG_TTL}
                elif t.seller == "Mark 14" or t.buyer == "Mark 38":
                    nudges["HG"] = {"v": -MARK_HG_NUDGE_SELL, "ttl": MARK_HG_TTL, "max_ttl": MARK_HG_TTL}

        if USE_MARK_VEV4K:
            for t in state.market_trades.get("VEV_4000", []):
                if t.buyer == "Mark 14" or t.seller == "Mark 38":
                    nudges["VEV4K"] = {"v": +MARK_VEV4K_NUDGE, "ttl": MARK_VEV4K_TTL, "max_ttl": MARK_VEV4K_TTL}
                elif t.seller == "Mark 14" or t.buyer == "Mark 38":
                    nudges["VEV4K"] = {"v": -MARK_VEV4K_NUDGE, "ttl": MARK_VEV4K_TTL, "max_ttl": MARK_VEV4K_TTL}

        if USE_MARK_VEV:
            for t in state.market_trades.get("VELVETFRUIT_EXTRACT", []):
                if t.buyer == "Mark 67":
                    nudges["VEV"] = {"v": +MARK_VEV_NUDGE, "ttl": MARK_VEV_TTL, "max_ttl": MARK_VEV_TTL}

        def _eff(key: str) -> float:
            n = nudges.get(key)
            if n is None:
                return 0.0
            return n["v"] * (n["ttl"] / n["max_ttl"])

        hg_nudge    = _eff("HG")
        vev4k_nudge = _eff("VEV4K")
        vev_nudge   = _eff("VEV")

        # ── Underlying for VEV_4000 fair ──
        S = 5260.0
        ve_depth = state.order_depths.get("VELVETFRUIT_EXTRACT")
        if ve_depth is not None:
            m = _mid(ve_depth)
            if m is not None:
                S = m

        if "HYDROGEL_PACK" in state.order_depths:
            ords = self._trade_hg(state, hg_nudge)
            if ords:
                result["HYDROGEL_PACK"] = ords

        if "VELVETFRUIT_EXTRACT" in state.order_depths:
            ords = self._trade_velvet(state, history.get("VELVETFRUIT_EXTRACT", []), vev_nudge)
            if ords:
                result["VELVETFRUIT_EXTRACT"] = ords

        ords = self._trade_synthetic_forward(state, S, vev4k_nudge)
        if ords:
            result[f"VEV_{SYN_FORWARD_STRIKE}"] = ords

        for K in TRADE_STRIKES:
            sym = f"VEV_{K}"
            if sym not in state.order_depths:
                continue
            ords = self._trade_option_ewma(state, sym, history.get(sym, []))
            if ords:
                result.setdefault(sym, []).extend(ords)

        # Decrement TTLs at end of tick; prune expired
        for key in list(nudges.keys()):
            nudges[key]["ttl"] -= 1
            if nudges[key]["ttl"] <= 0:
                del nudges[key]

        state_obj["history"] = history
        state_obj["nudges"] = nudges
        return result, 0, json.dumps(state_obj)

    # ── HYDROGEL MM ────────────────────────────────────────────────────────

    def _trade_hg(self, state: TradingState, hg_nudge: float = 0.0) -> List[Order]:
        sym = "HYDROGEL_PACK"
        depth = state.order_depths[sym]
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        orders: List[Order] = []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        wall = _wall_mid(depth) or (bb + ba) / 2.0
        l1m = _l1_mid(depth)
        l2m = _l2_mid(depth)
        if l1m is not None and l2m is not None:
            true_price = wall + HG_L2_LEADER_SCALE * (l2m - l1m)
        else:
            true_price = wall
        fair_raw = HG_ANCHOR_WEIGHT * HG_FAIR + (1 - HG_ANCHOR_WEIGHT) * true_price + hg_nudge
        fair = fair_raw - (pos / limit) * HG_INVENTORY_SKEW
        if ENABLE_IMBALANCE_BIAS:
            fair += IMBALANCE_SHIFT_SCALE * _imbalance(depth)

        pos_start = pos
        buy_used = sell_used = 0

        if HG_TAKES_ENABLED:
            for ask_p in sorted(depth.sell_orders.keys()):
                room = limit - pos_start - buy_used
                if room <= 0: break
                if ask_p < fair - 1:
                    qty = min(-depth.sell_orders[ask_p], room)
                    if qty > 0:
                        orders.append(Order(sym, ask_p, qty)); buy_used += qty
            for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
                room = limit + pos_start - sell_used
                if room <= 0: break
                if bid_p > fair + 1:
                    qty = min(depth.buy_orders[bid_p], room)
                    if qty > 0:
                        orders.append(Order(sym, bid_p, -qty)); sell_used += qty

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

    # ── VELVETFRUIT z-score MR ─────────────────────────────────────────────

    def _trade_velvet(self, state: TradingState, history: List[float], vev_nudge: float = 0.0) -> List[Order]:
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
        # Mark 67 buy nudge raises effective μ → z drops → less likely short, more likely cover
        z = (mid - (mu + vev_nudge)) / sigma
        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]

        sp_5200 = _spread(state.order_depths.get("VEV_5200"))
        sp_5300 = _spread(state.order_depths.get("VEV_5300"))
        surface_tight = (sp_5200 <= SURFACE_SPREAD_MAX
                         and sp_5300 <= SURFACE_SPREAD_MAX)

        excess = max(0.0, abs(z) - VEV_MR_ENTRY)
        scaled_size = int(round(VEV_MR_SIZE * (1.0 + excess * VEV_MR_SIZE_SCALE)))
        scaled_size = min(scaled_size, VEV_MR_SIZE_MAX)

        if z < -VEV_MR_ENTRY_LONG and pos < limit and surface_tight:
            avail = -depth.sell_orders.get(ba, 0)
            qty = min(scaled_size, limit - pos, avail) if VEV_CAP_TO_L1 else min(scaled_size, limit - pos)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
        elif z > VEV_MR_ENTRY_SHORT and pos > -limit and surface_tight:
            avail = depth.buy_orders.get(bb, 0)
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

    def _trade_synthetic_forward(self, state: TradingState, S: float, vev4k_nudge: float = 0.0) -> List[Order]:
        sym = f"VEV_{SYN_FORWARD_STRIKE}"
        depth = state.order_depths.get(sym)
        if depth is None:
            return []

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return []

        fair = max(S - SYN_FORWARD_STRIKE, 0.0) + vev4k_nudge
        if ENABLE_IMBALANCE_BIAS:
            fair += IMBALANCE_SHIFT_SCALE * _imbalance(depth)
        fair_int = int(round(fair))

        pos = state.position.get(sym, 0)
        limit = POSITION_LIMITS[sym]
        buy_cap = limit - pos
        sell_cap = limit + pos
        orders: List[Order] = []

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
        passive_bid = min(fair_int - OPTION_PASSIVE_EDGE, ba - 1)
        passive_ask = max(fair_int + 1 + OPTION_PASSIVE_EDGE, bb + 1)

        if buy_cap > 0 and passive_bid > bb:
            orders.append(Order(sym, passive_bid, min(buy_cap, OPTION_PASSIVE_SIZE)))
        if sell_cap > 0 and passive_ask < ba:
            orders.append(Order(sym, passive_ask, -min(sell_cap, OPTION_PASSIVE_SIZE)))

        return orders
