"""SNACKPACK basket search + within-family and cross-family (vs PEBBLES) mean-reversion tests.

(1) Check whether SNACKPACK has a fixed-sum constraint like PEBBLES.
(2) For every subset of SNACKPACK (size 2..5), fit OLS y = a + sum(b_i x_i)
    and test the residual for ADF p<0.05 + Hurst<0.45.
(3) For every disjoint partition (S1, S2) of SNACKPACK, test cointegration of
    sum(S1) vs sum(S2) (Engle-Granger residual: ADF + Hurst on resid of OLS).
(4) For every (PEBBLES_leg, SNACKPACK_leg) pair, do the same (Engle-Granger).
"""
import csv
import math
from itertools import combinations
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import adfuller

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
DAYS = [2, 3, 4]

SNACKPACK = [
    "SNACKPACK_CHOCOLATE",
    "SNACKPACK_PISTACHIO",
    "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY",
    "SNACKPACK_VANILLA",
]
PEBBLES = ["PEBBLES_XS", "PEBBLES_S", "PEBBLES_M", "PEBBLES_L", "PEBBLES_XL"]


def short(p: str) -> str:
    return p.replace("SNACKPACK_", "SP_").replace("PEBBLES_", "PB_")


def load_pooled_mids(products):
    by_prod = {p: [] for p in products}
    for d in DAYS:
        by_t = {p: {} for p in products}
        with (ROOT / f"prices_round_5_day_{d}.csv").open() as f:
            r = csv.DictReader(f, delimiter=";")
            for row in r:
                if row["product"] in products:
                    by_t[row["product"]][int(row["timestamp"])] = float(row["mid_price"])
        common = sorted(set.intersection(*[set(by_t[p]) for p in products]))
        for p in products:
            by_prod[p].extend(by_t[p][t] for t in common)
    return np.column_stack([by_prod[p] for p in products])


