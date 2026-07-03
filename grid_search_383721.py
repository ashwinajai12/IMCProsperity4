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
OUTDIR = ROOT / "grid_tmp_383721"
OUTDIR.mkdir(exist_ok=True)

# Tier-1 params (most likely to swing PnL)
GRID = {
    "MM_INVENTORY_SKEW":      [1.0, 2.0, 3.0, 4.0],
    "HYDROGEL_ANCHOR_WEIGHT": [0.0, 0.3, 0.5, 0.7],
    "EWMA_TAKE_THRESHOLD":    [0.5, 1.0, 2.0],
    "AUTOCORR_GATE":          [-0.1, -0.05, 0.0],
}

def patch(src: str, name: str, value) -> str:
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

def run_combo(combo):
    skew, anchor, thresh, gate = combo
    src = SRC
    src = patch(src, "MM_INVENTORY_SKEW",      skew)
    src = patch(src, "HYDROGEL_ANCHOR_WEIGHT", anchor)
    src = patch(src, "EWMA_TAKE_THRESHOLD",    thresh)
    src = patch(src, "AUTOCORR_GATE",          gate)
    tag = f"sk{skew}_aw{anchor}_th{thresh}_ag{gate}".replace(".", "p").replace("-", "n")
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
        done = 0
        for fut in as_completed(futures):
            combo, total, per_day, rc, err = fut.result()
            results.append((combo, total, per_day, rc, err))
            done += 1
            if done % 10 == 0 or done == len(combos):
                elapsed = time.time() - t0
                eta = elapsed / done * (len(combos) - done)
                print(f"  {done}/{len(combos)} done  elapsed={elapsed:.0f}s  eta={eta:.0f}s", flush=True)

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))

    print()
    print("=== Top 15 ===")
    print(f"{'SKEW':>5} {'ANCHOR':>6} {'THRESH':>6} {'GATE':>6}   {'Total':>9}   {'D0':>8} {'D1':>8} {'D2':>8}")
    for combo, total, per_day, rc, err in results[:15]:
        sk, aw, th, ag = combo
        d = per_day + [None] * (3 - len(per_day))
        d = [(f"{x:>8,}" if x is not None else f"{'--':>8}") for x in d]
        print(f"{sk:>5} {aw:>6} {th:>6} {ag:>6}   {total:>9,}   {d[0]} {d[1]} {d[2]}")

    print()
    print("=== Bottom 5 ===")
    for combo, total, per_day, rc, err in results[-5:]:
        sk, aw, th, ag = combo
        print(f"{sk:>5} {aw:>6} {th:>6} {ag:>6}   {total:>9,}")

    import pandas as pd
    rows = []
    for combo, total, per_day, rc, err in results:
        if total is None: continue
        sk, aw, th, ag = combo
        d = per_day + [None] * (3 - len(per_day))
        rows.append({"SKEW": sk, "ANCHOR": aw, "THRESH": th, "GATE": ag, "total": total,
                     "day0": d[0], "day1": d[1], "day2": d[2]})
    df = pd.DataFrame(rows)

    print("\n=== Per-param marginal effect (mean total PnL) ===")
    keymap = {"MM_INVENTORY_SKEW":"SKEW","HYDROGEL_ANCHOR_WEIGHT":"ANCHOR",
              "EWMA_TAKE_THRESHOLD":"THRESH","AUTOCORR_GATE":"GATE"}
    for col, key in keymap.items():
        g = df.groupby(key)["total"].agg(["mean","std","min","max"])
        print(f"\n{col}:")
        print(g.round(0).to_string())

    df["min_day"] = df[["day0","day1","day2"]].min(axis=1)
    df["pos_days"] = (df[["day0","day1","day2"]] > 0).sum(axis=1)
    print(f"\nCombos with ALL 3 days positive: {(df['pos_days']==3).sum()} / {len(df)}")
    print(f"Combos with total > 175338 (beat current baseline): {(df['total']>175338).sum()} / {len(df)}")

    print("\n=== Top 10 by min-day PnL (worst-day robust) ===")
    tops = df.nlargest(10, "min_day")[["SKEW","ANCHOR","THRESH","GATE","total","day0","day1","day2","min_day"]]
    print(tops.to_string(index=False))

    csv_path = ROOT / "grid_results_383721.csv"
    df_sorted = df.sort_values("total", ascending=False)
    with csv_path.open("w") as f:
        f.write("MM_INVENTORY_SKEW,HYDROGEL_ANCHOR_WEIGHT,EWMA_TAKE_THRESHOLD,AUTOCORR_GATE,total,day0,day1,day2\n")
        for _, r in df_sorted.iterrows():
            f.write(f"{r.SKEW},{r.ANCHOR},{r.THRESH},{r.GATE},{int(r.total)},{r.day0},{r.day1},{r.day2}\n")
    print(f"\nFull results written to {csv_path}")

if __name__ == "__main__":
    main()
