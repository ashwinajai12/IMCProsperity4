"""IMC Prosperity Round 5 algorithm.

Modules:
- Standard microprice market making on most products
- PEBBLES basket-flat MM
- Partner-style MM with regime guard, pin timeout, trend filter, clip, vol-pause
- Lead-lag event take on selected h=100 pairs
- Per-product L1 OBI toxicity filters
- Consensus-negative dropped products
"""
import json
import math

try:
    from datamodel import OrderDepth, TradingState, Order
except ModuleNotFoundError:
    class Order:
        def __init__(self, symbol, price, quantity):
            self.symbol = symbol
            self.price = price
            self.quantity = quantity

    class OrderDepth:
        def __init__(self):
            self.buy_orders = {}
            self.sell_orders = {}

    class TradingState:
        def __init__(self):
            self.order_depths = {}
            self.position = {}
            self.own_trades = {}
            self.market_trades = {}
            self.traderData = ""
            self.timestamp = 0


LIMIT = 10
EOD_LIVE_TS = 95_000
EOD_BT_TS = 999_900

MM_QUOTE_PADDING: dict[str, int] = {
    "PANEL_1X2": 1,
    "SLEEP_POD_LAMB_WOOL": 1,
    "ROBOT_MOPPING": 1,
    "UV_VISOR_MAGENTA": 1,
    "GALAXY_SOUNDS_SOLAR_FLAMES": 3,
    "ROBOT_DISHES": 1,
}

MM_AR1_SHIFT: dict[str, float] = {
    "ROBOT_DISHES": 0.098,
    "ROBOT_IRONING": 0.118,
}

ALL_PRODUCTS: list[str] = [
    "GALAXY_SOUNDS_BLACK_HOLES", "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS", "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
    "MICROCHIP_CIRCLE", "MICROCHIP_OVAL", "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE", "MICROCHIP_TRIANGLE",
    "OXYGEN_SHAKE_CHOCOLATE", "OXYGEN_SHAKE_EVENING_BREATH",
    "OXYGEN_SHAKE_GARLIC", "OXYGEN_SHAKE_MINT",
    "OXYGEN_SHAKE_MORNING_BREATH",
    "PANEL_1X2", "PANEL_1X4", "PANEL_2X2", "PANEL_2X4", "PANEL_4X4",
    "PEBBLES_L", "PEBBLES_M", "PEBBLES_S", "PEBBLES_XL", "PEBBLES_XS",
    "ROBOT_DISHES", "ROBOT_IRONING", "ROBOT_LAUNDRY", "ROBOT_MOPPING",
    "ROBOT_VACUUMING",
    "SLEEP_POD_COTTON", "SLEEP_POD_LAMB_WOOL", "SLEEP_POD_NYLON",
    "SLEEP_POD_POLYESTER", "SLEEP_POD_SUEDE",
    "SNACKPACK_CHOCOLATE", "SNACKPACK_PISTACHIO", "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY", "SNACKPACK_VANILLA",
    "TRANSLATOR_ASTRO_BLACK", "TRANSLATOR_ECLIPSE_CHARCOAL",
    "TRANSLATOR_GRAPHITE_MIST", "TRANSLATOR_SPACE_GRAY",
    "TRANSLATOR_VOID_BLUE",
    "UV_VISOR_AMBER", "UV_VISOR_MAGENTA", "UV_VISOR_ORANGE",
    "UV_VISOR_RED", "UV_VISOR_YELLOW",
]


PEBBLES_MEMBERS = ["PEBBLES_L", "PEBBLES_M", "PEBBLES_S", "PEBBLES_XL", "PEBBLES_XS"]
PEBBLES_BASKET_FV = 50_000
PEBBLES_INVENTORY_SKEW = 0.0
PEBBLES_CLIP_SIZE = 10
PEBBLES_PADDING: dict[str, int] = {
    "PEBBLES_XS": -1,
    "PEBBLES_S": -1,
    "PEBBLES_M": 999,
    "PEBBLES_L": 999,
    "PEBBLES_XL": 0,
}


