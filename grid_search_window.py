"""
Sweep VEV_MR_WINDOW × VEV_MR_ENTRY for the standalone VEV mean-reversion strategy.
Hypothesis: smaller windows track local mean faster, reducing intra-day drift fade.
Half-life is ~280 ticks; windows below ~100 may overfit noise.
"""
import itertools
import re
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "trader_1_nostop.py").read_text()
OUTDIR = ROOT / "grid_tmp_window"
OUTDIR.mkdir(exist_ok=True)

GRID = {
    "VEV_MR_WINDOW": [50, 100, 150, 200, 300, 500, 750],
    "VEV_MR_ENTRY":  [1.5, 2.0, 2.5, 3.0],
}

def patch(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

def run_combo(combo):
    win, entry = combo
    src = SRC
    src = patch(src, "VEV_MR_WINDOW", win)
    src = patch(src, "VEV_MR_ENTRY",  entry)
    tag = f"w{win}_e{entry}".replace(".", "p")
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run(
        [str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"],
        capture_output=True, text=True,
    )
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    vev_pnl = re.findall(r"VELVETFRUIT_EXTRACT:\s*(-?[\d,]+)", r.stdout)
    vev_pnl = [int(v.replace(",", "")) for v in vev_pnl]
    return combo, total, per_day, vev_pnl

def main():
    combos = list(itertools.product(*GRID.values()))
    print(f"Sweeping {len(combos)} combos (WINDOW × ENTRY) over 3 days each...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=10) as ex:
        futures = {ex.submit(run_combo, c): c for c in combos}
        for fut in as_completed(futures):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))

    print("=" * 100)
    print("All combos sorted by total PnL (S1+S4, no stop)")
    print("=" * 100)
    print(f"{'WIN':>4} {'ENTRY':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV_total':>10}")
    for combo, total, per_day, vev in results:
        win, ent = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        v = sum(vev) if vev else 0
        print(f"{win:>4} {ent:>5}  {total:>10,}  {d_s[0]} {d_s[1]} {d_s[2]}  {v:>+10,}")

    import pandas as pd
    rows = []
    for combo, total, per_day, vev in results:
        if total is None: continue
        win, ent = combo
        d = (per_day + [None]*3)[:3]
        rows.append({"WINDOW": win, "ENTRY": ent, "total": total,
                     "vev_pnl": sum(vev) if vev else 0,
                     "day0": d[0], "day1": d[1], "day2": d[2]})
    df = pd.DataFrame(rows)

    print("\n" + "=" * 100)
    print("Per-param marginal effect")
    print("=" * 100)
    for col in ['WINDOW','ENTRY']:
        g = df.groupby(col)['total'].agg(['mean','min','max'])
        print(f"\n{col}:")
        print(g.round(0).to_string())

    print(f"\nBaseline (no stop, WIN=500, ENTRY=2.0): looking for any combo > -25,986")
    better = df[df['total'] > -25986]
    print(f"Combos beating baseline: {len(better)} / {len(df)}")
    if len(better) > 0:
        print(better.sort_values('total', ascending=False).head(10).to_string(index=False))

if __name__ == "__main__":
    main()
