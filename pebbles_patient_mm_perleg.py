"""PEBBLES patient MM with PER-LEG padding (the dictionary fix).

Key idea: each PEBBLES leg has a different L1 width and a different alpha/bleed
profile, so a single global padding bleeds adverse fills on the tight-spread
legs (M, L) while clamping the wide-spread legs (XL, XS) too aggressively.

Per-leg dictionary controls:
  pad = 0    sit at L1 (capture full half-spread on synchronized basket sweeps)
  pad < 0    penny dealer by |pad| ticks (queue priority, smaller per-fill edge)
  pad > 0    add armor — sit |pad| ticks beyond half-spread (patient, fewer fills)
  pad = 999  skip quoting that leg entirely (it still feeds fair-value calc)

Override the dict in two ways:
  * Edit PEBBLES_PADDING at the top of this file directly, OR
  * Set the PADDING env var to "XS:0,S:0,M:2,L:999,XL:0" (compact form)
"""
from __future__ import annotations
import math
import os

try:
    from datamodel import Order, TradingState
except ImportError:
    from prosperity3bt.datamodel import Order, TradingState


PEBBLES_MEMBERS = (
    "PEBBLES_XS", "PEBBLES_S", "PEBBLES_M", "PEBBLES_L", "PEBBLES_XL",
)
BASKET_FV = 50_000


def _parse_padding_env() -> dict[str, int]:
    raw = os.environ.get("PADDING", "")
    if not raw:
        return {}
    out: dict[str, int] = {}
    for kv in raw.split(","):
        kv = kv.strip()
        if not kv:
            continue
        k, v = kv.split(":")
        out[f"PEBBLES_{k.strip()}"] = int(v.strip())
    return out


_OVERRIDE = _parse_padding_env()


class Trader:
    MAX_POSITION = 10
    CLIP_SIZE = int(os.environ.get("CLIP", "10"))  # max units per quote (10 = no clip)

    # User's recommended starting dictionary (override via PADDING env var)
    PEBBLES_PADDING: dict[str, int] = {
        "PEBBLES_XS": 0,
        "PEBBLES_S": 0,
        "PEBBLES_M": 2,     # +2 ticks armor — survive adverse selection on the tight leg
        "PEBBLES_L": 999,   # skip — too toxic
        "PEBBLES_XL": 0,    # let the wide-σ winner breathe
    }

    def __init__(self) -> None:
        if _OVERRIDE:
            # let env var fully replace the dict (so we can sweep)
            self.PEBBLES_PADDING = {p: 0 for p in PEBBLES_MEMBERS}
            self.PEBBLES_PADDING.update(_OVERRIDE)

    def run(self, state: TradingState):
        result: dict[str, list[Order]] = {}
        self._mm_pebbles(state, result)
        return result, 0, ""

    def _mm_pebbles(self, state: TradingState, result: dict) -> None:
        bids, asks, mids = {}, {}, {}

        for p in PEBBLES_MEMBERS:
            od = state.order_depths.get(p)
            if od is None or not od.buy_orders or not od.sell_orders:
                return
            bids[p] = max(od.buy_orders.keys())
            asks[p] = min(od.sell_orders.keys())
            mids[p] = (bids[p] + asks[p]) / 2.0

        for p in PEBBLES_MEMBERS:
            pad = self.PEBBLES_PADDING.get(p, 0)
            if pad == 999:
                continue  # toxic — feed fair-value calc only, don't quote

            fair = BASKET_FV - sum(mids[q] for q in PEBBLES_MEMBERS if q != p)
            half_spread = (asks[p] - bids[p]) / 2.0
            bid_px = math.floor(fair - half_spread - pad)
            ask_px = math.ceil(fair + half_spread + pad)

            if bid_px >= asks[p]:
                bid_px = asks[p] - 1
            if ask_px <= bids[p]:
                ask_px = bids[p] + 1
            if bid_px >= ask_px:
                continue

            pos = state.position.get(p, 0)
            orders: list[Order] = []
            max_buy = self.MAX_POSITION - pos
            max_sell = -self.MAX_POSITION - pos
            buy_qty = min(max_buy, self.CLIP_SIZE)
            sell_qty = max(max_sell, -self.CLIP_SIZE)
            if buy_qty > 0:
                orders.append(Order(p, bid_px, buy_qty))
            if sell_qty < 0:
                orders.append(Order(p, ask_px, sell_qty))
            if orders:
                result.setdefault(p, []).extend(orders)
