import json

try:
    from datamodel import OrderDepth, TradingState, Order
except ModuleNotFoundError:
    class Order:
        def __init__(self, symbol, price, quantity):
            self.symbol   = symbol
            self.price    = price
            self.quantity = quantity

    class OrderDepth:
        def __init__(self):
            self.buy_orders  = {}
            self.sell_orders = {}

    class TradingState:
        def __init__(self):
            self.order_depths  = {}
            self.position      = {}
            self.own_trades    = {}
            self.market_trades = {}
            self.traderData    = ""


class Trader:

    POSITION_LIMIT: dict[str, int] = {
        "ASH_COATED_OSMIUM":    80,
        "INTARIAN_PEPPER_ROOT": 80,
    }

    INTA_MA_WINDOW   = 500
    INTA_EXIT_BUFFER = 50
    INTA_ENTER_BUFFER = 10

    # ADX-gated adverse-selection overlay on the regime quoter.
    # Why: ADX>25 marks windows where mean-reversion temporarily breaks down
    # and resting quotes get picked off one-sidedly. Response: widen passive
    # ladder by 1 tick and shrink position cap to 64 until ADX falls under 20.
    ADX_PERIOD           = 100
    ADX_HIGH_THRESHOLD   = 25
    ADX_LOW_THRESHOLD    = 20
    ADX_TIGHT_LIMIT      = 64    # 0.8 × 80 — sweep-validated peak mean PnL
    ADX_SPREAD_WIDEN     = 1     # extra ticks of edge required on passive quotes

    def bid(self) -> int:
        return 8000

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
        adx_state: dict = td.get("adx_state", {})
        adx_regime: int = td.get("adx_regime", 0)

        for product, order_depth in state.order_depths.items():
            if product not in self.POSITION_LIMIT:
                continue

            if product == "INTARIAN_PEPPER_ROOT":
                if order_depth.buy_orders and order_depth.sell_orders:
                    best_bid = max(order_depth.buy_orders)
                    best_ask = min(order_depth.sell_orders)
                    if best_bid > 0 and best_ask > 0:
                        mid = (best_bid + best_ask) / 2
                        inta_mids.append(mid)
                        if len(inta_mids) > self.INTA_MA_WINDOW:
                            inta_mids = inta_mids[-self.INTA_MA_WINDOW:]

            if product == "ASH_COATED_OSMIUM":
                if order_depth.buy_orders and order_depth.sell_orders:
                    best_bid = max(order_depth.buy_orders)
                    best_ask = min(order_depth.sell_orders)
                    if best_bid > 0 and best_ask > 0:
                        adx = self._update_adx(
                            adx_state, best_ask, best_bid, (best_bid + best_ask) / 2
                        )
                        if adx > self.ADX_HIGH_THRESHOLD:
                            adx_regime = 1
                        elif adx < self.ADX_LOW_THRESHOLD:
                            adx_regime = 0

            orders = self._trade(product, order_depth, state, inta_mids, inta_target, adx_regime)
            if orders:
                result[product] = orders

        if "INTARIAN_PEPPER_ROOT" in state.order_depths:
            limit = self.POSITION_LIMIT["INTARIAN_PEPPER_ROOT"]
            inta_target = self._inta_target_position(inta_mids, limit, inta_target)

        td["inta_mids"]  = inta_mids
        td["inta_target"] = inta_target
        td["adx_state"]  = adx_state
        td["adx_regime"] = adx_regime
        return result, 0, json.dumps(td)

    def _inta_target_position(self, inta_mids: list[float], limit: int,
                              prev_target: int) -> int:
        n = len(inta_mids)
        if n < self.INTA_MA_WINDOW:
            return limit

        ma = sum(inta_mids) / n
        current = inta_mids[-1]

        if prev_target == limit:
            if current < ma - self.INTA_EXIT_BUFFER:
                return 0
            return limit
        else:
            if current > ma + self.INTA_ENTER_BUFFER:
                return limit
            return 0

    def _update_adx(self, st: dict, high: float, low: float, close: float) -> float:
        N = self.ADX_PERIOD
        prev_close = st.get("pc")
        if prev_close is None:
            st["ph"] = high; st["pl"] = low; st["pc"] = close
            st["str"] = 0.0; st["spdm"] = 0.0; st["smdm"] = 0.0
            st["adx"] = 0.0; st["n"] = 1
            st["dxc"] = 0; st["dxs"] = 0.0
            return 0.0

        prev_high = st["ph"]; prev_low = st["pl"]
        tr  = max(high - low, abs(high - prev_close), abs(low - prev_close))
        up  = high - prev_high
        dn  = prev_low - low
        pdm = up if (up > dn and up > 0) else 0.0
        mdm = dn if (dn > up and dn > 0) else 0.0

        n = st["n"] + 1
        if n <= N + 1:
            st["str"]  += tr
            st["spdm"] += pdm
            st["smdm"] += mdm
        else:
            st["str"]  = st["str"]  - st["str"]  / N + tr
            st["spdm"] = st["spdm"] - st["spdm"] / N + pdm
            st["smdm"] = st["smdm"] - st["smdm"] / N + mdm

        if n >= N + 1 and st["str"] > 0:
            pdi = 100.0 * st["spdm"] / st["str"]
            mdi = 100.0 * st["smdm"] / st["str"]
            s = pdi + mdi
            dx = 100.0 * abs(pdi - mdi) / s if s > 0 else 0.0
            if st["dxc"] < N:
                st["dxs"] += dx
                st["dxc"] += 1
                if st["dxc"] == N:
                    st["adx"] = st["dxs"] / N
            else:
                st["adx"] = (st["adx"] * (N - 1) + dx) / N

        st["ph"] = high; st["pl"] = low; st["pc"] = close; st["n"] = n
        return st["adx"]

    def _fair_value(self, product: str, order_depth: "OrderDepth") -> float | None:
        if product == "ASH_COATED_OSMIUM":
            return 10000

        if product == "INTARIAN_PEPPER_ROOT":
            if not order_depth.buy_orders or not order_depth.sell_orders:
                return None
            best_bid = max(order_depth.buy_orders)
            best_ask = min(order_depth.sell_orders)
            if best_bid <= 0 or best_ask <= 0:
                return None
            return (best_bid + best_ask) / 2

        return None

    def _trade(self, product: str, order_depth: "OrderDepth", state: "TradingState",
               inta_mids: list[float], inta_target: int = 0,
               adx_regime: int = 0) -> list["Order"]:
        orders: list[Order] = []
        fair = self._fair_value(product, order_depth)
        if fair is None or not order_depth.buy_orders or not order_depth.sell_orders:
            return orders

        limit = self.POSITION_LIMIT[product]
        pos   = state.position.get(product, 0)
        best_mkt_bid = max(order_depth.buy_orders)
        best_mkt_ask = min(order_depth.sell_orders)

        # ── ASH_COATED_OSMIUM: regime quoter with ADX adverse-selection gate ──
        if product == "ASH_COATED_OSMIUM":
            fair_int  = int(fair)
            trendy    = adx_regime == 1
            eff_limit = self.ADX_TIGHT_LIMIT if trendy else limit
            widen     = self.ADX_SPREAD_WIDEN if trendy else 0

            for ask_price, ask_vol in sorted(order_depth.sell_orders.items()):
                if ask_price < fair_int:
                    qty = min(-ask_vol, eff_limit - pos)
                    if qty > 0:
                        orders.append(Order(product, ask_price, qty))
                        pos += qty
                else:
                    break

            for bid_price, bid_vol in sorted(order_depth.buy_orders.items(), reverse=True):
                if bid_price > fair_int:
                    qty = min(bid_vol, eff_limit + pos)
                    if qty > 0:
                        orders.append(Order(product, bid_price, -qty))
                        pos -= qty
                else:
                    break

            skew_rate = 0.030 if abs(pos) > 50 else 0.012
            # Regime-based: bot-buying 500-600k+900k+ → lower asks; bot-selling 700-750k → raise bids
            ts_inday = state.timestamp % 1_000_000
            if (500_000 <= ts_inday < 600_000) or ts_inday >= 900_000:
                target_pos = -50
            elif 700_000 <= ts_inday < 750_000:
                target_pos = +80
            else:
                target_pos = 0
            skew    = -round((pos - target_pos) * skew_rate)
            top_bid = min(best_mkt_bid + 1, fair_int + max(0, skew) - 1) + skew
            bot_ask = max(best_mkt_ask - 1, fair_int + min(0, skew))     + skew
            bid_lvls = [p for p in [top_bid, top_bid-1, top_bid-2, top_bid-3]
                        if p < best_mkt_ask and p < fair_int - widen]
            ask_lvls = [p for p in [bot_ask, bot_ask+1, bot_ask+2, bot_ask+3]
                        if p > best_mkt_bid and p > fair_int + widen]
            self._post_ladder(orders, product, bid_lvls, ask_lvls, eff_limit, pos)
            return orders

        # ── INTARIAN_PEPPER_ROOT: adaptive trend-following ──────────────────
        target = inta_target
        buy_capacity = max(0, target - pos)
        sell_capacity = max(0, pos - target)

        if buy_capacity > 0:
            qty = min(-order_depth.sell_orders[best_mkt_ask], buy_capacity)
            if qty > 0:
                orders.append(Order(product, best_mkt_ask, qty))
                buy_capacity -= qty
            if buy_capacity > 0:
                orders.append(Order(product, best_mkt_bid + 1, buy_capacity))

        elif sell_capacity > 0:
            for bp, bv in sorted(order_depth.buy_orders.items(), reverse=True):
                q = min(bv, sell_capacity)
                if q > 0:
                    orders.append(Order(product, bp, -q))
                    sell_capacity -= q
                if sell_capacity <= 0:
                    break
            if sell_capacity > 0:
                orders.append(Order(product, best_mkt_ask - 1, -sell_capacity))

        return orders

    def _post_ladder(self, orders, product, bid_lvls, ask_lvls, limit, pos):
        bid_cap = max(0, limit - pos)
        ask_cap = max(0, limit + pos)
        self._concentrated(orders, product, bid_lvls, bid_cap, sign=+1)
        self._concentrated(orders, product, ask_lvls, ask_cap, sign=-1)

    def _concentrated(self, orders, product, lvls, cap, sign):
        if not lvls or cap <= 0:
            return
        n = len(lvls)
        if n == 1:
            orders.append(Order(product, lvls[0], sign * cap))
            return
        top = max(1, (cap * 6) // 10)
        remaining = cap - top
        tail = max(1, remaining // (n - 1))
        placed = top
        orders.append(Order(product, lvls[0], sign * top))
        for i in range(1, n):
            qty = tail if i < n - 1 else cap - placed - tail * (n - 2)
            if qty > 0:
                orders.append(Order(product, lvls[i], sign * qty))
                placed += qty
