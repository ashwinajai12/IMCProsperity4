"""Multi-product / basket / geometric tests on Microchip family.

Tests whether any linear or geometric combination of the 5 Microchip prices
is stationary (i.e., the family is held to a hidden index even though individual
pairs aren't cointegrated).

Tests:
  A) Simple sum (Σ price) — is it constant?
  B) Sum of log prices (log of geometric mean)
  C) Sum of squares (Σ price²) — area-like
  D) Sum of price × price (pairwise products)
  E) Various 3-product, 4-product subsets via Johansen
  F) Johansen on all 5 — looking for ALL cointegrating ranks
  G) "Constant index" test — what if Microchip basket maps to a known target?
"""
import csv
import itertools
from pathlib import Path
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller
from statsmodels.tsa.vector_ar.vecm import coint_johansen
import statsmodels.api as sm

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
PRODUCTS = [
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
]
SHORT = [p.replace("MICROCHIP_", "") for p in PRODUCTS]
DAYS = [2, 3, 4]


def load_day(day):
    by = {p: {} for p in PRODUCTS}
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            if row["product"] in by and row["mid_price"]:
                by[row["product"]][int(row["timestamp"])] = float(row["mid_price"])
    common = sorted(set.intersection(*[set(d.keys()) for d in by.values()]))
    df = pd.DataFrame({p: [by[p][t] for t in common] for p in PRODUCTS}, index=common)
    df.columns = SHORT
    return df


def adf_p(x):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < 100 or x.std() == 0:
        return np.nan, np.nan
    s, p, *_ = adfuller(x, autolag="AIC")
    return s, p


