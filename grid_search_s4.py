import itertools
import re
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "round3_submission.py").read_text()
OUTDIR = ROOT / "grid_tmp_s4"
OUTDIR.mkdir(exist_ok=True)

GRID = {
    "SYN_PASSIVE_EDGE":   [0, 1, 2, 3],
    "SYN_PASSIVE_SIZE":   [20, 40, 60, 80],
    "SYN_TAKE_SIZE":      [40, 80, 120, 160],
    "SYN_TAKE_THRESHOLD": [0.5, 1.0, 1.5, 2.0],
}

def patch(src: str, name: str, value) -> str:
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

def run_combo(combo):
    edge, psize, tsize, thresh = combo
    src = SRC
    src = patch(src, "SYN_PASSIVE_EDGE",   edge)
    src = patch(src, "SYN_PASSIVE_SIZE",   psize)
    src = patch(src, "SYN_TAKE_SIZE",      tsize)
    src = patch(src, "SYN_TAKE_THRESHOLD", thresh)
    tag = f"e{edge}_ps{psize}_ts{tsize}_th{thresh}".replace(".", "p")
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
            if done % 20 == 0 or done == len(combos):
                elapsed = time.time() - t0
                eta = elapsed / done * (len(combos) - done)
                print(f"  {done}/{len(combos)} done  elapsed={elapsed:.0f}s  eta={eta:.0f}s", flush=True)

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))

    print()
    print("=== Top 15 (by total 3-day PnL) ===")
    print(f"{'EDGE':>4} {'PSIZE':>5} {'TSIZE':>5} {'THRESH':>6}   {'Total':>8}   {'D0':>6} {'D1':>6} {'D2':>6}")
    for combo, total, per_day, rc, err in results[:15]:
        e, ps, ts, th = combo
        d = per_day + [None] * (3 - len(per_day))
        d = [(f"{x:>6,}" if x is not None else f"{'--':>6}") for x in d]
        print(f"{e:>4} {ps:>5} {ts:>5} {th:>6}   {total:>8,}   {d[0]} {d[1]} {d[2]}")

    print()
    print("=== Bottom 5 ===")
    for combo, total, per_day, rc, err in results[-5:]:
        e, ps, ts, th = combo
        print(f"{e:>4} {ps:>5} {ts:>5} {th:>6}   {total:>8,}")

    # Per-param marginal effects
    import pandas as pd
    rows = []
    for combo, total, per_day, rc, err in results:
        if total is None: continue
        e, ps, ts, th = combo
        d = per_day + [None] * (3 - len(per_day))
        rows.append({"EDGE": e, "PSIZE": ps, "TSIZE": ts, "THRESH": th, "total": total,
                     "day0": d[0], "day1": d[1], "day2": d[2]})
    df = pd.DataFrame(rows)

    print("\n=== Per-param marginal effect (mean total PnL) ===")
    for col in ["SYN_PASSIVE_EDGE", "SYN_PASSIVE_SIZE", "SYN_TAKE_SIZE", "SYN_TAKE_THRESHOLD"]:
        key = {"SYN_PASSIVE_EDGE":"EDGE","SYN_PASSIVE_SIZE":"PSIZE","SYN_TAKE_SIZE":"TSIZE","SYN_TAKE_THRESHOLD":"THRESH"}[col]
        g = df.groupby(key)["total"].agg(["mean","std","min","max"])
        print(f"\n{col}:")
        print(g.round(0).to_string())

    # Consistency: positive days
    df["min_day"] = df[["day0","day1","day2"]].min(axis=1)
    df["pos_days"] = (df[["day0","day1","day2"]] > 0).sum(axis=1)
    print(f"\nCombos with ALL 3 days positive: {(df['pos_days']==3).sum()} / {len(df)}")
    print(f"Combos with total > 6680 (beat default): {(df['total']>6680).sum()} / {len(df)}")

    print("\n=== Top 10 by min-day PnL (worst-day robust) ===")
    tops = df.nlargest(10, "min_day")[["EDGE","PSIZE","TSIZE","THRESH","total","day0","day1","day2","min_day","pos_days"]]
    print(tops.to_string(index=False))

    # CSV
    csv_path = ROOT / "grid_results_s4.csv"
    df_sorted = df.sort_values(by=list(GRID.keys()) if False else ["total"], ascending=False)
    with csv_path.open("w") as f:
        f.write("SYN_PASSIVE_EDGE,SYN_PASSIVE_SIZE,SYN_TAKE_SIZE,SYN_TAKE_THRESHOLD,total,day0,day1,day2\n")
        for _, r in df_sorted.iterrows():
            f.write(f"{int(r.EDGE)},{int(r.PSIZE)},{int(r.TSIZE)},{r.THRESH},{int(r.total)},{r.day0},{r.day1},{r.day2}\n")
    print(f"\nFull results written to {csv_path}")

if __name__ == "__main__":
    main()
