"""
Build 514793_tailbid_3tier.py: tailbid + three-tier exit logic.

Tiers (highest to lowest priority):
  1. Trailing stop — if peak_bs > 5 and current_bs < 0.5 * peak_bs and bid >= 1,
     hit the bid aggressively. Locks in gains during retracement.
  2. Round-end forcing — in last 10% of day, hit bid at any bid >= 1.
                       — in last 20% of day, drop premium, offer at int(BS).
  3. Patient default — offer at int(BS) + 1 when BS > 1 (existing behavior).

State management: peak BS per strike persisted via traderData (td["opt_peaks"]).
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_FILE = ROOT / "eda_round4_hydrogel" / "514793.py"
OUT_FILE = ROOT / "514793_tailbid_3tier.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"

src = SRC_FILE.read_text()

# 1) Expand TRADE_STRIKES
src = re.sub(
    r"^TRADE_STRIKES\s*=\s*\[5200,\s*5300,\s*5400,\s*5500\][^\n]*$",
    "TRADE_STRIKES  = [5200, 5300, 5400, 5500, 6000, 6500]  # +deep wings (3-tier exit)",
    src, count=1, flags=re.M)
assert "5200, 5300, 5400, 5500, 6000, 6500" in src

# 2) Modify _trade_option signature to accept td
SIG_OLD = (
    "    def _trade_option(\n"
    "        self,\n"
    "        state: TradingState,\n"
    "        sym: str,\n"
    "        K: int,\n"
    "        S: float,\n"
    "        T: float,\n"
    "        m01_was_active: bool = False,\n"
    "        close_mode: bool = False,\n"
    "    ) -> List[Order]:"
)
SIG_NEW = (
    "    def _trade_option(\n"
    "        self,\n"
    "        state: TradingState,\n"
    "        sym: str,\n"
    "        K: int,\n"
    "        S: float,\n"
    "        T: float,\n"
    "        m01_was_active: bool = False,\n"
    "        close_mode: bool = False,\n"
    "        td: dict = None,\n"
    "    ) -> List[Order]:"
)
src = src.replace(SIG_OLD, SIG_NEW, 1)
assert "td: dict = None" in src

# 3) Update call site in run()
CALL_OLD = (
    "            orders = self._trade_option(state, sym, K, S, T,\n"
    "                                        m01_was_active=m01_active_last.get(sym, False),\n"
    "                                        close_mode=option_close_mode)"
)
CALL_NEW = (
    "            orders = self._trade_option(state, sym, K, S, T,\n"
    "                                        m01_was_active=m01_active_last.get(sym, False),\n"
    "                                        close_mode=option_close_mode,\n"
    "                                        td=td)"
)
src = src.replace(CALL_OLD, CALL_NEW, 1)
assert "td=td)" in src

# 4) Insert the deep-wing 3-tier bypass at top of _trade_option, after BBO check
ANCHOR = "        bb, ba = _best_bid_ask(depth)\n        if bb is None or ba is None:\n            return orders\n"
INSERT = '''        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return orders

        # ── Deep-wing tail bid + 3-tier exit (K >= 6000) ──────────────────
        # Asymmetric tail bet: pay $1 to lift the ask, hold for tail event.
        # Tier 1: trailing stop on 50% retrace from peak BS
        # Tier 2: round-end forcing in last 10-20% of day
        # Tier 3: patient offer at int(BS) + 1
        if K >= 6000:
            sigma_k = MARK22_SIGMA_BY_STRIKE.get(K, 0.245)
            fair_p_k = bs_call(S, K, T, sigma_k)

            # Track peak BS via td (persists across ticks)
            peak_bs = fair_p_k
            if td is not None:
                peaks = td.setdefault("opt_peaks", {})
                key = str(K)
                peak_bs = max(peaks.get(key, 0.0), fair_p_k)
                peaks[key] = peak_bs

            # ENTRY: bid at 1 (lift the ask) when we have buy_cap
            if buy_cap > 0:
                orders.append(Order(sym, 1, min(buy_cap, OPTION_PASSIVE_SIZE)))

            # EXIT logic — 3 tiers, first match wins
            if pos > 0 and sell_cap > 0:
                ts_in_day = state.timestamp % 1_000_000
                last_decile  = ts_in_day > 900_000   # last 10% of day
                last_quintile = ts_in_day > 800_000  # last 20% of day

                # Tier 1: trailing stop — peak retraced 50%, hit bid
                # Only fires if peak_bs > 5 (meaningful spike) AND bid >= 1.
                if peak_bs > 5.0 and fair_p_k < 0.5 * peak_bs and bb is not None and bb >= 1:
                    orders.append(Order(sym, bb, -min(sell_cap, pos)))
                    return orders

                # Tier 2a: last 10% of day — hit bid at any price >= 1
                if last_decile and bb is not None and bb >= 1:
                    orders.append(Order(sym, bb, -min(sell_cap, pos)))
                    return orders

                # Tier 2b: last 20% of day — drop premium, sell at int(BS)
                if last_quintile and fair_p_k > 1.0:
                    sell_px = max(1, int(fair_p_k))
                    orders.append(Order(sym, sell_px, -min(sell_cap, pos)))
                    return orders

                # Tier 3: patient default — offer at int(BS) + 1
                if fair_p_k > 1.0:
                    sell_px = int(fair_p_k) + 1
                    orders.append(Order(sym, sell_px, -min(sell_cap, pos)))

            return orders

'''
src = src.replace(ANCHOR, INSERT, 1)
assert "Deep-wing tail bid + 3-tier exit" in src

OUT_FILE.write_text(src)
print(f"Wrote: {OUT_FILE}")

# Backtest
print(f"\nBacktesting on R4 days 1-3...\n")
cmd = [str(BT), str(OUT_FILE), "4-1", "4-2", "4-3", "--data", str(DATA),
       "--no-out", "--no-progress"]
proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
out = proc.stdout

DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
if len(days) >= 4: grand = days[-1]; days = days[:-1]
else: grand = sum(days)

products = ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT","VEV_4000","VEV_4500",
            "VEV_5000","VEV_5100","VEV_5200","VEV_5300","VEV_5400","VEV_5500",
            "VEV_6000","VEV_6500"]
per = {}
for p in products:
    rgx = re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)
    per[p] = sum(int(x.replace(",", "")) for x in rgx.findall(out))

print(f"=== 514793_tailbid_3tier.py ===")
print(f"Per-day: d1=${days[0]:,} d2=${days[1]:,} d3=${days[2]:,}")
print(f"GRAND:   ${grand:,}  (vs 514793 baseline $438,605, Δ={grand-438605:+,})")
print(f"\nDeep wings:")
print(f"  VEV_6000: ${per['VEV_6000']:>+8,}")
print(f"  VEV_6500: ${per['VEV_6500']:>+8,}")
print(f"\nReference: tailbid (non-3tier) was -$901 grand, V6000/V6500 each -$450 local.")
print(f"Live tailbid was -$600 (V6000/V6500 each -$300).")

if proc.stderr:
    print(f"\n--- stderr (errors) ---\n{proc.stderr[:500]}")
