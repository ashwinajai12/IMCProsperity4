"""TRIANGLE TT × MA_SLOW sweep — Day 2 −$2,743 target. Sharpe 0.19 (worst)."""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_tri_sweep.py"

TREND_THRESHOLDS = [15, 20, 25, 30, 40, 50]
TREND_MA_SLOWS = [20, 40, 100, 200]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

OLD_BLOCK = '''            "MICROCHIP_TRIANGLE": {
                "SKEW_FACTOR": 0.25,
                "MIN_DEALER_SPREAD": 3,
                "MAX_DEALER_SPREAD": 15,
                "PIN_TIMEOUT_TICKS": 5,
                "TREND_MA_FAST": 10,
                "TREND_MA_SLOW": 40,
                "TREND_THRESHOLD": 30,
                "CLIP_SIZE": 2,
            },'''


def make_block(ms, tt):
    return f'''            "MICROCHIP_TRIANGLE": {{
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
    if OLD_BLOCK not in TEMPLATE:
        raise RuntimeError("TRIANGLE block not found")
    TMP.write_text(TEMPLATE.replace(OLD_BLOCK, make_block(ms, tt)))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    pd = [int(x.replace(",", "")) for x in re.findall(r"MICROCHIP_TRIANGLE: (-?[\d,]+)", out)]
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    fin = int(totals[-1].replace(",", "")) if totals else None
    return sum(pd), fin, pd


print(f"TRIANGLE sweep: {len(TREND_MA_SLOWS)}×{len(TREND_THRESHOLDS)} = {len(TREND_MA_SLOWS)*len(TREND_THRESHOLDS)} backtests")
print(f"Baseline: TRI = $1,453 (d2/d3/d4 = -2,743/+650/+3,546), combined = $104,040\n")

results = {}
for ms in TREND_MA_SLOWS:
    for tt in TREND_THRESHOLDS:
        rt, comb, per = run(ms, tt)
        results[(ms, tt)] = (rt, comb, per)
        print(f"  MS={ms:>3}  TT={tt:>3}  TRI=${rt:>+7,}  combined=${comb:>+8,}  d2/d3/d4={per[0]:>+6,},{per[1]:>+6,},{per[2]:>+6,}")

if TMP.exists(): TMP.unlink()

print("\n" + "=" * 90)
flat = []
for (ms, tt), (rt, comb, per) in results.items():
    rng = max(per) - min(per)
    flat.append((ms, tt, rt, comb, per, rng))

flat.sort(key=lambda x: -x[3])
print("Top 8 by combined PnL:")
print(f"  {'config':<14}  {'TRI':>9}  {'d2':>8}  {'d3':>8}  {'d4':>8}  {'range':>7}  combined")
for ms, tt, rt, comb, per, rng in flat[:8]:
    print(f"  MS={ms:<3} TT={tt:<3}     ${rt:>+7,}  ${per[0]:>+7,}  ${per[1]:>+7,}  ${per[2]:>+7,}  ${rng:>6,}  ${comb:+,}")

flat.sort(key=lambda x: x[5])
print("\nTop 8 by smallest day-to-day range (positive total only):")
shown = 0
for ms, tt, rt, comb, per, rng in flat:
    if rt > 0 and shown < 8:
        print(f"  MS={ms:<3} TT={tt:<3}     ${rt:>+7,}  ${per[0]:>+7,}  ${per[1]:>+7,}  ${per[2]:>+7,}  ${rng:>6,}  ${comb:+,}")
        shown += 1

flat.sort(key=lambda x: -min(x[4]))
print("\nTop 8 by best worst-day:")
for ms, tt, rt, comb, per, rng in flat[:8]:
    print(f"  MS={ms:<3} TT={tt:<3}     ${rt:>+7,}  ${per[0]:>+7,}  ${per[1]:>+7,}  ${per[2]:>+7,}  ${rng:>6,}  ${comb:+,}")
