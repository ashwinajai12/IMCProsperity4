"""Coarse sweep on PLANETARY_RINGS params (BH and DM held at locked values).

Two-dim grid: SPREAD_WIDTH × TREND_THRESHOLD.
Looking for a plateau, not a peak.
"""
import os
import re
import subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP_FILE = ROOT / "_pr_sweep_trader.py"

SPREAD_WIDTHS = [10.0, 11.0, 11.5, 12.0, 13.0, 14.0]
TREND_THRESHOLDS = [15, 20, 25, 30, 40]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"
DATA_DIR = "imc-prosperity-4/data"


def make_trader(sw, tt):
    src = TEMPLATE
    # Only PR has SPREAD_WIDTH=11.5 and TREND_THRESHOLD=25 in the locked baseline.
    src = src.replace('"SPREAD_WIDTH": 11.5', f'"SPREAD_WIDTH": {sw}', 1)
    src = src.replace('"TREND_THRESHOLD": 25', f'"TREND_THRESHOLD": {tt}', 1)
    return src


def run_one(sw, tt):
    TMP_FILE.write_text(make_trader(sw, tt))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run(
        [BACKTESTER, str(TMP_FILE.name), "5", "--data", DATA_DIR, "--no-out"],
        capture_output=True, text=True, cwd=ROOT, env=env,
    )
    out = res.stdout + res.stderr
    pr_per_day = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_PLANETARY_RINGS: (-?[\d,]+)", out)]
    bh_per_day = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_BLACK_HOLES: (-?[\d,]+)", out)]
    dm_per_day = [int(x.replace(",", "")) for x in re.findall(r"GALAXY_SOUNDS_DARK_MATTER: (-?[\d,]+)", out)]
    return {
        "pr_total": sum(pr_per_day) if pr_per_day else None,
        "pr_per_day": pr_per_day,
        "bh_total": sum(bh_per_day) if bh_per_day else None,
        "dm_total": sum(dm_per_day) if dm_per_day else None,
        "combined": (sum(bh_per_day) if bh_per_day else 0) + (sum(dm_per_day) if dm_per_day else 0) + (sum(pr_per_day) if pr_per_day else 0),
    }


def main():
    n = len(SPREAD_WIDTHS) * len(TREND_THRESHOLDS)
    print(f"PR sweep: {len(SPREAD_WIDTHS)}×{len(TREND_THRESHOLDS)} = {n} backtests\n")
    results = {}
    for sw in SPREAD_WIDTHS:
        for tt in TREND_THRESHOLDS:
            r = run_one(sw, tt)
            results[(sw, tt)] = r
            print(f"  SW={sw:>5}  TT={tt:>3}  PR=${r['pr_total']:>+8,}  combined=${r['combined']:>+8,}  d2/d3/d4={r['pr_per_day'][0]:>+5,},{r['pr_per_day'][1]:>+6,},{r['pr_per_day'][2]:>+7,}")

    if TMP_FILE.exists():
        TMP_FILE.unlink()

    print("\n" + "=" * 78)
    print("MATRIX — PR-only PnL contribution (BH+DM = $36,790 fixed)")
    print("=" * 78)
    print("           " + "  ".join(f"TT={tt:>3}" for tt in TREND_THRESHOLDS))
    for sw in SPREAD_WIDTHS:
        row = [f"SW={sw:>5}"]
        for tt in TREND_THRESHOLDS:
            r = results[(sw, tt)]
            row.append(f"${r['pr_total']:>+7,}")
        print("  ".join(row))

    print("\n" + "=" * 78)
    print("MATRIX — Combined PnL (BH + DM + PR)")
    print("=" * 78)
    print("           " + "  ".join(f"TT={tt:>3}" for tt in TREND_THRESHOLDS))
    for sw in SPREAD_WIDTHS:
        row = [f"SW={sw:>5}"]
        for tt in TREND_THRESHOLDS:
            r = results[(sw, tt)]
            row.append(f"${r['combined']:>+7,}")
        print("  ".join(row))

    flat = sorted([(sw, tt, r["pr_total"], r["combined"]) for (sw, tt), r in results.items()],
                  key=lambda x: -x[3])
    print(f"\n=== Top 5 by combined PnL ===")
    for sw, tt, pr, cb in flat[:5]:
        print(f"  SW={sw:<5} TT={tt:<4}  PR=${pr:+,}  combined=${cb:+,}")
    print(f"\n=== Bottom 5 by combined PnL ===")
    for sw, tt, pr, cb in flat[-5:]:
        print(f"  SW={sw:<5} TT={tt:<4}  PR=${pr:+,}  combined=${cb:+,}")


if __name__ == "__main__":
    main()
