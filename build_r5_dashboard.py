"""Build a self-contained R5 dashboard HTML with sidebar / day filter / price chart /
stats cards / multi-tab analysis (Correlations, Lead-Lag, Pair Trade, Distribution,
Order Book, Trade Tape).

Reads ROUND_5/{prices,trades}_round_5_day_{2,3,4}.csv and writes r5_dashboard.html.
"""
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
import numpy as np

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/r5_dashboard.html")
DAYS = [2, 3, 4]
DOWNSAMPLE_PRICES = 10  # downsample for the price chart (every 1000ts)
DOWNSAMPLE_OB = 10      # downsample for the order book heatmap


def family_key(p: str) -> str:
    parts = p.split("_")
    if parts[0] in ("GALAXY", "OXYGEN", "SLEEP", "UV"):
        return f"{parts[0]}_{parts[1]}"
    return parts[0]


def load_day(day: int):
    """Returns (products_sorted, mids_full, prices_ds, ob_ds, trades)."""
    by_prod: dict = defaultdict(lambda: {
        "t": [], "mid": [], "b1": [], "a1": [], "bv1": [], "av1": [],
        "b2": [], "a2": [], "bv2": [], "av2": [],
        "b3": [], "a3": [], "bv3": [], "av3": [],
    })

    path = ROOT / f"prices_round_5_day_{day}.csv"
    with path.open() as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            p = row["product"]
            d = by_prod[p]
            d["t"].append(int(row["timestamp"]))
            d["mid"].append(float(row["mid_price"]) if row["mid_price"] else None)
            for k in (1, 2, 3):
                d[f"b{k}"].append(int(row[f"bid_price_{k}"]) if row[f"bid_price_{k}"] else None)
                d[f"a{k}"].append(int(row[f"ask_price_{k}"]) if row[f"ask_price_{k}"] else None)
                d[f"bv{k}"].append(int(row[f"bid_volume_{k}"]) if row[f"bid_volume_{k}"] else None)
                d[f"av{k}"].append(int(row[f"ask_volume_{k}"]) if row[f"ask_volume_{k}"] else None)

    products = sorted(by_prod.keys())

    # Build full mid matrix (n_ticks × n_products) for stats / corr
    n_ticks = max(len(by_prod[p]["t"]) for p in products)
    mids = np.full((n_ticks, len(products)), np.nan)
    for j, p in enumerate(products):
        for i, m in enumerate(by_prod[p]["mid"]):
            if m is not None:
                mids[i, j] = m

    # Downsampled price arrays (for chart)
    prices_ds = {}
    for p in products:
        d = by_prod[p]
        prices_ds[p] = {
            "t": d["t"][::DOWNSAMPLE_PRICES],
            "mid": d["mid"][::DOWNSAMPLE_PRICES],
            "b1": d["b1"][::DOWNSAMPLE_PRICES],
            "a1": d["a1"][::DOWNSAMPLE_PRICES],
        }

    # Order book L3 downsampled (for OB tab)
    ob_ds = {}
    for p in products:
        d = by_prod[p]
        ob_ds[p] = {
            "t": d["t"][::DOWNSAMPLE_OB],
            "mid": d["mid"][::DOWNSAMPLE_OB],
            "bid_p": [[d["b1"][i], d["b2"][i], d["b3"][i]] for i in range(0, len(d["t"]), DOWNSAMPLE_OB)],
            "bid_v": [[d["bv1"][i], d["bv2"][i], d["bv3"][i]] for i in range(0, len(d["t"]), DOWNSAMPLE_OB)],
            "ask_p": [[d["a1"][i], d["a2"][i], d["a3"][i]] for i in range(0, len(d["t"]), DOWNSAMPLE_OB)],
            "ask_v": [[d["av1"][i], d["av2"][i], d["av3"][i]] for i in range(0, len(d["t"]), DOWNSAMPLE_OB)],
        }

    # Trades — side coloring based on contemporaneous mid
    trades = {p: {"t": [], "px": [], "qty": [], "side": [], "buyer": [], "seller": []} for p in products}
    mid_lookup = {p: dict(zip(by_prod[p]["t"], by_prod[p]["mid"])) for p in products}
    tpath = ROOT / f"trades_round_5_day_{day}.csv"
    if tpath.exists():
        with tpath.open() as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                p = row["symbol"]
                if p not in trades:
                    continue
                t = int(row["timestamp"])
                px = float(row["price"])
                qty = int(row["quantity"])
                m = mid_lookup[p].get(t)
                if m is None or px == m:
                    side = "flat"
                elif px > m:
                    side = "lift"
                else:
                    side = "hit"
                trades[p]["t"].append(t)
                trades[p]["px"].append(px)
                trades[p]["qty"].append(qty)
                trades[p]["side"].append(side)
                trades[p]["buyer"].append(row["buyer"])
                trades[p]["seller"].append(row["seller"])

    return products, mids, prices_ds, ob_ds, trades


