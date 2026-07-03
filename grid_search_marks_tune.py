"""
Tune the HG Mark-tag nudge: TTL × NUDGE_BUY × NUDGE_SELL on R4 data.

Empirical edges (from forensic analysis):
  - Mark 14 BUY HG  → +0.61 ticks @ 50t
  - Mark 14 SELL HG → −1.14 ticks @ 50t

So natural symmetric magnitude is ~1, but the SELL edge is 2× larger.
Sweep both axes asymmetrically + TTL around 50.

Decision: per-day-dominant configs (beat baseline on D1, D2, D3) ranked by min-day delta.
"""

import itertools
import re
import subprocess
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "467230_marks.py").read_text()
OUTDIR = ROOT / "grid_tmp_marks_tune"
OUTDIR.mkdir(exist_ok=True)

GRID = {
    "MARK_HG_TTL":         [50, 75, 100, 125],
    "MARK_HG_NUDGE_BUY":   [3.0, 4.0, 5.0, 6.0, 8.0],
    "MARK_HG_NUDGE_SELL":  [-1.0, -0.5, 0.0, 0.25, 0.5],
}

BASELINE_TOTAL = 254913
BASELINE_DAYS = (77709, 89576, 87628)

def patch(src: str, name: str, value) -> str:
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)

def run_combo(combo):
    ttl, buy, sell = combo
    src = SRC
    src = patch(src, "MARK_HG_TTL",        ttl)
    src = patch(src, "MARK_HG_NUDGE_BUY",  buy)
    src = patch(src, "MARK_HG_NUDGE_SELL", sell)
    tag = f"t{ttl}_b{buy}_s{sell}".replace(".", "p")
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run(
        [str(BT), str(fpath), "4", "--data", str(DATA), "--no-out", "--no-progress"],
        capture_output=True, text=True,
    )
    totals = [int(m.replace(",", "")) for m in DAY_TOTAL.findall(r.stdout)]
    if len(totals) >= 4:
        per_day = totals[:-1]
        grand = totals[-1]
    else:
        per_day = totals
        grand = sum(per_day) if per_day else None
    return combo, grand, per_day, r.returncode, r.stderr[-300:] if r.returncode else ""

def main():
    combos = list(itertools.product(*GRID.values()))
    print(f"Running {len(combos)} combos × 3 days...", flush=True)
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(run_combo, c): c for c in combos}
        done = 0
        for fut in as_completed(futures):
            combo, grand, per_day, rc, err = fut.result()
            results.append((combo, grand, per_day, rc, err))
            done += 1
            if done % 10 == 0 or done == len(combos):
                elapsed = time.time() - t0
                eta = elapsed / done * (len(combos) - done)
                print(f"  {done}/{len(combos)} done  elapsed={elapsed:.0f}s  eta={eta:.0f}s", flush=True)

    # Compute per-day deltas
    enriched = []
    for combo, grand, per_day, rc, err in results:
        if grand is None or len(per_day) < 3:
            continue
        deltas = [p - b for p, b in zip(per_day, BASELINE_DAYS)]
        all_up = all(d > 0 for d in deltas)
        min_delta = min(deltas)
        total_delta = grand - BASELINE_TOTAL
        enriched.append({
            "combo": combo, "total": grand, "delta": total_delta,
            "days": per_day, "deltas": deltas, "min_delta": min_delta, "all_up": all_up,
        })

    print()
    print(f"Baseline (HG flag off): total={BASELINE_TOTAL:,}  days={BASELINE_DAYS}")
    print()

    # Top 15 by total
    print("=== Top 15 by total PnL ===")
    print(f"{'TTL':>4} {'BUY':>5} {'SELL':>5}   {'Total':>9}  {'Delta':>9}   {'D1':>9} {'D2':>9} {'D3':>9}   {'minD':>9}   {'allUp?':>6}")
    print("-" * 100)
    for row in sorted(enriched, key=lambda r: -r["total"])[:15]:
        ttl, buy, sell = row["combo"]
        d1, d2, d3 = row["days"]
        dd1, dd2, dd3 = row["deltas"]
        delta_str = f"{row['delta']:+,}"
        min_delta_str = f"{row['min_delta']:+,}"
        all_up_str = "YES" if row["all_up"] else ""
        print(f"{ttl:>4} {buy:>5} {sell:>5}   {row['total']:>9,}  {delta_str:>9}   "
              f"{d1:>9,} {d2:>9,} {d3:>9,}   {min_delta_str:>7}   {all_up_str:>6}")

    # Per-day-dominant configs (winnowed)
    print()
    print("=== Per-day dominant (D1, D2, D3 all > baseline) — sorted by min-day Δ ===")
    print(f"{'TTL':>4} {'BUY':>5} {'SELL':>5}   {'Total':>9}  {'Delta':>9}   {'minD':>9}   {'D1d':>9} {'D2d':>9} {'D3d':>9}")
    print("-" * 90)
    dominant = sorted([r for r in enriched if r["all_up"]], key=lambda r: -r["min_delta"])
    for row in dominant[:15]:
        ttl, buy, sell = row["combo"]
        dd1, dd2, dd3 = row["deltas"]
        delta_str = f"{row['delta']:+,}"
        min_delta_str = f"{row['min_delta']:+,}"
        print(f"{ttl:>4} {buy:>5} {sell:>5}   {row['total']:>9,}  {delta_str:>9}   {min_delta_str:>7}   "
              f"{dd1:>+8,} {dd2:>+8,} {dd3:>+8,}")

    print()
    print(f"Per-day dominant configs: {len(dominant)} / {len(enriched)}")

    # Marginal effects
    import pandas as pd
    df = pd.DataFrame([{
        "TTL": r["combo"][0], "BUY": r["combo"][1], "SELL": r["combo"][2],
        "total": r["total"], "min_delta": r["min_delta"], "all_up": r["all_up"],
    } for r in enriched])

    print()
    print("=== Marginal effect of each axis (mean total) ===")
    for col in ["TTL", "BUY", "SELL"]:
        g = df.groupby(col)["total"].agg(["mean", "min", "max"]).round(0).astype(int)
        print(f"\n{col}:")
        print(g.to_string())

    # Save full results
    csv_path = ROOT / "grid_results_marks_tune.csv"
    df_out = pd.DataFrame([{
        "TTL": r["combo"][0], "BUY": r["combo"][1], "SELL": r["combo"][2],
        "total": r["total"], "delta": r["delta"], "min_delta": r["min_delta"],
        "all_up": r["all_up"],
        "D1": r["days"][0], "D2": r["days"][1], "D3": r["days"][2],
        "D1d": r["deltas"][0], "D2d": r["deltas"][1], "D3d": r["deltas"][2],
    } for r in enriched]).sort_values("total", ascending=False)
    df_out.to_csv(csv_path, index=False)
    print(f"\nSaved {csv_path}")

if __name__ == "__main__":
    main()