def hurst_var(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 200:
        return float("nan")
    max_lag = max(20, min(x.size // 4, 200))
    lags = np.unique(np.round(np.geomspace(2, max_lag, num=20)).astype(int))
    ll, lv = [], []
    for tau in lags:
        if tau >= x.size:
            continue
        d = x[tau:] - x[:-tau]
        v = float(np.var(d, ddof=1))
        if v > 0:
            ll.append(math.log(tau))
            lv.append(math.log(v))
    if len(ll) < 4:
        return float("nan")
    return float(np.polyfit(ll, lv, 1)[0] / 2.0)


def adf_p(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 50:
        return float("nan")
    try:
        return float(adfuller(x, regression="c", autolag="AIC")[1])
    except Exception:
        return float("nan")


def ar1_hl(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 50:
        return float("nan")
    y, yL = x[1:], x[:-1]
    A = np.column_stack([np.ones_like(yL), yL])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    phi = float(coef[1])
    if phi <= 0 or phi >= 1:
        return float("nan")
    return -math.log(2) / math.log(phi)


def ols(y: np.ndarray, X: np.ndarray):
    n = len(y)
    Xc = np.column_stack([np.ones(n), X])
    coef, *_ = np.linalg.lstsq(Xc, y, rcond=None)
    a = float(coef[0])
    b = coef[1:]
    yhat = Xc @ coef
    resid = y - yhat
    ss_res = float(np.sum(resid * resid))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return a, b, resid, r2


def fmt_p(p):
    if not math.isfinite(p):
        return "n/a"
    return "<1e-3" if p < 1e-3 else f"{p:>5.3f}"


def fmt_h(h):
    return "n/a" if not math.isfinite(h) else f"{h:>5.3f}"


def fmt_hl(hl):
    return "  -" if not math.isfinite(hl) else f"{hl:>4.0f}"


def passes(h, p):
    return math.isfinite(h) and math.isfinite(p) and h < 0.45 and p < 0.05


def step0_check_sum(products, label):
    M = load_pooled_mids(products)
    print(f"=== {label} sum-constraint sanity check ===")
    print(f"pooled rows: {M.shape[0]}")
    means = M.mean(axis=0)
    for p, mu in zip(products, means):
        print(f"  {short(p):<8} mean={mu:>10.2f}  std={M[:, products.index(p)].std():>10.2f}")
    s = M.sum(axis=1)
    print(f"  SUM-of-{len(products)}: mean={s.mean():>10.2f}  std={s.std():>9.4f}  range=[{s.min():.2f}, {s.max():.2f}]  "
          f"(constant if std/mean < 1e-3)")
    print()
    return M


def step1_snackpack_subsets(M_sp):
    print("=" * 110)
    print("(1) SNACKPACK subset baskets — for every 2..5-subset, OLS y = a + Σ b·x and test residual")
    print("=" * 110)
    print(f"{'size':<5} {'pass':<5} {'R²':<8} {'Hurst':<7} {'ADF p':<6} {'HL':<5}  formula")
    print("-" * 110)
    rows = []
    for k in range(2, 6):
        for subset in combinations(range(5), k):
            for dep_local, dep in enumerate(subset):
                regs = [s for s in subset if s != dep]
                y = M_sp[:, dep]
                X = M_sp[:, regs]
                a, b, resid, r2 = ols(y, X)
                h = hurst_var(resid)
                p = adf_p(resid)
                hl = ar1_hl(resid)
                rows.append({
                    "size": k, "dep": dep, "regs": regs,
                    "a": a, "b": b, "r2": r2, "h": h, "p": p, "hl": hl,
                    "pass": passes(h, p), "resid": resid,
                })
    # sort: pass first, then hurst, then adf
    rows.sort(key=lambda r: (not r["pass"], r["h"], r["p"]))
    for r in rows[:30]:
        formula = (
            f"{short(SNACKPACK[r['dep']])} = {r['a']:+.2f}"
            + " "
            + " ".join(f"{b:+.4f}·{short(SNACKPACK[i])}" for b, i in zip(r["b"], r["regs"]))
        )
        tag = "PASS" if r["pass"] else "fail"
        print(f"{r['size']:<5} {tag:<5} {r['r2']:<8.4f} {fmt_h(r['h']):<7} {fmt_p(r['p']):<6} {fmt_hl(r['hl']):<5}  {formula}")
    print()
    return rows


def all_disjoint_partitions(n, products):
    """Return list of (S1, S2) where S1, S2 are disjoint nonempty subsets of {0..n-1}, |S1|<=|S2|."""
    out = []
    for k1 in range(1, n // 2 + 1):
        for S1 in combinations(range(n), k1):
            rest = [i for i in range(n) if i not in S1]
            for k2 in range(k1, len(rest) + 1):
                for S2 in combinations(rest, k2):
                    if k1 == k2 and tuple(sorted(S2)) < tuple(sorted(S1)):
                        continue  # skip dupes when same size
                    out.append((tuple(S1), tuple(S2)))
    return out


def step2_snackpack_basket_pairs(M_sp):
    print("=" * 110)
    print("(2) SNACKPACK basket-vs-basket cointegration — Engle-Granger on sum(S1) vs sum(S2)")
    print("=" * 110)
    print(f"{'pass':<5} {'|S1|':<5} {'|S2|':<5} {'beta':<8} {'R²':<8} {'Hurst':<7} {'ADF p':<6} {'HL':<5}  S1  vs  S2")
    print("-" * 110)
    pairs = all_disjoint_partitions(5, SNACKPACK)
    rows = []
    for S1, S2 in pairs:
        b1 = M_sp[:, list(S1)].sum(axis=1)
        b2 = M_sp[:, list(S2)].sum(axis=1)
        a, b, resid, r2 = ols(b1, b2.reshape(-1, 1))
        beta = float(b[0])
        h = hurst_var(resid)
        p = adf_p(resid)
        hl = ar1_hl(resid)
        rows.append({
            "S1": S1, "S2": S2, "a": a, "beta": beta, "r2": r2, "h": h, "p": p, "hl": hl,
            "pass": passes(h, p),
        })
    rows.sort(key=lambda r: (not r["pass"], r["h"], r["p"]))
    for r in rows[:30]:
        s1 = "+".join(short(SNACKPACK[i]) for i in r["S1"])
        s2 = "+".join(short(SNACKPACK[i]) for i in r["S2"])
        tag = "PASS" if r["pass"] else "fail"
        print(f"{tag:<5} {len(r['S1']):<5} {len(r['S2']):<5} {r['beta']:<8.4f} {r['r2']:<8.4f} {fmt_h(r['h']):<7} {fmt_p(r['p']):<6} {fmt_hl(r['hl']):<5}  {s1}  vs  {s2}")
    print()
    return rows


def step3_pebbles_x_snackpack():
    print("=" * 110)
    print("(3) PEBBLES × SNACKPACK cointegration — every (PB_i, SP_j) pair, Engle-Granger")
    print("=" * 110)

    M_pb = load_pooled_mids(PEBBLES)
    M_sp = load_pooled_mids(SNACKPACK)
    # n may differ if any timestamp dropped — sanity check
    n = min(M_pb.shape[0], M_sp.shape[0])
    M_pb = M_pb[:n]
    M_sp = M_sp[:n]
    print(f"pooled aligned rows: {n}")
    print(f"{'pass':<5} {'beta':<10} {'R²':<8} {'Hurst':<7} {'ADF p':<6} {'HL':<5}  pair (PB / SP)")
    print("-" * 110)

    rows = []
    for i, pb in enumerate(PEBBLES):
        for j, sp in enumerate(SNACKPACK):
            y = M_pb[:, i]
            X = M_sp[:, j].reshape(-1, 1)
            a, b, resid, r2 = ols(y, X)
            beta = float(b[0])
            h = hurst_var(resid)
            p = adf_p(resid)
            hl = ar1_hl(resid)
            rows.append({
                "pb": pb, "sp": sp, "a": a, "beta": beta, "r2": r2,
                "h": h, "p": p, "hl": hl, "pass": passes(h, p),
            })
    rows.sort(key=lambda r: (not r["pass"], r["h"], r["p"]))
    for r in rows[:25]:
        tag = "PASS" if r["pass"] else "fail"
        print(f"{tag:<5} {r['beta']:<10.4f} {r['r2']:<8.4f} {fmt_h(r['h']):<7} {fmt_p(r['p']):<6} {fmt_hl(r['hl']):<5}  {short(r['pb']):>6} / {short(r['sp']):<6}")
    print()
    return rows


def main():
    M_sp = step0_check_sum(SNACKPACK, "SNACKPACK")
    step0_check_sum(PEBBLES, "PEBBLES (already known: sum=50,000)")

    step1_snackpack_subsets(M_sp)
    step2_snackpack_basket_pairs(M_sp)
    step3_pebbles_x_snackpack()


if __name__ == "__main__":
    main()
