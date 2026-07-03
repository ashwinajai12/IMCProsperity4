"""SNACKPACK PIN_TIMEOUT_TICKS sweep — paper-hands diagnosis.
Tests both CHOC and VAN simultaneously (twins).
"""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_snk_pin_sweep.py"

PIN_VALUES = [5, 10, 15, 20, 25, 30, 999]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

OLD = '''            # Sweep-tuned: SW=16 / SK=0.10 / CLIP=5 (top of 6-cell plateau).
            "SNACKPACK_CHOCOLATE": {
                "SPREAD_WIDTH": 16.0,
                "SKEW_FACTOR": 0.10,
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": 5,
            },
            "SNACKPACK_VANILLA": {
                "SPREAD_WIDTH": 16.0,
                "SKEW_FACTOR": 0.10,
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": 5,
                "CLIP_SIZE": 5,
            },'''


def make_block(pin):
    return f'''            "SNACKPACK_CHOCOLATE": {{
                "SPREAD_WIDTH": 16.0,
                "SKEW_FACTOR": 0.10,
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": {pin},
                "CLIP_SIZE": 5,
            }},
            "SNACKPACK_VANILLA": {{
                "SPREAD_WIDTH": 16.0,
                "SKEW_FACTOR": 0.10,
                "MIN_DEALER_SPREAD": 10,
                "MAX_DEALER_SPREAD": 25,
                "PIN_TIMEOUT_TICKS": {pin},
                "CLIP_SIZE": 5,
            }},'''


def run(pin):
    if OLD not in TEMPLATE:
        raise RuntimeError("SNACKPACK block not found")
    TMP.write_text(TEMPLATE.replace(OLD, make_block(pin)))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    choc = sum(int(x.replace(",", "")) for x in re.findall(r"SNACKPACK_CHOCOLATE: (-?[\d,]+)", out))
    van = sum(int(x.replace(",", "")) for x in re.findall(r"SNACKPACK_VANILLA: (-?[\d,]+)", out))
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    fin = int(totals[-1].replace(",", "")) if totals else None
    return choc, van, fin


print("PIN_TIMEOUT_TICKS sweep on SNACKPACK CHOC + VAN")
print(f"Baseline (PIN=5): CHOC=$14,987 VAN=$4,676 combined=$240,775\n")
print(f"{'PIN':>5}  {'CHOC':>9}  {'VAN':>9}  {'SNK total':>10}  {'combined':>10}")
results = []
for pin in PIN_VALUES:
    c, v, comb = run(pin)
    results.append((pin, c, v, comb))
    snk = c + v
    print(f"  {pin:>3}  ${c:>+8,}  ${v:>+8,}  ${snk:>+9,}  ${comb:+,}")

if TMP.exists():
    TMP.unlink()

print("\nSorted by combined PnL:")
for pin, c, v, comb in sorted(results, key=lambda x: -x[3]):
    print(f"  PIN={pin:<3}  CHOC=${c:+,}  VAN=${v:+,}  combined=${comb:+,}")
