"""SNACKPACK triplet-vs-pair basket mean reversion.

Trade the spread = (PIST + RASP + STRAW) + 2·(CHOC + VAN) − 70_000
(β rounded from −1.99 to −2; using `spread = y − β·x` so −(−2) = +2).

When spread > +entry σ:  SHORT — sell triplet legs, sell complement legs (with 2x weight).
When spread < −entry σ:  LONG  — buy  triplet legs, buy  complement legs (with 2x weight).
Exit when |spread| < exit σ.

Position cap: 10/leg → max 5 spread units (CHOC/VAN bind at 2·units ≤ 10).
Aggressive execution: cross the L1 spread to enter/exit (IOC equivalent).
"""
import math

try:
    from datamodel import Order, TradingState
except ImportError:
    from prosperity3bt.datamodel import Order, TradingState


TRIPLET = ("SNACKPACK_PISTACHIO", "SNACKPACK_RASPBERRY", "SNACKPACK_STRAWBERRY")
COMPLEMENT = ("SNACKPACK_CHOCOLATE", "SNACKPACK_VANILLA")
ALL_LEGS = TRIPLET + COMPLEMENT

BETA = -2  # OLS β rounded from −1.99
INTERCEPT = 70_160  # makes spread average ≈ 0
SPREAD_SIGMA = 174.0  # from pooled fit
ENTRY_Z = 1.5
EXIT_Z = 0.3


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

        # Detect current spread units from PIST position (representative triplet leg)
        cur_units = state.position.get(TRIPLET[0], 0)

        # Max units before per-leg cap binds (CHOC/VAN at 2x are tightest)
        max_units = self.MAX_POSITION // abs(BETA)  # = 5

        # Decision
        target = cur_units
        if z > ENTRY_Z:
            target = -max_units  # spread is rich → short it
        elif z < -ENTRY_Z:
            target = +max_units  # spread is cheap → long it
        elif (cur_units > 0 and z >= -EXIT_Z) or (cur_units < 0 and z <= EXIT_Z):
            target = 0  # close

        if target == cur_units:
            return result, 0, ""

        # Convert target spread units to per-leg target positions
        # Long spread = +1 of each triplet, +|β| of each complement
        target_pos = {}
        for p in TRIPLET:
            target_pos[p] = target * 1
        for p in COMPLEMENT:
            target_pos[p] = target * abs(BETA)  # = 2 * target

        # Place crossing orders to hit target
        for p in ALL_LEGS:
            cur = state.position.get(p, 0)
            delta = target_pos[p] - cur
            if delta == 0:
                continue
            if delta > 0:
                # Need to buy — lift ask
                qty = min(delta, self.MAX_POSITION - cur)
                if qty > 0:
                    result.setdefault(p, []).append(Order(p, asks[p], qty))
            else:
                qty = max(delta, -self.MAX_POSITION - cur)  # negative
                if qty < 0:
                    result.setdefault(p, []).append(Order(p, bids[p], qty))

        return result, 0, ""
