"""SQUARE TT × MA_SLOW sweep — biggest Day 4 loser, target for tuning.

Currently SQUARE is TT=40, MS=40. We test wider grid to see if there's
a better setting that catches the Day-4 loss without killing Days 2-3.
"""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_sq_sweep.py"

TREND_THRESHOLDS = [15, 20, 25, 30, 40, 50]
TREND_MA_SLOWS = [20, 40, 100, 200]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

OLD_SQUARE_BLOCK = '''            "MICROCHIP_SQUARE": {
                "SKEW_FACTOR": 0.25,
                "MIN_DEALER_SPREAD": 3,
                "MAX_DEALER_SPREAD": 15,
                "PIN_TIMEOUT_TICKS": 5,
                "TREND_MA_FAST": 10,
                "TREND_MA_SLOW": 40,
                "TREND_THRESHOLD": 40,
                "CLIP_SIZE": 2,
            },'''


def make_block(ms, tt):
    return f'''            "MICROCHIP_SQUARE": {{
                "SKEW_FACTOR": 0.25,
                "MIN_DEALER_SPREAD": 3,
                "MAX_DEALER_SPREAD": 15,
                "PIN_TIMEOUT_TICKS": 5,
                "TREND_MA_FAST": 10,
                "TREND_MA_SLOW": {ms},
                "TREND_THRESHOLD": {tt},
                "CLIP_SIZE": 2,
            }},'''


def run(ms, tt):
    if OLD_SQUARE_BLOCK not in TEMPLATE:
        raise RuntimeError("SQUARE block not found")
    src = TEMPLATE.replace(OLD_SQUARE_BLOCK, make_block(ms, tt))
    TMP.write_text(src)
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    sq_per_day = [int(x.replace(",", "")) for x in re.findall(r"MICROCHIP_SQUARE: (-?[\d,]+)", out)]
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    final_total = int(totals[-1].replace(",", "")) if totals else None
    sq_total = sum(sq_per_day)
    return sq_total, final_total, sq_per_day


print(f"SQUARE sweep: {len(TREND_MA_SLOWS)}×{len(TREND_THRESHOLDS)} = {len(TREND_MA_SLOWS)*len(TREND_THRESHOLDS)} backtests")
print(f"Baseline: SQUARE = $8,481, combined = $96,122 (current MS=40, TT=40)\n")

results = {}
for ms in TREND_MA_SLOWS:
    for tt in TREND_THRESHOLDS:
        sq, comb, per_day = run(ms, tt)
        results[(ms, tt)] = (sq, comb, per_day)
        print(f"  MS={ms:>3}  TT={tt:>3}  SQ=${sq:>+8,}  combined=${comb:>+8,}  d2/d3/d4={per_day[0]:>+6,},{per_day[1]:>+6,},{per_day[2]:>+6,}")

if TMP.exists():
    TMP.unlink()

print("\n" + "=" * 80)
print("MATRIX — SQUARE-only PnL contribution")
print("=" * 80)
print("           " + "  ".join(f"TT={t:>3}" for t in TREND_THRESHOLDS))
for ms in TREND_MA_SLOWS:
    row = [f"MS={ms:>3} "]
    for tt in TREND_THRESHOLDS:
        sq, _, _ = results[(ms, tt)]
        row.append(f"${sq:>+7,}")
    print("  ".join(row))

print("\nMATRIX — Combined PnL")
print("=" * 80)
print("           " + "  ".join(f"TT={t:>3}" for t in TREND_THRESHOLDS))
for ms in TREND_MA_SLOWS:
    row = [f"MS={ms:>3} "]
    for tt in TREND_THRESHOLDS:
        _, comb, _ = results[(ms, tt)]
        row.append(f"${comb:>+7,}")
    print("  ".join(row))

flat = sorted([(ms, tt, sq, comb) for (ms, tt), (sq, comb, _) in results.items()], key=lambda x: -x[3])
print("\nTop 5 by combined PnL:")
for ms, tt, sq, comb in flat[:5]:
    print(f"  MS={ms:<3} TT={tt:<3}  SQ=${sq:+,}  combined=${comb:+,}")
print("\nBottom 5:")
for ms, tt, sq, comb in flat[-5:]:
    print(f"  MS={ms:<3} TT={tt:<3}  SQ=${sq:+,}  combined=${comb:+,}")
