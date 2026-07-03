"""No-op trader to validate the backtester is wired for R5 data. Posts no orders."""
try:
    from datamodel import TradingState, Order
except ImportError:
    from prosperity3bt.datamodel import TradingState, Order


class Trader:
    def run(self, state: TradingState):
        result: dict[str, list[Order]] = {prod: [] for prod in state.order_depths}
        return result, 0, ""
