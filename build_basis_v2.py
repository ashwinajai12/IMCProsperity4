"""
Build 514793_basis_v2.py: cleanup of 514793_basis.py

Changes:
  1. Drop TOD breakpoints (333_333 / 666_666) — use single values
     - VEF inventory skew: -0.4 (avg of -0.3/-0.5)
     - VEF OBI scale: 5.0 (avg of 3.0/7.0; matches the OBI_SCALE_VEF constant)
     - M14 HG signal scale: 1.0 (avg of 0.5/1.5)
     - EWMA V5000 skew: -0.3 (avg of -0.1/-0.5)
  2. Online σ tracking for V5200/V5300/V5400/V5500
     - Initialize from MARK22_SIGMA_PASSIVE_BASE (current static values)
     - Each tick, compute implied σ from observed Mark 22 trades, EMA-update
     - Use dynamic σ in passive ask pricing
     - Fall back to static + slope formula if dynamic disabled or no samples
  3. Add value-categorization header documenting each constant
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_FILE = ROOT / "514793_basis.py"
OUT_FILE = ROOT / "514793_basis_v2.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"

src = SRC_FILE.read_text()

# ── 1) Drop TOD on VEF OBI scale ─────────────────────────────────────────
TOD_OBI_OLD = '''        _ts_obi = state.timestamp % 1_000_000
        if _ts_obi < 333_333 or _ts_obi >= 666_666:
            _obi_vef_scale = 3.0
        else:
            _obi_vef_scale = 7.0'''
TOD_OBI_NEW = '''        # TOD removed (Stage 2 EDA: rate is uniform within day)
        _obi_vef_scale = OBI_SCALE_VEF  # single value (=5.0)'''
src = src.replace(TOD_OBI_OLD, TOD_OBI_NEW, 1)
assert "TOD removed" in src

# ── 2) Drop TOD on M14 HG signal scale ───────────────────────────────────
TOD_M14_OLD = '''                _ts_m14 = state.timestamp % 1_000_000
                if _ts_m14 < 333_333 or _ts_m14 >= 666_666:
                    _m14_scale_tod = 0.5
                else:
                    _m14_scale_tod = 1.5'''
TOD_M14_NEW = '''                # TOD removed (Stage 2 EDA: rate is uniform within day)
                _m14_scale_tod = 1.0  # single value (avg of prior 0.5/1.5)'''
src = src.replace(TOD_M14_OLD, TOD_M14_NEW, 1)
assert "TOD removed (Stage 2 EDA: rate is uniform within day)\n                _m14_scale_tod" in src

# ── 3) Drop TOD on VEF inventory skew ────────────────────────────────────
TOD_VEF_SKEW_OLD = '''            # Time-of-day adaptive VEF skew: stronger negative in mid-day (peak drift) +$542
            _ts = state.timestamp % 1_000_000
            if _ts < 333_333 or _ts >= 666_666:
                skew_to_use = -0.3  # early/late: mild negative
            else:
                skew_to_use = -0.5  # mid-day: stronger'''
TOD_VEF_SKEW_NEW = '''            # TOD removed (Stage 2 EDA: rate is uniform within day)
            skew_to_use = -0.4  # single value (avg of prior -0.3/-0.5)'''
src = src.replace(TOD_VEF_SKEW_OLD, TOD_VEF_SKEW_NEW, 1)
assert "TOD removed (Stage 2 EDA: rate is uniform within day)\n            skew_to_use" in src

# ── 4) Drop TOD on EWMA V5000 skew ───────────────────────────────────────
TOD_EWMA_OLD = '''        if sym == "VEV_5000":
            _ts_e = state.timestamp % 1_000_000
            if _ts_e < 333_333 or _ts_e >= 666_666:
                _ewma_skew = -0.1
            else:
                _ewma_skew = -0.5
        else:
            _ewma_skew = EWMA_INVENTORY_SKEW'''
TOD_EWMA_NEW = '''        # TOD removed (Stage 2 EDA: rate is uniform within day)
        if sym == "VEV_5000":
            _ewma_skew = -0.3  # single value (avg of prior -0.1/-0.5)
        else:
            _ewma_skew = EWMA_INVENTORY_SKEW'''
src = src.replace(TOD_EWMA_OLD, TOD_EWMA_NEW, 1)
assert "_ewma_skew = -0.3" in src

# ── 5) Add online σ tracking infrastructure ──────────────────────────────
# Add a constant flag and α
SIGMA_CONST_ANCHOR = "MARK22_SIGMA_PASSIVE_SLOPE = 0.015"
SIGMA_CONST_NEW = '''MARK22_SIGMA_PASSIVE_SLOPE = 0.015  # legacy, used as fallback only

# Online σ tracking: each Mark 22 sell on V5200/V5300/V5400/V5500 updates
# rolling EMA σ per strike. Replaces static + day-drift formula.
ENABLE_DYNAMIC_SIGMA = True
DYNAMIC_SIGMA_ALPHA = 0.05  # EMA weight on each new implied σ observation'''
src = src.replace(SIGMA_CONST_ANCHOR, SIGMA_CONST_NEW, 1)
assert "ENABLE_DYNAMIC_SIGMA" in src

# ── 6) Add online σ update logic in run() ────────────────────────────────
# Insert after basis Z computation block (which ends with v4k_basis_shift assignment)
SIGMA_UPDATE_ANCHOR = '''        elif basis_z < -_z_thr:
            v4k_basis_shift = +BASIS_V4K_SHIFT_TICKS
            vef_basis_shift = -BASIS_VEF_SHIFT_TICKS'''
SIGMA_UPDATE_NEW = '''        elif basis_z < -_z_thr:
            v4k_basis_shift = +BASIS_V4K_SHIFT_TICKS
            vef_basis_shift = -BASIS_VEF_SHIFT_TICKS

        # ── Online σ tracking for TRADE_STRIKES (V5200-V5500) ───────────
        # Each Mark 22 sell observation contributes an implied-σ data point.
        # EMA-update the dynamic σ estimate per strike.
        sigma_dyn: Dict[str, float] = td.get("sigma_dyn", {})
        if ENABLE_DYNAMIC_SIGMA:
            for _K in [5200, 5300, 5400, 5500]:
                _sym = f"VEV_{_K}"
                _trades = (state.market_trades or {}).get(_sym, [])
                for _t in _trades:
                    if getattr(_t, "seller", "") != "Mark 22":
                        continue
                    _price = getattr(_t, "price", None)
                    if _price is None or _price <= 0:
                        continue
                    _iv = implied_vol(_price, S, _K, T)
                    if _iv is None or not (0.10 < _iv < 0.80):
                        continue
                    _key = str(_K)
                    _prev = sigma_dyn.get(_key, MARK22_SIGMA_PASSIVE_BASE.get(_K, 0.294))
                    sigma_dyn[_key] = (1 - DYNAMIC_SIGMA_ALPHA) * _prev + DYNAMIC_SIGMA_ALPHA * _iv
        td["sigma_dyn"] = sigma_dyn'''
src = src.replace(SIGMA_UPDATE_ANCHOR, SIGMA_UPDATE_NEW, 1)
assert "sigma_dyn" in src

# ── 7) Use sigma_dyn in _trade_option (passive ask placement) ────────────
# The static formula:
#   sigma_p = MARK22_SIGMA_PASSIVE_BASE.get(K, sigma) + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T)
# Replace with: use td["sigma_dyn"][K] if available, else fallback to static formula.

# We need td accessible in _trade_option. Already passed via td=td in the call.
# Replace the σ_p computation in the passive sell section.

PASSIVE_SIGMA_OLD = '''        tte_from_T = T * 365.0
        sigma_p = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                   + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T))'''
PASSIVE_SIGMA_NEW = '''        tte_from_T = T * 365.0
        # Online σ if available, else fallback to static + day-drift formula
        if ENABLE_DYNAMIC_SIGMA and td is not None:
            _sd = td.get("sigma_dyn", {})
            sigma_p = _sd.get(str(K), None)
            if sigma_p is None:
                sigma_p = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                           + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T))
        else:
            sigma_p = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                       + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T))'''
src = src.replace(PASSIVE_SIGMA_OLD, PASSIVE_SIGMA_NEW, 1)
assert "Online σ if available" in src

# Same for close_mode block
CLOSE_SIGMA_OLD = '''            tte_from_T_cm = T * 365.0
            sigma_p_cm = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                          + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T_cm))'''
CLOSE_SIGMA_NEW = '''            tte_from_T_cm = T * 365.0
            if ENABLE_DYNAMIC_SIGMA and td is not None:
                _sd_cm = td.get("sigma_dyn", {})
                sigma_p_cm = _sd_cm.get(str(K), None)
                if sigma_p_cm is None:
                    sigma_p_cm = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                                  + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T_cm))
            else:
                sigma_p_cm = (MARK22_SIGMA_PASSIVE_BASE.get(K, sigma)
                              + MARK22_SIGMA_PASSIVE_SLOPE * max(0.0, 5.0 - tte_from_T_cm))'''
src = src.replace(CLOSE_SIGMA_OLD, CLOSE_SIGMA_NEW, 1)
assert "Online σ" in src or "_sd_cm" in src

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

print(f"=== 514793_basis_v2.py ===")
if days:
    print(f"Per-day: d1=${days[0]:,} d2=${days[1]:,} d3=${days[2]:,}")
print(f"GRAND:   ${grand:,}  (vs 514793_basis $437,704, Δ={grand-437704:+,})")
print(f"\nPer-product:")
for p in products:
    print(f"  {p:25s}  ${per[p]:>+10,}")

if err.strip():
    print(f"\n--- stderr ---\n{err[:800]}")
