"""PISTACHIO 3D sweep: SPREAD_WIDTH × SKEW × CLIP."""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_pist_sweep.py"

SPREAD_WIDTHS = [13.0, 14.0, 15.0, 16.0, 17.0]
SKEW_FACTORS = [0.10, 0.25, 0.50]
CLIP_SIZES = [5, 8, 10]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

OLD = '''            "SNACKPACK_PISTACHIO": {
                # Spread-to-jump ratio 3.81 (best in family); low jump 4.18, spread 15.93.
                # Starting from CHOC/VAN template; will sweep PIN/SK based on its drift.
                "SPREAD_WIDTH": 16.0,
                "SKEW_FACTOR": 0.10,
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": 5,
            },'''


def make_block(sw, sk, clip):
    return f'''            "SNACKPACK_PISTACHIO": {{
                "SPREAD_WIDTH": {sw},
                "SKEW_FACTOR": {sk},
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": {clip},
            }},'''


def run(sw, sk, clip):
    if OLD not in TEMPLATE:
        raise RuntimeError("PISTACHIO block not found")
    TMP.write_text(TEMPLATE.replace(OLD, make_block(sw, sk, clip)))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    pd = [int(x.replace(",", "")) for x in re.findall(r"SNACKPACK_PISTACHIO: (-?[\d,]+)", out)]
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    fin = int(totals[-1].replace(",", "")) if totals else None
    return sum(pd), fin, pd


print(f"PISTACHIO sweep: {len(SPREAD_WIDTHS)}×{len(SKEW_FACTORS)}×{len(CLIP_SIZES)} = {len(SPREAD_WIDTHS)*len(SKEW_FACTORS)*len(CLIP_SIZES)} backtests")
print(f"Baseline: PIST=$7,479 (d2/d3/d4=+3,207/+3,030/+1,242), combined=$273,442\n")

results = {}
for sw in SPREAD_WIDTHS:
    for sk in SKEW_FACTORS:
        for clip in CLIP_SIZES:
            t, comb, per = run(sw, sk, clip)
            results[(sw, sk, clip)] = (t, comb, per)
            print(f"  SW={sw:>4}  SK={sk:.2f}  CLIP={clip:>2}  PIST=${t:>+7,}  d2/d3/d4={per[0]:>+5,},{per[1]:>+5,},{per[2]:>+5,}  combined=${comb:+,}")

if TMP.exists():
    TMP.unlink()

print("\n" + "=" * 80)
flat = sorted([(sw, sk, clip, t, comb, per) for (sw, sk, clip), (t, comb, per) in results.items()], key=lambda x: -x[4])
print("TOP 10 BY COMBINED PnL:")
for sw, sk, clip, t, comb, per in flat[:10]:
    rng = max(per) - min(per)
    print(f"  SW={sw:<4} SK={sk:.2f} CLIP={clip:<2}    PIST=${t:>+7,}  d2/d3/d4={per[0]:>+6,},{per[1]:>+6,},{per[2]:>+6,}  range=${rng:>5,}  combined=${comb:+,}")

flat_pos = [x for x in flat if x[3] > 0]
flat_pos.sort(key=lambda x: max(x[5]) - min(x[5]))
print("\nTOP 5 BY SMALLEST RANGE (positive total):")
for sw, sk, clip, t, comb, per in flat_pos[:5]:
    rng = max(per) - min(per)
    print(f"  SW={sw:<4} SK={sk:.2f} CLIP={clip:<2}    PIST=${t:>+7,}  d2/d3/d4={per[0]:>+6,},{per[1]:>+6,},{per[2]:>+6,}  range=${rng:>5,}  combined=${comb:+,}")
