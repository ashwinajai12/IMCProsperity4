"""
Integrate basis Z-score (trade-price) as fair-value shift into 514793_tailbid_3tier.py.

Mechanism:
  - Track last trade price for V4000 and VEF from state.market_trades
  - Maintain rolling 100-tick basis history
  - Compute Z = (current_basis - rolling_mean) / rolling_std
  - When |Z| > z_threshold:
      v4k_basis_shift moves V4000 fair (toward selling/buying)
      vef_basis_shift moves VEF fair (opposite direction = hedge)
  - Mark 67 active on VEF → raise z_threshold from 2 to 3 (don't fight whale)
  - All passive — no market orders, no spread paid
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_FILE = ROOT / "514793_tailbid_3tier.py"
OUT_FILE = ROOT / "514793_basis.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"

src = SRC_FILE.read_text()

# 1) Add basis tracking constants (after MARK67_BIAS section)
CONST_INSERT_ANCHOR = "MARK55_DECAY           = 0.85 # EMA decay for running Mark 55 net signal"
CONST_INSERT = """MARK55_DECAY           = 0.85 # EMA decay for running Mark 55 net signal

# Basis Z-score (trade-price V4000 vs VEF)
BASIS_HISTORY_LEN      = 100   # rolling window for mean/std
BASIS_MIN_HISTORY      = 20    # need at least this many ticks before trading
BASIS_Z_THRESHOLD      = 2.0   # |Z| > this triggers fair shift
BASIS_Z_THRESHOLD_M67  = 3.0   # raised threshold when Mark 67 active on VEF
BASIS_V4K_SHIFT_TICKS  = 3.0   # fair shift on V4000 (opposite to Z direction)
BASIS_VEF_SHIFT_TICKS  = 1.0   # fair shift on VEF (same direction as Z, for hedge)
BASIS_NUDGE_TTL        = 50    # ticks Mark 67 nudge persists
"""
src = src.replace(CONST_INSERT_ANCHOR, CONST_INSERT, 1)
assert "BASIS_HISTORY_LEN" in src

# 2) Add basis state read in run() — after td.get for round_day
TD_READ_ANCHOR = '        round_day: int = td.get("round_day", 1)'
TD_READ_NEW = '''        round_day: int = td.get("round_day", 1)
        # Basis Z state
        basis_history: list = td.get("basis_history", [])
        last_trade_v4k = td.get("last_trade_v4k", None)
        last_trade_vef = td.get("last_trade_vef", None)
        mark67_vef_ttl: int = max(0, td.get("mark67_vef_ttl", 0) - 1)'''
src = src.replace(TD_READ_ANCHOR, TD_READ_NEW, 1)
assert "basis_history" in src

# 3) Add basis computation block — after the Mark 14 HG signal section
# Locate the m14_hg_signal block end (the max(-5, min(5, ...)) clip)
BASIS_COMPUTE_ANCHOR = "        m14_hg_signal = max(-5.0, min(5.0, m14_hg_signal))"
BASIS_COMPUTE_NEW = """        m14_hg_signal = max(-5.0, min(5.0, m14_hg_signal))

        # ── Basis Z-score (trade-price V4000 vs VEF) ────────────────────────
        # Update last trade prices from market_trades
        for _t in (state.market_trades or {}).get("VEV_4000", []):
            last_trade_v4k = getattr(_t, "price", last_trade_v4k)
        for _t in (state.market_trades or {}).get("VELVETFRUIT_EXTRACT", []):
            last_trade_vef = getattr(_t, "price", last_trade_vef)
            # Mark 67 detection on VEF (buy side)
            if getattr(_t, "buyer", "") == "Mark 67":
                mark67_vef_ttl = BASIS_NUDGE_TTL

        # Compute basis if we have both trade prices
        basis_z = 0.0
        if last_trade_v4k is not None and last_trade_vef is not None:
            current_basis = last_trade_v4k - (last_trade_vef - 4000.0)
            basis_history.append(current_basis)
            if len(basis_history) > BASIS_HISTORY_LEN:
                basis_history = basis_history[-BASIS_HISTORY_LEN:]
            if len(basis_history) >= BASIS_MIN_HISTORY:
                _b_mean = sum(basis_history) / len(basis_history)
                _b_var = sum((x - _b_mean) ** 2 for x in basis_history) / len(basis_history)
                _b_std = max(0.5, _b_var ** 0.5)
                basis_z = (current_basis - _b_mean) / _b_std

        # Determine fair-value shifts based on Z and Mark 67 nudge
        _z_thr = BASIS_Z_THRESHOLD_M67 if mark67_vef_ttl > 0 else BASIS_Z_THRESHOLD
        v4k_basis_shift = 0.0
        vef_basis_shift = 0.0
        if basis_z > _z_thr:
            # Basis too high → V4000 expensive → sell-bias → lower V4000 fair, raise VEF
            v4k_basis_shift = -BASIS_V4K_SHIFT_TICKS
            vef_basis_shift = +BASIS_VEF_SHIFT_TICKS
        elif basis_z < -_z_thr:
            v4k_basis_shift = +BASIS_V4K_SHIFT_TICKS
            vef_basis_shift = -BASIS_VEF_SHIFT_TICKS"""
src = src.replace(BASIS_COMPUTE_ANCHOR, BASIS_COMPUTE_NEW, 1)
assert "v4k_basis_shift" in src

# 4) Apply VEF basis shift via mark_bias addition in VEF MM call
VEF_CALL_OLD = "                                       delta_bias=vef_obi_shift + m22_vef_signal + m14_vef_signal + m01_vef_signal + hg_obi_vef_bias)"
VEF_CALL_NEW = "                                       delta_bias=vef_obi_shift + m22_vef_signal + m14_vef_signal + m01_vef_signal + hg_obi_vef_bias + vef_basis_shift)"
src = src.replace(VEF_CALL_OLD, VEF_CALL_NEW, 1)
assert "vef_basis_shift)" in src

# 5) Add fair_shift parameter to _trade_synthetic_forward + use it for V4000
SYN_SIG_OLD = "    def _trade_synthetic_forward(self, state: TradingState, S: float, strike: int = 4000) -> List[Order]:"
SYN_SIG_NEW = "    def _trade_synthetic_forward(self, state: TradingState, S: float, strike: int = 4000, fair_shift: float = 0.0) -> List[Order]:"
src = src.replace(SYN_SIG_OLD, SYN_SIG_NEW, 1)
assert "fair_shift: float = 0.0" in src

SYN_FAIR_OLD = "        fair     = max(S - strike, 0.0)"
SYN_FAIR_NEW = "        fair     = max(S - strike, 0.0) + fair_shift"
src = src.replace(SYN_FAIR_OLD, SYN_FAIR_NEW, 1)
assert "+ fair_shift" in src

# 6) Pass v4k_basis_shift only to V4000 (not V4500) in dispatch
SYN_DISPATCH_OLD = '''        for syn_k in SYN_FORWARD_STRIKES:
            orders = self._trade_synthetic_forward(state, S, syn_k)'''
SYN_DISPATCH_NEW = '''        for syn_k in SYN_FORWARD_STRIKES:
            _syn_shift = v4k_basis_shift if syn_k == 4000 else 0.0
            orders = self._trade_synthetic_forward(state, S, syn_k, fair_shift=_syn_shift)'''
src = src.replace(SYN_DISPATCH_OLD, SYN_DISPATCH_NEW, 1)
assert "_syn_shift" in src

# 7) Save basis state to td
TD_SAVE_ANCHOR = '        td["m14_hg_ema"]  = m14_hg_ema'
TD_SAVE_NEW = '''        td["m14_hg_ema"]  = m14_hg_ema
        td["basis_history"] = basis_history
        td["last_trade_v4k"] = last_trade_v4k
        td["last_trade_vef"] = last_trade_vef
        td["mark67_vef_ttl"] = mark67_vef_ttl'''
src = src.replace(TD_SAVE_ANCHOR, TD_SAVE_NEW, 1)
assert "td[\"basis_history\"]" in src

OUT_FILE.write_text(src)
print(f"Wrote: {OUT_FILE}")

# Backtest
print(f"\nBacktesting on R4 days 1-3...\n")
cmd = [str(BT), str(OUT_FILE), "4-1", "4-2", "4-3", "--data", str(DATA),
       "--no-out", "--no-progress"]
proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
out = proc.stdout
err = proc.stderr

DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
if len(days) >= 4: grand = days[-1]; days = days[:-1]
else: grand = sum(days) if days else 0

products = ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT","VEV_4000","VEV_4500",
            "VEV_5000","VEV_5100","VEV_5200","VEV_5300","VEV_5400","VEV_5500",
            "VEV_6000","VEV_6500"]
per = {}
for p in products:
    rgx = re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)
    per[p] = sum(int(x.replace(",", "")) for x in rgx.findall(out))

print(f"=== 514793_basis.py ===")
if days:
    print(f"Per-day: d1=${days[0]:,} d2=${days[1]:,} d3=${days[2]:,}")
print(f"GRAND:   ${grand:,}  (vs 514793_tailbid_3tier $437,704, Δ={grand-437704:+,})")
print(f"\nKey product PnL:")
for p in ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT","VEV_4000","VEV_4500"]:
    print(f"  {p:25s}  ${per[p]:>+10,}")
print(f"  Other products (unchanged): " + ", ".join(f"{p.replace('VEV_','V')}:${per[p]}" for p in ["VEV_5000","VEV_5100","VEV_5200","VEV_5300","VEV_5400","VEV_5500","VEV_6000","VEV_6500"]))

if err.strip():
    print(f"\n--- stderr ---\n{err[:800]}")
