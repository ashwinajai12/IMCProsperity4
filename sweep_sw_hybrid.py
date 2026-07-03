"""SW (SOLAR_WINDS) hybrid-mode sweep: SKEW × TREND_MA_SLOW × TREND_THRESHOLD.

Dynamic dealer half-spread, CLIP=2, no SPREAD_WIDTH.
Other products held at locked values.
"""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_sw_sweep.py"

SKEW_FACTORS    = [0.0, 0.25, 0.5]
TREND_MA_SLOWS  = [40, 100, 200]
TREND_THRESHOLDS = [10, 15, 20]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

OLD_SW_BLOCK = '''            "GALAXY_SOUNDS_SOLAR_WINDS": {
                "SPREAD_WIDTH": 16.0,
                "SKEW_FACTOR": 0.25,
                "MIN_DEALER_SPREAD": 5,
                "MAX_DEALER_SPREAD": 17,
                "PIN_TIMEOUT_TICKS": 5,
                # Trend filter slightly more sensitive (TT=25) — max jumps only ~43.
                "TREND_MA_FAST": 10,
                "TREND_MA_SLOW": 40,
                "TREND_THRESHOLD": 25,
            },'''


def make_block(sk, ma_slow, tt):
    return f'''            "GALAXY_SOUNDS_SOLAR_WINDS": {{
                "SKEW_FACTOR": {sk},
                "MIN_DEALER_SPREAD": 5,
                "MAX_DEALER_SPREAD": 17,
                "PIN_TIMEOUT_TICKS": 5,
                "TREND_MA_FAST": 10,
                "TREND_MA_SLOW": {ma_slow},
                "TREND_THRESHOLD": {tt},
                "CLIP_SIZE": 2,
            }},'''


def run_one(sk, ma_slow, tt):
    if OLD_SW_BLOCK not in TEMPLATE:
        raise RuntimeError("SW block not found")
    src = TEMPLATE.replace(OLD_SW_BLOCK, make_block(sk, ma_slow, tt))
    TMP.write_text(src)
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    sw = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_SOLAR_WINDS: (-?[\d,]+)", out)]
    pr = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_PLANETARY_RINGS: (-?[\d,]+)", out)]
    bh = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_BLACK_HOLES: (-?[\d,]+)", out)]
    dm = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_DARK_MATTER: (-?[\d,]+)", out)]
    return sum(sw), sum(bh) + sum(dm) + sum(pr) + sum(sw), sw


print(f"SW hybrid sweep: {len(SKEW_FACTORS)}×{len(TREND_MA_SLOWS)}×{len(TREND_THRESHOLDS)} = {len(SKEW_FACTORS)*len(TREND_MA_SLOWS)*len(TREND_THRESHOLDS)} backtests\n")

results = {}
for sk in SKEW_FACTORS:
    for ms in TREND_MA_SLOWS:
        for tt in TREND_THRESHOLDS:
            sw_pnl, comb, per_day = run_one(sk, ms, tt)
            results[(sk, ms, tt)] = (sw_pnl, comb, per_day)
            print(f"  SK={sk:>4}  MS={ms:>4}  TT={tt:>3}  SW=${sw_pnl:>+8,}  comb=${comb:>+8,}  d2/d3/d4={per_day[0]:>+6,},{per_day[1]:>+6,},{per_day[2]:>+6,}")

if TMP.exists():
    TMP.unlink()

print("\n" + "=" * 72)
print("MATRIX BY SKEW — Combined PnL (rows MA_SLOW, cols TREND_THRESHOLD)")
print("=" * 72)
for sk in SKEW_FACTORS:
    print(f"\n  SKEW={sk}:")
    print("            " + "  ".join(f"TT={tt:>3}" for tt in TREND_THRESHOLDS))
    for ms in TREND_MA_SLOWS:
        row = [f"  MS={ms:>3} "]
        for tt in TREND_THRESHOLDS:
            _, comb, _ = results[(sk, ms, tt)]
            row.append(f"${comb:>+7,}")
        print("  ".join(row))

print("\nTop 5 by combined PnL:")
flat = sorted([(sk, ms, tt, sw, comb) for (sk, ms, tt), (sw, comb, _) in results.items()], key=lambda x: -x[4])
for sk, ms, tt, sw, comb in flat[:5]:
    print(f"  SK={sk}  MS={ms}  TT={tt}    SW=${sw:+,}  combined=${comb:+,}")
print("\nBottom 5:")
for sk, ms, tt, sw, comb in flat[-5:]:
    print(f"  SK={sk}  MS={ms}  TT={tt}    SW=${sw:+,}  combined=${comb:+,}")
