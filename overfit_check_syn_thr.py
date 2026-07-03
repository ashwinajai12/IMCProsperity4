"""
Multi-test overfitting check on the SYN_TAKE_THRESHOLD: 0.5 -> 0.0 change.

  (1) Per-day diff: does thr=0.0 beat thr=0.5 on EACH day?
  (2) Threshold curve smoothness: thr in [-1.0, 2.0]
  (3) Robustness under jittered OTHER params
  (4) Leave-one-day-out: best thr on each 2-day subset
  (5) Sub-product attribution
"""
import re
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC0 = (ROOT / "493709_combo.py").read_text()
OUTDIR = ROOT / "grid_tmp_overfit"
OUTDIR.mkdir(exist_ok=True)

DAYS_ALL = ["4-1", "4-2", "4-3"]
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
def PROD_LINE(p): return re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)


def patch(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]+"
    rep = rf"\g<1>{value}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new


def run_combo(patches, days, tag):
    src = SRC0
    for k, v in patches.items():
        src = patch(src, k, v)
    fpath = OUTDIR / f"{tag}.py"
    fpath.write_text(src)
    cmd = [str(BT), str(fpath), *days, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    out = proc.stdout
    days_total = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    if len(days_total) > len(days):
        days_total = days_total[:-1]
    v4k = [int(x.replace(",", "")) for x in PROD_LINE("VEV_4000").findall(out)]
    v45 = [int(x.replace(",", "")) for x in PROD_LINE("VEV_4500").findall(out)]
    return days_total, v4k, v45


def fmt(x): return f"{x:>+8,}" if x else "       0"


def run_one_t2(t):
    totals, v4k, v45 = run_combo({"SYN_TAKE_THRESHOLD": t}, DAYS_ALL, f"t2_thr{int(t*100)}")
    return t, sum(totals), sum(v4k) + sum(v45)


def run_one_t3(item):
    name, base = item
    safe = re.sub(r"[^A-Za-z0-9]", "_", name)
    t05 = sum(run_combo({**base, "SYN_TAKE_THRESHOLD": 0.5}, DAYS_ALL, f"t3_{safe}_05")[0])
    t00 = sum(run_combo({**base, "SYN_TAKE_THRESHOLD": 0.0}, DAYS_ALL, f"t3_{safe}_00")[0])
    return name, t05, t00, t00 - t05


def run_one_t4(item):
    held_out, t = item
    days_kept = [d for d in DAYS_ALL if d != held_out]
    totals, _, _ = run_combo({"SYN_TAKE_THRESHOLD": t}, days_kept,
                              f"t4_no{held_out.split('-')[1]}_thr{int(t*100)}")
    return held_out, t, sum(totals)


PERTURB = [
    ("baseline",                    {}),
    ("HG_ANCHOR_W_0_40",            {"HYDROGEL_ANCHOR_WEIGHT": 0.40}),
    ("HG_ANCHOR_W_0_48",            {"HYDROGEL_ANCHOR_WEIGHT": 0.48}),
    ("VEF_FAIR_5240",               {"VEF_FAIR": 5240.0}),
    ("VEF_FAIR_5260",               {"VEF_FAIR": 5260.0}),
    ("VEF_ANCHOR_W_0_10",           {"VEF_ANCHOR_WEIGHT": 0.10}),
    ("VEF_ANCHOR_W_0_30",           {"VEF_ANCHOR_WEIGHT": 0.30}),
    ("MARK22_UNDERCUT_1",           {"MARK22_UNDERCUT_TICKS": 1}),
    ("MARK22_UNDERCUT_3",           {"MARK22_UNDERCUT_TICKS": 3}),
    ("SYN_PASSIVE_EDGE_8",          {"SYN_PASSIVE_EDGE": 8}),
    ("SYN_PASSIVE_EDGE_10",         {"SYN_PASSIVE_EDGE": 10}),
    ("MARK67_BIAS_0_5",             {"MARK67_BIAS": 0.5}),
    ("MARK67_BIAS_2_0",             {"MARK67_BIAS": 2.0}),
]
THRS_T2 = [-1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0]
THRS_T4 = [-0.5, -0.25, 0.0, 0.25, 0.5, 1.0]


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()

    print("="*78)
    print("TEST 1+5: Per-day total + per-strike for thr=0.5 (baseline) vs thr=0.0")
    print("="*78)
    configs = [("thr05", {"SYN_TAKE_THRESHOLD": 0.5}),
               ("thr00", {"SYN_TAKE_THRESHOLD": 0.0})]
    res15 = {}
    for tag, p in configs:
        res15[tag] = run_combo(p, DAYS_ALL, f"t1_{tag}")
    print(f"{'config':10s} | {'d1':>10} {'d2':>10} {'d3':>10} | {'sum':>10}")
    for tag, (totals, v4k, v45) in res15.items():
        print(f"{tag:10s} | " + " ".join(f"{x:>10,}" for x in totals)
              + f" | {sum(totals):>10,}")
    bt, bv4, bv45 = res15["thr05"]; nt, nv4, nv45 = res15["thr00"]
    dt = [n - b for n, b in zip(nt, bt)]
    dv4 = [n - b for n, b in zip(nv4, bv4)]
    dv45 = [n - b for n, b in zip(nv45, bv45)]
    print(f"\nDelta (thr=0.0 minus thr=0.5):")
    print(f"  Total:    " + " ".join(fmt(x) for x in dt) + f" | sum {sum(dt):+,}")
    print(f"  VEV_4000: " + " ".join(fmt(x) for x in dv4) + f" | sum {sum(dv4):+,}")
    print(f"  VEV_4500: " + " ".join(fmt(x) for x in dv45) + f" | sum {sum(dv45):+,}")
    print(f"\n  improved every day (Total)?  {all(x > 0 for x in dt)}")
    print(f"  improved every day (V4K)?    {all(x > 0 for x in dv4)}")
    print(f"  improved every day (V4500)?  {all(x > 0 for x in dv45)}")

    print("\n" + "="*78)
    print("TEST 2: thr curve from -1.0 to +2.0 — plateau or spike?")
    print("="*78)
    res2 = []
    with ProcessPoolExecutor(max_workers=3) as ex:
        for r in ex.map(run_one_t2, THRS_T2):
            res2.append(r)
    res2.sort(key=lambda x: x[0])
    print(f"{'thr':>6} | {'GRAND':>10} | {'V4K+V4500':>10}")
    for t, g, syn in res2:
        print(f"{t:>6.2f} | {g:>10,} | {syn:>10,}")
    best = max(res2, key=lambda x: x[1])
    print(f"\nBest thr by grand total: {best[0]} (grand = {best[1]:,})")

    print("\n" + "="*78)
    print("TEST 3: does thr=0.0 still beat thr=0.5 under jittered OTHER params?")
    print("="*78)
    res3 = []
    with ProcessPoolExecutor(max_workers=3) as ex:
        for r in ex.map(run_one_t3, PERTURB):
            res3.append(r)
    res3.sort(key=lambda x: x[3], reverse=True)
    print(f"{'perturbation':>32} | {'thr=0.5':>10} | {'thr=0.0':>10} | {'delta':>10}")
    for name, t05, t00, d in res3:
        flag = "" if d > 0 else "  REGRESS"
        print(f"{name:>32s} | {t05:>10,} | {t00:>10,} | {d:>+10,}{flag}")
    nreg = sum(1 for *_, d in res3 if d <= 0)
    print(f"\nperturbations where thr=0.0 did NOT help: {nreg}/{len(res3)}")

    print("\n" + "="*78)
    print("TEST 4: leave-one-day-out — best thr on the OTHER 2 days")
    print("="*78)
    jobs = [(d, t) for d in DAYS_ALL for t in THRS_T4]
    res4_raw = []
    with ProcessPoolExecutor(max_workers=3) as ex:
        for r in ex.map(run_one_t4, jobs):
            res4_raw.append(r)
    by_day = {}
    for d, t, total in res4_raw:
        by_day.setdefault(d, []).append((t, total))
    print(f"{'holdout':>8} | {'best thr':>9} | {'best total':>11} | {'thr=0.0 total':>14}")
    for d in DAYS_ALL:
        rows = sorted(by_day[d], key=lambda x: x[1], reverse=True)
        bt2, bv2 = rows[0]
        thr0v = next((v for t, v in rows if t == 0.0), None)
        print(f"{d:>8s} | {bt2:>9} | {bv2:>11,} | {thr0v:>14,}")


if __name__ == "__main__":
    main()
