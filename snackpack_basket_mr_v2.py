"""SNACKPACK triplet-vs-pair basket MR with env-var thresholds for sweeping."""
import os
try:
    from datamodel import Order, TradingState
except ImportError:
    from prosperity3bt.datamodel import Order, TradingState


TRIPLET = ("SNACKPACK_PISTACHIO", "SNACKPACK_RASPBERRY", "SNACKPACK_STRAWBERRY")
COMPLEMENT = ("SNACKPACK_CHOCOLATE", "SNACKPACK_VANILLA")
ALL_LEGS = TRIPLET + COMPLEMENT

BETA = -2
INTERCEPT = 70_160
SPREAD_SIGMA = 174.0
ENTRY_Z = float(os.environ.get("ENTRY", "1.5"))
EXIT_Z  = float(os.environ.get("EXIT", "0.3"))


class Trader:
    MAX_POSITION = 10

    def run(self, state):
        result = {}
        bids, asks, mids = {}, {}, {}
        for p in ALL_LEGS:
            od = state.order_depths.get(p)
            if od is None or not od.buy_orders or not od.sell_orders:
                return result, 0, ""
            bids[p] = max(od.buy_orders.keys())
            asks[p] = min(od.sell_orders.keys())
            mids[p] = (bids[p] + asks[p]) / 2.0

        sum_T = sum(mids[p] for p in TRIPLET)
        sum_C = sum(mids[p] for p in COMPLEMENT)
        spread = sum_T - BETA * sum_C - INTERCEPT
        z = spread / SPREAD_SIGMA

        cur_units = state.position.get(TRIPLET[0], 0)
        max_units = self.MAX_POSITION // abs(BETA)

        target = cur_units
        if z > ENTRY_Z:
            target = -max_units
        elif z < -ENTRY_Z:
            target = +max_units
        elif (cur_units > 0 and z >= -EXIT_Z) or (cur_units < 0 and z <= EXIT_Z):
            target = 0

        if target == cur_units:
            return result, 0, ""

        target_pos = {p: target for p in TRIPLET}
        for p in COMPLEMENT:
            target_pos[p] = target * abs(BETA)

        for p in ALL_LEGS:
            cur = state.position.get(p, 0)
            delta = target_pos[p] - cur
            if delta == 0:
                continue
            if delta > 0:
                qty = min(delta, self.MAX_POSITION - cur)
                if qty > 0:
                    result.setdefault(p, []).append(Order(p, asks[p], qty))
            else:
                qty = max(delta, -self.MAX_POSITION - cur)
                if qty < 0:
                    result.setdefault(p, []).append(Order(p, bids[p], qty))
        return result, 0, ""
