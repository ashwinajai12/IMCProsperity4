import json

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


class Trader:

    POSITION_LIMIT: dict[str, int] = {
        "ASH_COATED_OSMIUM":    80,
        "INTARIAN_PEPPER_ROOT": 80,
    }

    # INTA: hold max long, exit on downtrend
    INTA_MA_WINDOW   = 200   # ~1/5 of live session length
    INTA_EXIT_BUFFER = 30
    INTA_ENTER_BUFFER = 5

    def run(self, state: "TradingState") -> tuple[dict[str, list["Order"]], int, str]:
        result: dict[str, list[Order]] = {}

        td: dict = {}
        if state.traderData:
            try:
                td = json.loads(state.traderData)
            except (json.JSONDecodeError, ValueError):
                td = {}

        inta_mids: list[float] = td.get("inta_mids", [])
        inta_target: int = td.get("inta_target", self.POSITION_LIMIT["INTARIAN_PEPPER_ROOT"])

        for product, order_depth in state.order_depths.items():
            if product not in self.POSITION_LIMIT:
                continue

            if product == "INTARIAN_PEPPER_ROOT":
                if order_depth.buy_orders and order_depth.sell_orders:
                    best_bid = max(order_depth.buy_orders)
                    best_ask = min(order_depth.sell_orders)
                    if best_bid > 0 and best_ask > 0:
                        inta_mids.append((best_bid + best_ask) / 2)
                        if len(inta_mids) > self.INTA_MA_WINDOW:
                            inta_mids = inta_mids[-self.INTA_MA_WINDOW:]

            orders = self._trade(product, order_depth, state, inta_mids, inta_target)
            if orders:
                result[product] = orders

        if "INTARIAN_PEPPER_ROOT" in state.order_depths:
            limit = self.POSITION_LIMIT["INTARIAN_PEPPER_ROOT"]
            inta_target = self._inta_target(inta_mids, limit, inta_target)

        td["inta_mids"] = inta_mids
        td["inta_target"] = inta_target
        return result, 0, json.dumps(td)

    def _inta_target(self, mids: list[float], limit: int, prev: int) -> int:
        n = len(mids)
        if n < self.INTA_MA_WINDOW:
            return limit
        ma = sum(mids) / n
        cur = mids[-1]
        if prev == limit:
            return 0 if cur < ma - self.INTA_EXIT_BUFFER else limit
        else:
            return limit if cur > ma + self.INTA_ENTER_BUFFER else 0

    def _trade(self, product: str, order_depth: "OrderDepth", state: "TradingState",
               inta_mids: list[float], inta_target: int) -> list["Order"]:
        orders: list[Order] = []
        limit = self.POSITION_LIMIT[product]
        pos = state.position.get(product, 0)

        if not order_depth.buy_orders or not order_depth.sell_orders:
            return orders

        best_bid = max(order_depth.buy_orders)
        best_ask = min(order_depth.sell_orders)

        # ── ASH_COATED_OSMIUM ────────────────────────────────────────────────
        if product == "ASH_COATED_OSMIUM":
            fair = 10000

            # Takes: cross the spread when bot has positive-edge orders
            for ask_p, ask_v in sorted(order_depth.sell_orders.items()):
                if ask_p < fair:
                    qty = min(-ask_v, limit - pos)
                    if qty > 0:
                        orders.append(Order(product, ask_p, qty))
                        pos += qty
                else:
                    break

            for bid_p, bid_v in sorted(order_depth.buy_orders.items(), reverse=True):
                if bid_p > fair:
                    qty = min(bid_v, limit + pos)
                    if qty > 0:
                        orders.append(Order(product, bid_p, -qty))
                        pos -= qty
                else:
                    break

            # Two-level passive quotes; require min edge on sell side
            MIN_SELL_EDGE = 4  # skip low-edge passive sells (edge 1-3 risk short position)

            bid_cap = limit - pos
            if bid_cap > 0 and best_bid + 1 < fair and best_bid + 1 < best_ask:
                top = max(1, (bid_cap * 6) // 10)
                rest = bid_cap - top
                orders.append(Order(product, best_bid + 1, top))
                if rest > 0 and best_bid < fair and best_bid < best_ask - 1:
                    orders.append(Order(product, best_bid, rest))

            ask_cap = limit + pos
            if ask_cap > 0 and best_ask - 1 > fair + MIN_SELL_EDGE - 1 and best_ask - 1 > best_bid:
                top = max(1, (ask_cap * 6) // 10)
                rest = ask_cap - top
                orders.append(Order(product, best_ask - 1, -top))
                if rest > 0 and best_ask > fair + MIN_SELL_EDGE and best_ask > best_bid + 1:
                    orders.append(Order(product, best_ask, -rest))

            return orders

        # ── INTARIAN_PEPPER_ROOT ─────────────────────────────────────────────
        # Hold max long; exit on confirmed downtrend via MA
        target = inta_target
        buy_capacity  = max(0, target - pos)
        sell_capacity = max(0, pos - target)

        if buy_capacity > 0:
            # Aggressive: take from best ask first, rest as passive bid
            qty = min(-order_depth.sell_orders[best_ask], buy_capacity)
            if qty > 0:
                orders.append(Order(product, best_ask, qty))
                buy_capacity -= qty
            if buy_capacity > 0:
                orders.append(Order(product, best_bid + 1, buy_capacity))

        elif sell_capacity > 0:
            # Unwind: sweep bids, then passive ask
            for bp, bv in sorted(order_depth.buy_orders.items(), reverse=True):
                q = min(bv, sell_capacity)
                if q > 0:
                    orders.append(Order(product, bp, -q))
                    sell_capacity -= q
                if sell_capacity <= 0:
                    break
            if sell_capacity > 0:
                orders.append(Order(product, best_ask - 1, -sell_capacity))

        return orders