def compute_returns_panel(mids: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        log_m = np.log(mids)
    R = np.diff(log_m, axis=0)
    mask = np.all(np.isfinite(R), axis=1)
    return R[mask]


def compute_stats(col: np.ndarray) -> dict:
    col = col[np.isfinite(col)]
    if len(col) < 5:
        return {}
    log_r = np.diff(np.log(col))
    rho1 = float(np.corrcoef(log_r[1:], log_r[:-1])[0, 1]) if len(log_r) > 5 else None
    # AR(1) on level for half-life
    y = col[1:]
    yL = col[:-1]
    A = np.column_stack([np.ones_like(yL), yL])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    phi = float(coef[1])
    hl = -math.log(2) / math.log(phi) if 0 < phi < 1 else None
    return {
        "first": float(col[0]),
        "last": float(col[-1]),
        "delta": float(col[-1] - col[0]),
        "delta_bps": float((col[-1] - col[0]) / col[0] * 10000) if col[0] != 0 else None,
        "mu": float(np.mean(col)),
        "sigma": float(np.std(col)),
        "min": float(np.min(col)),
        "max": float(np.max(col)),
        "rho1": rho1,
        "half_life": hl,
    }


def main():
    products_canon = None
    per_day = {}
    for d in DAYS:
        prods, mids, prices_ds, ob_ds, trades = load_day(d)
        if products_canon is None:
            products_canon = prods
        per_day[d] = {"mids": mids, "prices_ds": prices_ds, "ob_ds": ob_ds, "trades": trades}

    # Returns + correlation per day + pooled
    R_per_day = {d: compute_returns_panel(per_day[d]["mids"]) for d in DAYS}
    R_pool = np.vstack([R_per_day[d] for d in DAYS])
    matrices_canon = {f"day_{d}": np.corrcoef(R_per_day[d], rowvar=False) for d in DAYS}
    matrices_canon["pooled"] = np.corrcoef(R_pool, rowvar=False)

    # Stats per period per product
    def per_period_stats(mids):
        return {p: compute_stats(mids[:, j]) for j, p in enumerate(products_canon)}

    stats_canon = {f"day_{d}": per_period_stats(per_day[d]["mids"]) for d in DAYS}
    pooled_mids = np.vstack([per_day[d]["mids"] for d in DAYS])
    stats_canon["pooled"] = per_period_stats(pooled_mids)

    n_obs = {f"day_{d}": int(R_per_day[d].shape[0]) for d in DAYS}
    n_obs["pooled"] = int(R_pool.shape[0])

    # Reorder: by family then alphabetical
    fams_canon = [family_key(p) for p in products_canon]
    family_groups = defaultdict(list)
    for p, f in zip(products_canon, fams_canon):
        family_groups[f].append(p)
    ordered_fams = sorted(family_groups.keys())
    products_ordered = []
    for f in ordered_fams:
        products_ordered.extend(sorted(family_groups[f]))
    idx_map = [products_canon.index(p) for p in products_ordered]

    def reorder_M(M):
        return M[np.ix_(idx_map, idx_map)].round(4).tolist()

    matrices = {k: reorder_M(v) for k, v in matrices_canon.items()}
    stats = {k: {p: stats_canon[k].get(p, {}) for p in products_ordered} for k in stats_canon}

    # Family boundaries
    fam_seq = [family_key(p) for p in products_ordered]
    boundaries = [i for i in range(1, len(fam_seq)) if fam_seq[i] != fam_seq[i - 1]]

    # Pre-compute pair-trade table (10 microchip pairs OR top-correlation pairs)
    # Keep simple: client computes on the fly from prices_ds for selected products

    # For pooled prices_ds, stitch days with day_index*1_000_000 offset
    pooled_prices_ds = {}
    for p in products_ordered:
        t_all, m_all, b_all, a_all = [], [], [], []
        for di, d in enumerate(DAYS):
            d0 = per_day[d]["prices_ds"][p]
            offset = di * 1_000_000
            t_all.extend([t + offset for t in d0["t"]])
            m_all.extend(d0["mid"])
            b_all.extend(d0["b1"])
            a_all.extend(d0["a1"])
        pooled_prices_ds[p] = {"t": t_all, "mid": m_all, "b1": b_all, "a1": a_all}

    pooled_ob_ds = {}
    for p in products_ordered:
        out = {"t": [], "mid": [], "bid_p": [], "bid_v": [], "ask_p": [], "ask_v": []}
        for di, d in enumerate(DAYS):
            d0 = per_day[d]["ob_ds"][p]
            offset = di * 1_000_000
            out["t"].extend([t + offset for t in d0["t"]])
            out["mid"].extend(d0["mid"])
            out["bid_p"].extend(d0["bid_p"])
            out["bid_v"].extend(d0["bid_v"])
            out["ask_p"].extend(d0["ask_p"])
            out["ask_v"].extend(d0["ask_v"])
        pooled_ob_ds[p] = out

    pooled_trades = {}
    for p in products_ordered:
        out = {"t": [], "px": [], "qty": [], "side": [], "buyer": [], "seller": []}
        for di, d in enumerate(DAYS):
            d0 = per_day[d]["trades"].get(p, {"t": [], "px": [], "qty": [], "side": [], "buyer": [], "seller": []})
            offset = di * 1_000_000
            out["t"].extend([t + offset for t in d0["t"]])
            out["px"].extend(d0["px"])
            out["qty"].extend(d0["qty"])
            out["side"].extend(d0["side"])
            out["buyer"].extend(d0["buyer"])
            out["seller"].extend(d0["seller"])
        pooled_trades[p] = out

    prices = {f"day_{d}": per_day[d]["prices_ds"] for d in DAYS}
    prices["pooled"] = pooled_prices_ds
    obs = {f"day_{d}": per_day[d]["ob_ds"] for d in DAYS}
    obs["pooled"] = pooled_ob_ds
    trades = {f"day_{d}": per_day[d]["trades"] for d in DAYS}
    trades["pooled"] = pooled_trades

    payload = {
        "products": products_ordered,
        "families": fam_seq,
        "family_groups": {f: family_groups[f] for f in ordered_fams},
        "boundaries": boundaries,
        "matrices": matrices,
        "stats": stats,
        "n_obs": n_obs,
        "prices": prices,
        "ob": obs,
        "trades": trades,
        "days": DAYS,
        "downsample_prices": DOWNSAMPLE_PRICES,
        "downsample_ob": DOWNSAMPLE_OB,
    }

    html_path = Path(__file__).parent / "r5_dashboard_template.html"
    template = html_path.read_text() if html_path.exists() else HTML_TEMPLATE
    out_html = template.replace("__PAYLOAD__", json.dumps(payload, separators=(",", ":")))
    OUT.write_text(out_html)
    print(f"Wrote {OUT} ({OUT.stat().st_size/1024/1024:.2f} MB)")
    print(f"  products: {len(products_ordered)}, families: {len(ordered_fams)}, boundaries: {boundaries}")
    for k in ["day_2", "day_3", "day_4", "pooled"]:
        print(f"  {k}: {n_obs[k]} returns")


HTML_TEMPLATE = "PLACEHOLDER — see r5_dashboard_template.html"


if __name__ == "__main__":
    main()