LEADLAG_TAKES: list[tuple[str, str, int, int, float]] = [
    ("GALAXY_SOUNDS_BLACK_HOLES", "SLEEP_POD_POLYESTER", 100, -1, 65.0),
    ("ROBOT_IRONING", "UV_VISOR_RED", 100, +1, 92.3),
    ("TRANSLATOR_ASTRO_BLACK", "SLEEP_POD_NYLON", 100, -1, 66.2),
    ("GALAXY_SOUNDS_SOLAR_FLAMES", "PEBBLES_XS", 150, -1, 31.8),
    ("TRANSLATOR_SPACE_GRAY", "MICROCHIP_RECTANGLE", 200, +1, 36.6),
    ("TRANSLATOR_ASTRO_BLACK", "PEBBLES_L", 200, +1, 59.6),
    ("ROBOT_VACUUMING", "PEBBLES_L", 200, -1, 45.7),
    ("TRANSLATOR_ASTRO_BLACK", "PEBBLES_L", 150, +1, 46.1),
    ("SLEEP_POD_COTTON", "PEBBLES_L", 200, +1, 43.4),
    ("PEBBLES_XS", "MICROCHIP_TRIANGLE", 150, +1, 34.0),
    ("MICROCHIP_TRIANGLE", "PEBBLES_M", 200, +1, 35.5),
    ("MICROCHIP_CIRCLE", "PANEL_2X2", 150, -1, 27.9),
    ("SLEEP_POD_POLYESTER", "PEBBLES_XL", 200, -1, 48.1),
    ("PANEL_2X4", "ROBOT_DISHES", 150, +1, 22.7),
    ("ROBOT_IRONING", "MICROCHIP_CIRCLE", 200, -1, 34.0),
    ("TRANSLATOR_ECLIPSE_CHARCOAL", "SLEEP_POD_SUEDE", 150, +1, 27.8),
    ("GALAXY_SOUNDS_SOLAR_WINDS", "PEBBLES_L", 200, +1, 30.6),
    ("PANEL_1X2", "ROBOT_MOPPING", 150, +1, 22.5),
    ("PANEL_2X4", "TRANSLATOR_GRAPHITE_MIST", 150, -1, 20.4),
    ("OXYGEN_SHAKE_MINT", "TRANSLATOR_GRAPHITE_MIST", 150, +1, 23.2),
    ("MICROCHIP_CIRCLE", "PANEL_2X2", 200, -1, 29.7),
    ("GALAXY_SOUNDS_BLACK_HOLES", "SLEEP_POD_LAMB_WOOL", 200, +1, 34.5),
]
ENABLE_LEADLAG_TAKE = True
LEADLAG_LOOKBACK = 50
LEADLAG_VAR_ALPHA = 0.02
LEADLAG_INIT_VAR = 100.0
LEADLAG_Z_ENTRY = 2.0
LEADLAG_SIZE = 1


