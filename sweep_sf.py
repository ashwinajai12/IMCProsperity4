"""SOLAR_FLAMES coarse sweep: SPREAD_WIDTH × TREND_THRESHOLD.
Other products held fixed at locked values.
"""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP_FILE = ROOT / "_sf_sweep.py"

SPREAD_WIDTHS = [10.0, 12.0, 14.0, 16.0, 18.0]
TREND_THRESHOLDS = [20, 30, 35, 40, 50, 999]  # 999 = effectively disabled

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"


def make(sw, tt):
    src = TEMPLATE
    # SF uniquely has the latter SPREAD_WIDTH=12.0 + TREND_THRESHOLD=35 combo.
    # Replace exactly the SF block by chaining unique strings.
    sf_block_old = '"GALAXY_SOUNDS_SOLAR_FLAMES": {\n                "SPREAD_WIDTH": 12.0,\n                "SKEW_FACTOR": 0.25,\n                "MIN_DEALER_SPREAD": 5,\n                "MAX_DEALER_SPREAD": 17,\n                "PIN_TIMEOUT_TICKS": 5,\n                "TREND_MA_FAST": 10,\n                "TREND_MA_SLOW": 40,\n                "TREND_THRESHOLD": 35,'
    sf_block_new = f'"GALAXY_SOUNDS_SOLAR_FLAMES": {{\n                "SPREAD_WIDTH": {sw},\n                "SKEW_FACTOR": 0.25,\n                "MIN_DEALER_SPREAD": 5,\n                "MAX_DEALER_SPREAD": 17,\n                "PIN_TIMEOUT_TICKS": 5,\n                "TREND_MA_FAST": 10,\n                "TREND_MA_SLOW": 40,\n                "TREND_THRESHOLD": {tt},'
    if sf_block_old not in src:
        raise RuntimeError("SF block not found — template mismatch")
    new = src.replace(sf_block_old, sf_block_new)
    return new


def run(sw, tt):
    TMP_FILE.write_text(make(sw, tt))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP_FILE.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    sf = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_SOLAR_FLAMES: (-?[\d,]+)", out)]
    bh = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_BLACK_HOLES: (-?[\d,]+)", out)]
    dm = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_DARK_MATTER: (-?[\d,]+)", out)]
    pr = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_PLANETARY_RINGS: (-?[\d,]+)", out)]
    return sum(sf), sum(bh) + sum(dm) + sum(pr) + sum(sf), sf


print(f"SF sweep: {len(SPREAD_WIDTHS)}×{len(TREND_THRESHOLDS)} = {len(SPREAD_WIDTHS)*len(TREND_THRESHOLDS)} backtests\n")
results = {}
for sw in SPREAD_WIDTHS:
    for tt in TREND_THRESHOLDS:
        sf_total, comb, per_day = run(sw, tt)
        results[(sw, tt)] = (sf_total, comb, per_day)
        tt_label = "off" if tt == 999 else f"{tt}"
        print(f"  SW={sw:>5}  TT={tt_label:>3}  SF=${sf_total:>+8,}  combined=${comb:>+8,}  d2/d3/d4={per_day[0]:>+5,},{per_day[1]:>+6,},{per_day[2]:>+5,}")

if TMP_FILE.exists():
    TMP_FILE.unlink()

print("\n" + "=" * 88)
print("MATRIX — Combined PnL")
print("=" * 88)
hdr = "          " + "  ".join(f"TT={'off' if t==999 else t:>3}" for t in TREND_THRESHOLDS)
print(hdr)
for sw in SPREAD_WIDTHS:
    row = [f"SW={sw:>5}"]
    for tt in TREND_THRESHOLDS:
        _, comb, _ = results[(sw, tt)]
        row.append(f"${comb:>+7,}")
    print("  ".join(row))

print("\nTop 5 by combined:")
flat = sorted([(sw, tt, sft, comb) for (sw, tt), (sft, comb, _) in results.items()], key=lambda x: -x[3])
for sw, tt, sft, comb in flat[:5]:
    tt_label = "off" if tt == 999 else f"{tt}"
    print(f"  SW={sw:<5} TT={tt_label:<4}  SF=${sft:+,}  combined=${comb:+,}")
