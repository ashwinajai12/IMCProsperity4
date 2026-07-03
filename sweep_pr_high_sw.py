"""Quick PR sweep at TT=20 (the optimum), pushing SW higher to find the ceiling."""
import os, re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP_FILE = ROOT / "_pr_sweep_high.py"
SPREAD_WIDTHS = [14.0, 15.0, 16.0, 17.0, 18.0, 20.0, 25.0, 30.0]
TT = 20
BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"


def run_one(sw):
    src = TEMPLATE
    src = src.replace('"SPREAD_WIDTH": 11.5', f'"SPREAD_WIDTH": {sw}', 1)
    src = src.replace('"TREND_THRESHOLD": 25', f'"TREND_THRESHOLD": {TT}', 1)
    TMP_FILE.write_text(src)
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run([BACKTESTER, TMP_FILE.name, "5", "--data", "imc-prosperity-4/data", "--no-out"],
                         capture_output=True, text=True, cwd=ROOT, env=env)
    out = res.stdout + res.stderr
    pr = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_PLANETARY_RINGS: (-?[\d,]+)", out)]
    bh = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_BLACK_HOLES: (-?[\d,]+)", out)]
    dm = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_DARK_MATTER: (-?[\d,]+)", out)]
    return sum(pr), sum(bh) + sum(dm) + sum(pr), pr


print(f"PR sweep at TT={TT}, sweeping SW upward:")
print(f"{'SW':>5}  {'PR':>10}  {'combined':>10}  {'PR d2/d3/d4':>30}")
for sw in SPREAD_WIDTHS:
    pr_total, comb, per_day = run_one(sw)
    print(f"{sw:>5.1f}  ${pr_total:>+8,}  ${comb:>+8,}    {per_day[0]:>+6,},{per_day[1]:>+6,},{per_day[2]:>+6,}")

if TMP_FILE.exists():
    TMP_FILE.unlink()