GALAXY_PARTNER_PARAMS: dict[str, dict] = {
    "GALAXY_SOUNDS_BLACK_HOLES": {
        "SPREAD_WIDTH": 12.0, "SKEW_FACTOR": 0.25,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 17,
        "PIN_TIMEOUT_TICKS": 5,
    },
    "GALAXY_SOUNDS_DARK_MATTER": {
        "SPREAD_WIDTH": 12.0, "SKEW_FACTOR": 0.25,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 17,
        "PIN_TIMEOUT_TICKS": 5,
    },
    "GALAXY_SOUNDS_PLANETARY_RINGS": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 17,
        "PIN_TIMEOUT_TICKS": 5,
        "TREND_MA_FAST": 10, "TREND_MA_SLOW": 40,
        "TREND_THRESHOLD": 25, "CLIP_SIZE": 2,
    },
    "GALAXY_SOUNDS_SOLAR_WINDS": {
        "SKEW_FACTOR": 0.25,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 17,
        "PIN_TIMEOUT_TICKS": 5,
        "TREND_MA_FAST": 10, "TREND_MA_SLOW": 40,
        "TREND_THRESHOLD": 20,
    },
    "OXYGEN_SHAKE_GARLIC": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 18,
        "PIN_TIMEOUT_TICKS": 5,
        "TREND_MA_FAST": 10, "TREND_MA_SLOW": 40,
        "TREND_THRESHOLD": 25, "CLIP_SIZE": 2,
    },
    "TRANSLATOR_GRAPHITE_MIST": {
        "SKEW_FACTOR": 0.25,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 18,
        "PIN_TIMEOUT_TICKS": 5,
        "TREND_MA_FAST": 10, "TREND_MA_SLOW": 40,
        "TREND_THRESHOLD": 15, "CLIP_SIZE": 2,
    },
    "PANEL_2X2": {
        "SKEW_FACTOR": 0.25,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 18,
        "PIN_TIMEOUT_TICKS": 5,
        "TREND_MA_FAST": 10, "TREND_MA_SLOW": 40,
        "TREND_THRESHOLD": 25, "CLIP_SIZE": 2,
    },
    "ROBOT_IRONING": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 5, "MAX_DEALER_SPREAD": 18,
        "PIN_TIMEOUT_TICKS": 5,
        "TREND_MA_FAST": 10, "TREND_MA_SLOW": 40,
        "TREND_THRESHOLD": 25, "CLIP_SIZE": 2,
    },
    "SNACKPACK_CHOCOLATE": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "SNACKPACK_VANILLA": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "SNACKPACK_PISTACHIO": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "SNACKPACK_RASPBERRY": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 5,
        "CLIP_SIZE": 5,
    },
    "SNACKPACK_STRAWBERRY": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "SLEEP_POD_COTTON": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "UV_VISOR_YELLOW": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "TRANSLATOR_ASTRO_BLACK": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "UV_VISOR_ORANGE": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "PANEL_2X4": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "OXYGEN_SHAKE_MINT": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
    },
    "SLEEP_POD_SUEDE": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 5,
    },
    "TRANSLATOR_SPACE_GRAY": {
        "SKEW_FACTOR": 0.10,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 5,
        "CLIP_SIZE": 5,
    },
    "TRANSLATOR_ECLIPSE_CHARCOAL": {
        "SKEW_FACTOR": 0.0,
        "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999,
        "PIN_TIMEOUT_TICKS": 999,
        "VOL_PAUSE_K": 6, "VOL_PAUSE_TICKS": 30,
    },
}


DROPPED_PRODUCTS: set[str] = {
    "PANEL_4X4",
    "MICROCHIP_TRIANGLE",
}


TOXICITY_FILTERS: dict[str, tuple] = {
    "GALAXY_SOUNDS_BLACK_HOLES": ((0.00, 0.20, "SELL"), (0.20, 0.40, "SELL"), (0.40, 0.60, "SELL"), (0.80, 1.01, "SELL")),
    "GALAXY_SOUNDS_DARK_MATTER": ((0.80, 1.01, "BUY"),),
    "GALAXY_SOUNDS_PLANETARY_RINGS": ((0.00, 0.20, "BUY"), (0.80, 1.01, "BUY")),
    "GALAXY_SOUNDS_SOLAR_WINDS": ((0.00, 0.20, "SELL"),),
    "MICROCHIP_OVAL": ((0.20, 0.40, "BUY"), (0.40, 0.60, "BUY"), (0.60, 0.80, "BUY"), (0.80, 1.01, "BUY")),
    "MICROCHIP_RECTANGLE": ((0.80, 1.01, "BUY"),),
    "MICROCHIP_SQUARE": ((0.20, 0.40, "SELL"), (0.40, 0.60, "SELL"), (0.60, 0.80, "SELL")),
    "MICROCHIP_TRIANGLE": ((0.40, 0.60, "BUY"),),
    "OXYGEN_SHAKE_CHOCOLATE": ((0.80, 1.01, "SELL"),),
    "OXYGEN_SHAKE_GARLIC": ((0.00, 0.20, "SELL"), (0.40, 0.60, "SELL")),
    "OXYGEN_SHAKE_MINT": ((0.00, 0.20, "BUY"),),
    "PANEL_1X2": ((0.00, 0.20, "BUY"),),
    "PANEL_1X4": ((0.00, 0.20, "BUY"), (0.80, 1.01, "SELL")),
    "PANEL_2X4": ((0.40, 0.60, "SELL"), (0.80, 1.01, "SELL")),
    "PEBBLES_M": ((0.20, 0.40, "SELL"), (0.60, 0.80, "SELL")),
    "PEBBLES_S": ((0.60, 0.80, "BUY"),),
    "PEBBLES_XL": ((0.40, 0.60, "SELL"), (0.60, 0.80, "SELL")),
    "PEBBLES_XS": ((0.40, 0.60, "BUY"),),
    "ROBOT_DISHES": ((0.40, 0.60, "SELL"),),
    "ROBOT_IRONING": ((0.20, 0.40, "BUY"), (0.40, 0.60, "BUY"), (0.60, 0.80, "BUY")),
    "ROBOT_LAUNDRY": ((0.80, 1.01, "BUY"),),
    "ROBOT_MOPPING": ((0.20, 0.40, "SELL"), (0.60, 0.80, "SELL"), (0.80, 1.01, "SELL")),
    "ROBOT_VACUUMING": ((0.20, 0.40, "BUY"), (0.60, 0.80, "BUY")),
    "SLEEP_POD_COTTON": ((0.20, 0.40, "SELL"), (0.60, 0.80, "SELL")),
    "SLEEP_POD_LAMB_WOOL": ((0.80, 1.01, "SELL"),),
    "SLEEP_POD_NYLON": ((0.00, 0.20, "SELL"), (0.20, 0.40, "SELL"), (0.60, 0.80, "SELL"), (0.80, 1.01, "SELL")),
    "SLEEP_POD_POLYESTER": ((0.00, 0.20, "SELL"), (0.80, 1.01, "SELL")),
    "SLEEP_POD_SUEDE": ((0.00, 0.20, "SELL"), (0.20, 0.40, "SELL"), (0.60, 0.80, "SELL")),
    "TRANSLATOR_ASTRO_BLACK": ((0.20, 0.40, "SELL"),),
    "TRANSLATOR_ECLIPSE_CHARCOAL": ((0.20, 0.40, "SELL"), (0.60, 0.80, "SELL")),
    "TRANSLATOR_GRAPHITE_MIST": ((0.00, 0.20, "SELL"), (0.60, 0.80, "SELL")),
    "TRANSLATOR_SPACE_GRAY": ((0.00, 0.20, "BUY"), (0.80, 1.01, "BUY")),
    "TRANSLATOR_VOID_BLUE": ((0.20, 0.40, "SELL"), (0.60, 0.80, "SELL")),
    "UV_VISOR_AMBER": ((0.00, 0.20, "BUY"), (0.20, 0.40, "BUY"), (0.40, 0.60, "BUY")),
    "UV_VISOR_MAGENTA": ((0.20, 0.40, "SELL"),),
    "UV_VISOR_RED": ((0.20, 0.40, "SELL"),),
}