def hurst_var_agg(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
    if len(x) < 200: return np.nan
    ks = np.unique(np.round(np.logspace(0.3, np.log10(len(x) // 10), 20)).astype(int))
    ks = ks[ks >= 2]
    log_k, log_var = [], []
    for k in ks:
        nb = len(x) // k
        if nb < 5: continue
        sums = x[:nb * k].reshape(nb, k).sum(axis=1)
        v = sums.var(ddof=1)
        if v > 0:
            log_k.append(np.log(k)); log_var.append(np.log(v))
    if len(log_k) < 4: return np.nan
    slope, _ = np.polyfit(log_k, log_var, 1)
    return slope / 2.0


def hdr(s): print(f"\n{'='*88}\n{s}\n{'='*88}")


def main():
    levels = pd.concat([load_day(d) for d in DAYS], ignore_index=True)
    log_lvl = np.log(levels)

    # ============================================================
    hdr("A) Simple basket: Σ price across all 5 (is it constant?)")
    s = levels.sum(axis=1)
    s_adf, s_p = adf_p(s.values)
    s_H = hurst_var_agg(s.values)
    print(f"  mean = {s.mean():.2f}, std = {s.std():.2f}, range = [{s.min():.0f}, {s.max():.0f}]")
    print(f"  CV (std/mean) = {s.std()/s.mean()*100:.2f}%")
    print(f"  ADF stat = {s_adf:.3f}, p = {s_p:.4f}, Hurst = {s_H:.3f}")
    if s_p < 0.05 and s_H < 0.45:
        print("  *** Σ price IS stationary — basket mean-reverts! ***")
    else:
        print(f"  -> not pegged to constant ({s.std()/s.mean()*100:.2f}% CV).")

    # ============================================================
    hdr("B) Σ log price (log of geometric mean × 5)")
    sl = log_lvl.sum(axis=1)
    sl_adf, sl_p = adf_p(sl.values)
    sl_H = hurst_var_agg(sl.values)
    print(f"  mean = {sl.mean():.4f}, std = {sl.std():.4f}")
    print(f"  ADF stat = {sl_adf:.3f}, p = {sl_p:.4f}, Hurst = {sl_H:.3f}")

    # ============================================================
    hdr("C) Σ price² (area-like — sum of areas if price encodes side length)")
    sq = (levels ** 2).sum(axis=1)
    sq_adf, sq_p = adf_p(sq.values)
    sq_H = hurst_var_agg(sq.values)
    print(f"  mean = {sq.mean():.0f}, std = {sq.std():.0f}, CV = {sq.std()/sq.mean()*100:.2f}%")
    print(f"  ADF stat = {sq_adf:.3f}, p = {sq_p:.4f}, Hurst = {sq_H:.3f}")

    # Also: Σ √price (perimeter-like?)
    sr = (levels ** 0.5).sum(axis=1)
    sr_adf, sr_p = adf_p(sr.values)
    sr_H = hurst_var_agg(sr.values)
    print(f"\n  Σ √price: mean={sr.mean():.2f}, std={sr.std():.2f}, ADF p={sr_p:.4f}, H={sr_H:.3f}")

    # ============================================================
    hdr("D) Geometric interpretations — if price IS the dimension")
    # CIRCLE area = π r², if r = price; SQUARE area = price²; RECTANGLE = price (1D);
    # TRIANGLE area = (√3/4) price²; OVAL = π * price * price (sphere-like).
    # Construct candidate "total area"
    pi = np.pi
    area_circle = pi * (levels["CIRCLE"] ** 2)
    area_square = levels["SQUARE"] ** 2
    area_triangle = (np.sqrt(3) / 4) * (levels["TRIANGLE"] ** 2)
    area_rectangle = levels["RECTANGLE"]  # 1D fallback
    area_oval = pi * (levels["OVAL"] ** 2)
    total_area = area_circle + area_square + area_triangle + area_rectangle + area_oval
    ta_adf, ta_p = adf_p(total_area.values)
    ta_H = hurst_var_agg(total_area.values)
    print(f"  Σ area (geometric formulas): mean={total_area.mean():.0f}, std={total_area.std():.0f}, CV={total_area.std()/total_area.mean()*100:.2f}%")
    print(f"  ADF p = {ta_p:.4f}, Hurst = {ta_H:.3f}")

    # ============================================================
    hdr("E) 3-product subsets via Johansen (find any cointegrating vector)")
    print(f"  {'triplet':<48}  {'rank':>4}  {'trace[0]':>9}  {'crit5%':>7}  cointegrating vec (norm to max|c|=1)")
    found_any = False
    for combo in itertools.combinations(range(5), 3):
        names = [SHORT[i] for i in combo]
        M = log_lvl[names].values
        try:
            jo = coint_johansen(M, det_order=0, k_ar_diff=1)
            trace = jo.lr1
            crit = jo.cvt[:, 1]
            rank = int((trace > crit).sum())
            v = jo.evec[:, 0] / jo.evec[:, 0][np.argmax(np.abs(jo.evec[:, 0]))]
            vec_str = " ".join(f"{n}={c:+.3f}" for n, c in zip(names, v))
        except Exception as e:
            rank = -1; trace = [np.nan]; crit = [np.nan]; vec_str = "err"
        marker = " *" if rank >= 1 else ""
        if rank >= 1: found_any = True
        print(f"  ({', '.join(names):<46})  {rank:>4}{marker}  {trace[0]:>9.2f}  {crit[0]:>7.2f}  {vec_str}")
    if not found_any:
        print("  -> No triplet has rank >= 1.")

    # ============================================================
    hdr("F) Full 5-product Johansen (all ranks)")
    M = log_lvl[SHORT].values
    jo = coint_johansen(M, det_order=0, k_ar_diff=1)
    print(f"  trace stats:  {np.round(jo.lr1, 2)}")
    print(f"  crit (5%):    {np.round(jo.cvt[:, 1], 2)}")
    rank = int((jo.lr1 > jo.cvt[:, 1]).sum())
    print(f"  -> rank = {rank} cointegrating relation(s) at 5%")
    if rank >= 1:
        print(f"\n  First {rank} cointegrating vector(s):")
        for r in range(rank):
            v = jo.evec[:, r]
            v = v / v[np.argmax(np.abs(v))]
            print(f"    [{r}] " + ", ".join(f"{n}={c:+.4f}" for n, c in zip(SHORT, v)))

    # ============================================================
    hdr("G) 4-product subsets via Johansen")
    print(f"  {'4-product subset':<60}  {'rank':>4}  {'trace[0]':>9}  {'crit5%':>7}")
    for combo in itertools.combinations(range(5), 4):
        names = [SHORT[i] for i in combo]
        M = log_lvl[names].values
        try:
            jo = coint_johansen(M, det_order=0, k_ar_diff=1)
            rank = int((jo.lr1 > jo.cvt[:, 1]).sum())
            t0, c0 = jo.lr1[0], jo.cvt[0, 1]
        except Exception:
            rank = -1; t0 = c0 = np.nan
        marker = " *" if rank >= 1 else ""
        print(f"  ({', '.join(names):<58})  {rank:>4}{marker}  {t0:>9.2f}  {c0:>7.2f}")

    # ============================================================
    hdr("H) Sanity vs synthetic 5 independent random walks")
    rng = np.random.default_rng(42)
    n = len(log_lvl)
    sigmas = np.diff(log_lvl.values, axis=0).std(axis=0)
    rw = np.cumsum(rng.normal(0, sigmas, (n, 5)), axis=0)
    rw += log_lvl.values[0]  # match starting levels
    syn = pd.DataFrame(rw, columns=SHORT)

    syn_sum = syn.sum(axis=1)
    syn_sum_p = adf_p(syn_sum.values)[1]
    syn_jo = coint_johansen(syn.values, det_order=0, k_ar_diff=1)
    syn_rank = int((syn_jo.lr1 > syn_jo.cvt[:, 1]).sum())
    print(f"  Synthetic Σ ADF p:   {syn_sum_p:.4f}  (real basket: {s_p:.4f})")
    print(f"  Synthetic Johansen rank @ 5%: {syn_rank}  (real: {rank})")
    print(f"  Synthetic trace: {np.round(syn_jo.lr1, 2)}")


if __name__ == "__main__":
    main()
