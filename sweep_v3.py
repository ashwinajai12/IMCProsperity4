"""Coarse grid sweep on v3 — looking for a plateau, not a peak.

Sweeps SPREAD_WIDTH × SKEW_FACTOR with both BLACK_HOLES and DARK_MATTER
sharing the swept value (tests strategy robustness, not per-product offsets).
"""
import os
import re
import subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
TEMPLATE = (ROOT / "galaxy_trader_v3.py").read_text()
TMP_FILE = ROOT / "_sweep_trader.py"

SPREAD_WIDTHS = [8.0, 10.0, 12.0, 14.0]
SKEW_FACTORS = [0.25, 0.5, 0.75, 1.0]

BACKTESTER = "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"
DATA_DIR = "imc-prosperity-4/data"


def make_trader(sw, sk):
    src = TEMPLATE
    # Replace both products' values with the swept value
    src = re.sub(r'"SPREAD_WIDTH":\s*[\d.]+', f'"SPREAD_WIDTH": {sw}', src)
    src = re.sub(r'"SKEW_FACTOR":\s*[\d.]+', f'"SKEW_FACTOR": {sk}', src)
    return src


def run_one(sw, sk):
    TMP_FILE.write_text(make_trader(sw, sk))
    env = {**os.environ, "PYTHONPATH": "imc-prosperity-4/backtester/prosperity3bt"}
    res = subprocess.run(
        [BACKTESTER, str(TMP_FILE.name), "5", "--data", DATA_DIR, "--no-out"],
        capture_output=True, text=True, cwd=ROOT, env=env,
    )
    out = res.stdout + res.stderr

    days = {}
    for m in re.finditer(r"Round 5 day (\d+): (-?[\d,]+)", out):
        days[int(m.group(1))] = int(m.group(2).replace(",", ""))
    tm = re.search(r"^Total profit: (-?[\d,]+)\s*$", out, re.MULTILINE)
    total = int(tm.group(1).replace(",", "")) if tm else None
    bh = re.findall(r"GALAXY_SOUNDS_BLACK_HOLES: (-?[\d,]+)", out)
    dm = re.findall(r"GALAXY_SOUNDS_DARK_MATTER: (-?[\d,]+)", out)
    return {
        "day2": days.get(2), "day3": days.get(3), "day4": days.get(4),
        "total": total,
        "bh_total": sum(int(x.replace(",", "")) for x in bh) if bh else None,
        "dm_total": sum(int(x.replace(",", "")) for x in dm) if dm else None,
    }


def main():
    print(f"Sweep: {len(SPREAD_WIDTHS)}×{len(SKEW_FACTORS)} = {len(SPREAD_WIDTHS)*len(SKEW_FACTORS)} backtests")
    results = {}
    for sw in SPREAD_WIDTHS:
        for sk in SKEW_FACTORS:
            r = run_one(sw, sk)
            results[(sw, sk)] = r
            print(f"  sw={sw:>5}  sk={sk:.2f}  total=${r['total']:>+8,}  (BH=${r['bh_total']:>+7,}  DM=${r['dm_total']:>+7,})  d2/d3/d4 = {r['day2']:>+5},{r['day3']:>+6},{r['day4']:>+6}")

    # Cleanup temp file
    if TMP_FILE.exists():
        TMP_FILE.unlink()

    print("\n" + "=" * 78)
    print("MATRIX — Total combined PnL across both products, all 3 days")
    print("=" * 78)
    header = "          " + "  ".join(f"SK={sk:>4}" for sk in SKEW_FACTORS)
    print(header)
    for sw in SPREAD_WIDTHS:
        row = [f"SW={sw:>4}  "]
        for sk in SKEW_FACTORS:
            r = results[(sw, sk)]
            t = r["total"]
            row.append(f"${t:>+8,}" if t is not None else "   ERR  ")
        print("  ".join(row))

    print("\n=== Plateau analysis ===")
    # Sort by total, show top 5 and bottom 5
    flat = [(sw, sk, r["total"]) for (sw, sk), r in results.items() if r["total"] is not None]
    flat.sort(key=lambda x: -x[2])
    print(f"Top 5:")
    for sw, sk, t in flat[:5]:
        print(f"  SW={sw:<5} SK={sk:<5}  ${t:+,}")
    print(f"Bottom 5:")
    for sw, sk, t in flat[-5:]:
        print(f"  SW={sw:<5} SK={sk:<5}  ${t:+,}")

    # How tight is the plateau? std and range across all 16
    totals = [t for _, _, t in flat]
    print(f"\nAcross all {len(totals)} combos: min ${min(totals):+,}, max ${max(totals):+,}, range ${max(totals)-min(totals):,}")


if __name__ == "__main__":
    main()