MM_PRODUCTS = [
    p for p in ALL_PRODUCTS
    if p not in PEBBLES_MEMBERS
    and p not in GALAXY_PARTNER_PARAMS
    and p not in DROPPED_PRODUCTS
]


def _is_eod(timestamp: int) -> bool:
    if timestamp >= EOD_LIVE_TS and timestamp < 100_000:
        return True
    return (timestamp % 1_000_000) >= EOD_BT_TS


def _ts_left_in_round(timestamp: int) -> int:
    if timestamp < 100_000:
        return EOD_LIVE_TS - timestamp
    return EOD_BT_TS - (timestamp % 1_000_000)


def _flatten_one(symbol: str, pos: int, od: OrderDepth, result: dict[str, list[Order]]) -> None:
    if pos == 0 or od is None or not od.buy_orders or not od.sell_orders:
        return
    px = min(od.sell_orders.keys()) if pos < 0 else max(od.buy_orders.keys())
    result.setdefault(symbol, []).append(Order(symbol, px, -pos))


class Trader:
    def run(self, state: TradingState) -> tuple[dict[str, list[Order]], int, str]:
        result: dict[str, list[Order]] = {}
        try:
            td = json.loads(state.traderData) if state.traderData else {}
        except Exception:
            td = {}

        if _is_eod(state.timestamp):
            for sym, pos in state.position.items():
                if pos != 0:
                    _flatten_one(sym, pos, state.order_depths.get(sym), result)
            return result, 0, json.dumps(td)

        if ENABLE_LEADLAG_TAKE:
            self._leadlag_take(state, td, result)

        locked: set[str] = set()
        if ENABLE_LEADLAG_TAKE:
            for i, (_, follower, _, _, _) in enumerate(LEADLAG_TAKES):
                if result.get(follower):
                    locked.add(follower)
                s = td.get(f"ll_pos_{i}")
                if s and s.get("open_tick", -1) >= 0:
                    locked.add(follower)

        self._mm_pebbles(state, result, locked)

        for sym in GALAXY_PARTNER_PARAMS:
            if sym in DROPPED_PRODUCTS or sym in locked:
                continue
            self._mm_partner_style(state, td, result, sym)

        for sym in MM_PRODUCTS:
            if sym in locked:
                continue
            self._mm(state, td, result, sym)

        return result, 0, json.dumps(td)

    def _leadlag_take(self, state: TradingState, td: dict, result: dict) -> None:
        cur_tick = state.timestamp // 100
        leaders = {t[0] for t in LEADLAG_TAKES}
        hist_all: dict[str, list[float]] = td.get("ll_hist", {})
        var_all: dict[str, float] = td.get("ll_var", {})
        leader_event: dict[str, int] = {}

        for leader in leaders:
            od = state.order_depths.get(leader)
            if od is None or not od.buy_orders or not od.sell_orders:
                continue
            mid = (max(od.buy_orders.keys()) + min(od.sell_orders.keys())) / 2
            h = hist_all.get(leader, [])
            h.append(mid)
            if len(h) > LEADLAG_LOOKBACK + 1:
                h = h[-(LEADLAG_LOOKBACK + 1):]
            hist_all[leader] = h
            if len(h) < LEADLAG_LOOKBACK + 1:
                continue

            ret_50 = h[-1] - h[-(LEADLAG_LOOKBACK + 1)]
            if leader not in var_all:
                var_all[leader] = max(ret_50 * ret_50, 1.0)
                continue
            v = (1 - LEADLAG_VAR_ALPHA) * var_all[leader] + LEADLAG_VAR_ALPHA * ret_50 * ret_50
            var_all[leader] = v
            sigma = max(v, 1.0) ** 0.5
            z = ret_50 / sigma
            if z > LEADLAG_Z_ENTRY:
                leader_event[leader] = +1
            elif z < -LEADLAG_Z_ENTRY:
                leader_event[leader] = -1

        td["ll_hist"] = hist_all
        td["ll_var"] = var_all

        for i, (leader, follower, horizon, eff_sign, _) in enumerate(LEADLAG_TAKES):
            pkey = f"ll_pos_{i}"
            s = td.get(pkey, {"open_tick": -1, "size": 0, "last_event_tick": -10 ** 9})

            if s["open_tick"] >= 0 and s["open_tick"] > cur_tick:
                s = {"open_tick": -1, "size": 0, "last_event_tick": -10 ** 9}

            od_f = state.order_depths.get(follower)
            f_ok = od_f is not None and od_f.buy_orders and od_f.sell_orders
            if f_ok:
                bid_f = max(od_f.buy_orders.keys())
                ask_f = min(od_f.sell_orders.keys())
            else:
                bid_f = ask_f = 0

            if s["open_tick"] >= 0 and (cur_tick - s["open_tick"]) >= horizon:
                if f_ok and s["size"] != 0:
                    sz = s["size"]
                    px = bid_f if sz > 0 else ask_f
                    result.setdefault(follower, []).append(Order(follower, px, -sz))
                s["open_tick"] = -1
                s["size"] = 0

            if s["open_tick"] < 0 and leader in leader_event and f_ok:
                if cur_tick - s["last_event_tick"] >= horizon:
                    if _ts_left_in_round(state.timestamp) >= horizon * 100:
                        ev_dir = leader_event[leader]
                        take_dir = ev_dir * eff_sign
                        pos_f = state.position.get(follower, 0)
                        size = LEADLAG_SIZE
                        if take_dir > 0 and pos_f + size <= LIMIT:
                            result.setdefault(follower, []).append(Order(follower, ask_f, +size))
                            s["open_tick"] = cur_tick
                            s["size"] = +size
                            s["last_event_tick"] = cur_tick
                        elif take_dir < 0 and pos_f - size >= -LIMIT:
                            result.setdefault(follower, []).append(Order(follower, bid_f, -size))
                            s["open_tick"] = cur_tick
                            s["size"] = -size
                            s["last_event_tick"] = cur_tick

            td[pkey] = s

    def _mm_pebbles(self, state: TradingState, result: dict, locked: set[str] | None = None) -> None:
        locked = locked or set()
        bids: dict[str, int] = {}
        asks: dict[str, int] = {}
        mids: dict[str, float] = {}
        for p in PEBBLES_MEMBERS:
            od = state.order_depths.get(p)
            if od is None or not od.buy_orders or not od.sell_orders:
                return
            bids[p] = max(od.buy_orders.keys())
            asks[p] = min(od.sell_orders.keys())
            mids[p] = (bids[p] + asks[p]) / 2.0

        total_mid = sum(mids.values())
        basket_error = total_mid - PEBBLES_BASKET_FV

        for p in PEBBLES_MEMBERS:
            if p in locked:
                continue
            pad = PEBBLES_PADDING.get(p, 0)
            if pad >= 999:
                continue

            fair = mids[p] - basket_error / 5.0
            pos = state.position.get(p, 0)
            adjusted_fair = fair - pos * PEBBLES_INVENTORY_SKEW

            half_spread = (asks[p] - bids[p]) / 2.0
            bid_px = math.floor(adjusted_fair - half_spread - pad)
            ask_px = math.ceil(adjusted_fair + half_spread + pad)
            if bid_px >= asks[p]:
                bid_px = asks[p] - 1
            if ask_px <= bids[p]:
                ask_px = bids[p] + 1
            if bid_px >= ask_px:
                continue

            orders: list[Order] = []
            max_buy = LIMIT - pos
            max_sell = -LIMIT - pos
            buy_qty = min(max_buy, PEBBLES_CLIP_SIZE)
            sell_qty = max(max_sell, -PEBBLES_CLIP_SIZE)
            if buy_qty > 0:
                orders.append(Order(p, bid_px, buy_qty))
            if sell_qty < 0:
                orders.append(Order(p, ask_px, sell_qty))
            if orders:
                result.setdefault(p, []).extend(orders)

    def _mm_partner_style(self, state: TradingState, td: dict, result: dict, symbol: str) -> None:
        p = GALAXY_PARTNER_PARAMS[symbol]
        od = state.order_depths.get(symbol)
        if od is None or not od.buy_orders or not od.sell_orders:
            return

        bid = max(od.buy_orders.keys())
        ask = min(od.sell_orders.keys())
        bid_vol = abs(od.buy_orders[bid])
        ask_vol = abs(od.sell_orders[ask])
        pos = state.position.get(symbol, 0)

        touch_mid = (bid + ask) / 2.0
        dealer_spread = ask - bid

        slow_w = p.get("TREND_MA_SLOW", 0)
        mids_key = f"gpm_{symbol}"
        hist = list(td.get(mids_key, []))
        if slow_w:
            hist.append(touch_mid)
            if len(hist) > slow_w:
                hist = hist[-slow_w:]
            td[mids_key] = hist

        vol_paused = False
        if "VOL_PAUSE_K" in p:
            vol_key = f"gpv_{symbol}"
            v = td.get(vol_key, {"ewma": 1.0, "prev_mid": touch_mid, "pause_until": 0})
            delta = abs(touch_mid - v["prev_mid"])
            v["ewma"] = max((1 - 0.02) * v["ewma"] + 0.02 * delta, 0.5)
            if delta > p["VOL_PAUSE_K"] * v["ewma"]:
                v["pause_until"] = state.timestamp + p.get("VOL_PAUSE_TICKS", 50) * 100
            if state.timestamp < v["pause_until"]:
                vol_paused = True
            v["prev_mid"] = touch_mid
            td[vol_key] = v

        timeout_active = False
        pin_key = f"gpp_{symbol}"
        if abs(pos) >= LIMIT:
            rec = td.get(pin_key)
            if rec is None:
                rec = {"entry_mid": touch_mid, "long": pos > 0}
            td[pin_key] = rec
            drift = touch_mid - rec["entry_mid"]
            if rec["long"] and drift <= -p["PIN_TIMEOUT_TICKS"]:
                timeout_active = True
            elif (not rec["long"]) and drift >= p["PIN_TIMEOUT_TICKS"]:
                timeout_active = True
        else:
            td.pop(pin_key, None)

        in_regime = p["MIN_DEALER_SPREAD"] <= dealer_spread <= p["MAX_DEALER_SPREAD"]
        if not in_regime and not timeout_active:
            return
        if vol_paused and not timeout_active:
            return

        total_vol = bid_vol + ask_vol
        if total_vol > 0:
            microprice = (bid * ask_vol + ask * bid_vol) / total_vol
        else:
            microprice = touch_mid
        target_center = microprice - p["SKEW_FACTOR"] * pos

        if "SPREAD_WIDTH" in p:
            my_bid = math.floor(target_center - p["SPREAD_WIDTH"] / 2.0)
            my_ask = math.ceil(target_center + p["SPREAD_WIDTH"] / 2.0)
            if my_bid <= bid:
                my_bid = bid + 1
            if my_ask >= ask:
                my_ask = ask - 1
        else:
            half_spread = (ask - bid) / 2.0
            my_bid = round(target_center - half_spread)
            my_ask = round(target_center + half_spread)
            if my_bid >= ask:
                my_bid = ask - 1
            if my_ask <= bid:
                my_ask = bid + 1

        max_buy_qty = LIMIT - pos
        max_sell_qty = -LIMIT - pos

        tox = TOXICITY_FILTERS.get(symbol)
        if (not timeout_active) and tox is not None and total_vol > 0:
            imb = bid_vol / total_vol
            for low, high, side in tox:
                if low <= imb < high:
                    if side == "BUY":
                        max_buy_qty = 0
                    elif side == "SELL":
                        max_sell_qty = 0

        # Structural fix: timeout exits flatten the current position only.
        if timeout_active:
            if pos > 0:
                max_buy_qty = 0
                max_sell_qty = -pos
                my_ask = bid
            else:
                max_buy_qty = -pos
                max_sell_qty = 0
                my_bid = ask

        if (not timeout_active) and "TREND_THRESHOLD" in p and len(hist) >= p["TREND_MA_SLOW"]:
            fast = sum(hist[-p["TREND_MA_FAST"]:]) / p["TREND_MA_FAST"]
            slow = sum(hist) / len(hist)
            trend = fast - slow
            if trend <= -p["TREND_THRESHOLD"]:
                max_buy_qty = 0
            elif trend >= p["TREND_THRESHOLD"]:
                max_sell_qty = 0

        if my_bid >= my_ask:
            my_ask = my_bid + 1

        clip = p.get("CLIP_SIZE")
        if clip is not None:
            max_buy_qty = min(max_buy_qty, clip)
            max_sell_qty = max(max_sell_qty, -clip)

        orders: list[Order] = []
        if max_buy_qty > 0:
            orders.append(Order(symbol, my_bid, max_buy_qty))
        if max_sell_qty < 0:
            orders.append(Order(symbol, my_ask, max_sell_qty))
        if orders:
            result.setdefault(symbol, []).extend(orders)

    def _mm(self, state: TradingState, td: dict, result: dict, symbol: str) -> None:
        od = state.order_depths.get(symbol)
        if od is None or not od.buy_orders or not od.sell_orders:
            return

        bid = max(od.buy_orders.keys())
        ask = min(od.sell_orders.keys())
        bid_vol = abs(od.buy_orders[bid])
        ask_vol = abs(od.sell_orders[ask])
        denom = bid_vol + ask_vol
        if denom > 0:
            microprice = (bid * ask_vol + ask * bid_vol) / denom
        else:
            microprice = (bid + ask) / 2

        pos = state.position.get(symbol, 0)
        half_spread = (ask - bid) / 2
        padding = MM_QUOTE_PADDING.get(symbol, 0)

        ar1_coef = MM_AR1_SHIFT.get(symbol, 0.0)
        ar1_shift = 0.0
        if ar1_coef:
            last_mid_key = f"last_mid_{symbol}"
            last_mid = td.get(last_mid_key)
            if last_mid is not None:
                last_ret = microprice - last_mid
                ar1_shift = -ar1_coef * last_ret
            td[last_mid_key] = microprice

        bid_px = round(microprice + ar1_shift - half_spread - padding)
        ask_px = round(microprice + ar1_shift + half_spread + padding)
        if bid_px >= ask:
            bid_px = ask - 1
        if ask_px <= bid:
            ask_px = bid + 1
        if bid_px >= ask_px:
            return

        buy_qty = LIMIT - pos
        sell_qty = LIMIT + pos

        tox = TOXICITY_FILTERS.get(symbol)
        if tox is not None and denom > 0:
            imb = bid_vol / denom
            for low, high, side in tox:
                if low <= imb < high:
                    if side == "BUY":
                        buy_qty = 0
                    elif side == "SELL":
                        sell_qty = 0

        orders: list[Order] = []
        if buy_qty > 0:
            orders.append(Order(symbol, bid_px, buy_qty))
        if sell_qty > 0:
            orders.append(Order(symbol, ask_px, -sell_qty))
        if orders:
            result.setdefault(symbol, []).extend(orders)
