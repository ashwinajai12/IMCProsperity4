"""SNACKPACK CHOCOLATE+VANILLA 3D sweep: SPREAD_WIDTH × SKEW × CLIP.
Sweeps both products simultaneously with shared params (treating them as twins).
"""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_snk_sweep.py"

SPREAD_WIDTHS = [12.0, 13.0, 14.0, 15.0, 16.0]
SKEW_FACTORS = [0.10, 0.25, 0.50]
CLIP_SIZES = [3, 5, 10]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

OLD_BLOCK = '''            "SNACKPACK_CHOCOLATE": {
                "SPREAD_WIDTH": 15.0,
                "SKEW_FACTOR": 0.25,
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": 5,
            },
            "SNACKPACK_VANILLA": {
                "SPREAD_WIDTH": 15.0,
                "SKEW_FACTOR": 0.25,
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": 5,
            },'''


def make_block(sw, sk, clip):
    return f'''            "SNACKPACK_CHOCOLATE": {{
                "SPREAD_WIDTH": {sw},
                "SKEW_FACTOR": {sk},
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": {clip},
            }},
            "SNACKPACK_VANILLA": {{
                "SPREAD_WIDTH": {sw},
                "SKEW_FACTOR": {sk},
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": {clip},
            }},'''


def run(sw, sk, clip):
    if OLD_BLOCK not in TEMPLATE:
        raise RuntimeError("SNACKPACK block not found")
    TMP.write_text(TEMPLATE.replace(OLD_BLOCK, make_block(sw, sk, clip)))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    choc = sum(int(x.replace(",", "")) for x in re.findall(r"SNACKPACK_CHOCOLATE: (-?[\d,]+)", out))
    van = sum(int(x.replace(",", "")) for x in re.findall(r"SNACKPACK_VANILLA: (-?[\d,]+)", out))
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    fin = int(totals[-1].replace(",", "")) if totals else None
    return choc, van, fin


print(f"SNACKPACK sweep: {len(SPREAD_WIDTHS)}×{len(SKEW_FACTORS)}×{len(CLIP_SIZES)} = {len(SPREAD_WIDTHS)*len(SKEW_FACTORS)*len(CLIP_SIZES)} backtests")
print(f"Baseline: CHOC=$14,398, VAN=$3,946, combined=$239,455 (SW=15, SK=0.25, CLIP=5)\n")

results = {}
for sw in SPREAD_WIDTHS:
    for sk in SKEW_FACTORS:
        for clip in CLIP_SIZES:
            choc, van, comb = run(sw, sk, clip)
            results[(sw, sk, clip)] = (choc, van, comb)
            print(f"  SW={sw:>4}  SK={sk:.2f}  CLIP={clip:>2}  CHOC=${choc:>+7,}  VAN=${van:>+7,}  combined=${comb:>+8,}")

if TMP.exists():
    TMP.unlink()

print("\n" + "=" * 80)
print("TOP 10 BY COMBINED PnL")
print("=" * 80)
flat = sorted([(sw, sk, clip, c, v, comb) for (sw, sk, clip), (c, v, comb) in results.items()], key=lambda x: -x[5])
print(f"  {'config':<24}  {'CHOC':>8}  {'VAN':>8}  {'SNK':>8}  combined")
for sw, sk, clip, c, v, comb in flat[:10]:
    snk = c + v
    print(f"  SW={sw:<4} SK={sk:.2f} CLIP={clip:<2}    ${c:>+7,}  ${v:>+7,}  ${snk:>+7,}  ${comb:+,}")

print("\nBOTTOM 5:")
for sw, sk, clip, c, v, comb in flat[-5:]:
    snk = c + v
    print(f"  SW={sw:<4} SK={sk:.2f} CLIP={clip:<2}    ${c:>+7,}  ${v:>+7,}  ${snk:>+7,}  ${comb:+,}")

print("\nMatrix views — SK=0.25 (median skew), various CLIP:")
for clip in CLIP_SIZES:
    print(f"\n  CLIP={clip}, SK=0.25:")
    print(f"    {'SW':<6}  {'CHOC':>8}  {'VAN':>8}  {'SNK':>8}  combined")
    for sw in SPREAD_WIDTHS:
        c, v, comb = results[(sw, 0.25, clip)]
        snk = c + v
        print(f"    SW={sw:<4}  ${c:>+7,}  ${v:>+7,}  ${snk:>+7,}  ${comb:+,}")
