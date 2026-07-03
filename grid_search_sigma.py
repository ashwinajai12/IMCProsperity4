import itertools
import re
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_tuned.py").read_text()
OUTDIR = ROOT / "grid_tmp_sigma"
OUTDIR.mkdir(exist_ok=True)

GRID = {
    "EWMA_TAKE_SIGMA_MULT": [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0],
    "EWMA_TAKE_MIN_THRESH": [0.0, 0.25, 0.5, 0.75, 1.0],
}

def patch(src: str, name: str, value) -> str:
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

def run_combo(combo):
    mult, floor = combo
    src = SRC
    src = patch(src, "EWMA_TAKE_SIGMA_MULT", mult)
    src = patch(src, "EWMA_TAKE_MIN_THRESH", floor)
    tag = f"mult{mult}_floor{floor}".replace(".", "p")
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
    return combo, total, per_day, r.returncode, r.stderr[-300:] if r.returncode else ""

def main():
    combos = list(itertools.product(*GRID.values()))
    print(f"Running {len(combos)} combos across 3 days each...", flush=True)
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=10) as ex:
        futures = {ex.submit(run_combo, c): c for c in combos}
        for fut in as_completed(futures):
            results.append(fut.result())
    elapsed = time.time() - t0
    print(f"Done in {elapsed:.0f}s")

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))

    print()
    print("=== All combos (sorted by total) ===")
    print(f"{'MULT':>5} {'FLOOR':>5}   {'Total':>9}   {'D0':>7} {'D1':>7} {'D2':>7}")
    for combo, total, per_day, rc, err in results:
        m, f = combo
        d = per_day + [None] * (3 - len(per_day))
        d = [(f"{x:>7,}" if x is not None else f"{'--':>7}") for x in d]
        print(f"{m:>5} {f:>5}   {total:>9,}   {d[0]} {d[1]} {d[2]}")

    import pandas as pd
    rows = []
    for combo, total, per_day, rc, err in results:
        if total is None: continue
        m, f = combo
        d = per_day + [None] * (3 - len(per_day))
        rows.append({"MULT": m, "FLOOR": f, "total": total,
                     "day0": d[0], "day1": d[1], "day2": d[2]})
    df = pd.DataFrame(rows)

    print("\n=== Per-param marginal effect ===")
    for col in ["MULT","FLOOR"]:
        g = df.groupby(col)["total"].agg(["mean","std","min","max"])
        print(f"\n{col}:")
        print(g.round(0).to_string())

    df["min_day"] = df[["day0","day1","day2"]].min(axis=1)
    print(f"\nStatic baseline was +194,429. Beat it: {(df['total']>194429).sum()} / {len(df)}")

if __name__ == "__main__":
    main()
