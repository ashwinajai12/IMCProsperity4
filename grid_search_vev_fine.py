"""
Fine-grained sweep of VEV_MR_WINDOW × VEV_MR_ENTRY on the FULL live strategy
(383721_tuned.py). Previous grid was coarse (steps of 500-1000); this fills
in the gaps and tests ENTRY values below 2.0 at large windows.
"""
import itertools, re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_tuned.py").read_text()
OUTDIR = ROOT / "grid_tmp_vev_fine"
OUTDIR.mkdir(exist_ok=True)

GRID = {
    "VEV_MR_WINDOW": [1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000, 6000, 7500],
    "VEV_MR_ENTRY":  [1.5, 1.75, 2.0, 2.25, 2.5, 3.0],
}

def patch(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new

def run_combo(combo):
    win, entry = combo
    src = patch(SRC, "VEV_MR_WINDOW", win)
    src = patch(src, "VEV_MR_ENTRY",  entry)
    tag = f"w{win}_e{entry}".replace(".", "p")
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run([str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"], capture_output=True, text=True)
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    vev = re.findall(r"VELVETFRUIT_EXTRACT:\s*(-?[\d,]+)", r.stdout)
    vev = [int(v.replace(",", "")) for v in vev]
    return combo, total, per_day, vev

def main():
    combos = list(itertools.product(*GRID.values()))
    print(f"Fine-sweep {len(combos)} combos on full 383721_tuned.py...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=10) as ex:
        for fut in as_completed({ex.submit(run_combo, c): c for c in combos}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))

    print(f"{'WIN':>5} {'ENTRY':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV_total':>10}")
    for combo, total, per_day, vev in results:
        win, ent = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        v = sum(vev) if vev else 0
        print(f"{win:>5} {ent:>5}  {total:>10,}  {d_s[0]} {d_s[1]} {d_s[2]}  {v:>+10,}")

    import pandas as pd
    rows = [{"WINDOW": c[0], "ENTRY": c[1], "total": t, "vev": sum(v) if v else 0,
             "day0": (p+[None]*3)[0], "day1": (p+[None]*3)[1], "day2": (p+[None]*3)[2]}
            for c, t, p, v in results if t is not None]
    df = pd.DataFrame(rows)
    print("\n" + "="*80)
    print("WINDOW marginal (across all ENTRY values):")
    print(df.groupby("WINDOW")["total"].agg(["mean","min","max"]).round(0).to_string())
    print("\nENTRY marginal (across all WINDOW values):")
    print(df.groupby("ENTRY")["total"].agg(["mean","min","max"]).round(0).to_string())

    # 2D heatmap (text)
    print("\n2D landscape — total PnL (rows=WINDOW, cols=ENTRY):")
    pivot = df.pivot(index="WINDOW", columns="ENTRY", values="total")
    print(pivot.round(0).to_string())

    print("\nWorst-day PnL pivot (worst single day across the 3):")
    df["min_day"] = df[["day0","day1","day2"]].min(axis=1)
    pivot2 = df.pivot(index="WINDOW", columns="ENTRY", values="min_day")
    print(pivot2.round(0).to_string())

    csv_path = ROOT / "grid_results_vev_fine.csv"
    df.sort_values("total", ascending=False).to_csv(csv_path, index=False)
    print(f"\nResults saved to {csv_path}")

if __name__ == "__main__":
    main()
