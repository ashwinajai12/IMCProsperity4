"""SNACK_PAIR_FAIR_COEF sweep — does a bigger or sign-reversed shift help?"""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP = ROOT / "_snack_coef_sweep.py"

COEFS = [-3.0, -1.0, -0.5, 0.0, 0.5, 1.0, 2.0, 3.0, 5.0, 10.0]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"

def run(coef):
    src = TEMPLATE.replace("SNACK_PAIR_FAIR_COEF = 1.0", f"SNACK_PAIR_FAIR_COEF = {coef}")
    if coef == 0.0:
        src = src.replace("ENABLE_SNACK_PAIR_FAIR = True", "ENABLE_SNACK_PAIR_FAIR = False")
    TMP.write_text(src)
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    snk = 0
    for prod in ["CHOCOLATE", "VANILLA", "PISTACHIO", "RASPBERRY", "STRAWBERRY"]:
        snk += sum(int(x.replace(",", "")) for x in re.findall(rf"SNACKPACK_{prod}: (-?[\d,]+)", out))
    totals = re.findall(r"Total profit: (-?[\d,]+)", out)
    fin = int(totals[-1].replace(",", "")) if totals else None
    return snk, fin


print(f"{'COEF':>6}  {'SNACK total':>11}  {'combined':>10}")
for c in COEFS:
    snk, comb = run(c)
    print(f"  {c:>5.1f}  ${snk:>+9,}  ${comb:+,}")

if TMP.exists():
    TMP.unlink()
