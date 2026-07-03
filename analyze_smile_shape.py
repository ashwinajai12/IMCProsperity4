"""Test stationarity of smile-shape spreads on VEV options:
  RR_K1_K2 = mid(K1) - mid(K2)               (risk reversal)
  BF_K2    = mid(K1) - 2*mid(K2) + mid(K3)   (butterfly, K2 mid)

Reports for each spread, per day and pooled:
  - mean, sigma
  - ADF t-stat (manual via AR(1) regression)
  - OU half-life
  - 2-sigma amplitude vs typical round-trip bid-ask cost
  - Tradeability ratio = 2σ / round_trip_cost  (>1 means MR move > spread cost)

Tests both price-space and IV-space variants.
"""
import csv
import math
from collections import defaultdict
from pathlib import Path

DATA = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/imc-prosperity-4/data/round3")
ROUND_TTE_DAYS = 5

_SQRT2 = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)


def _N(x): return 0.5 * (1.0 + math.erf(x / _SQRT2))
def _n(x): return math.exp(-0.5 * x * x) / _SQRT2PI


def bs_call(S, K, T, sigma):
    if T <= 1e-9 or sigma <= 1e-9:
        return max(0.0, S - K)
    sq = math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / (sigma * sq)
    d2 = d1 - sigma * sq
    return S * _N(d1) - K * _N(d2)


def implied_vol(C, S, K, T):
    if C <= max(0.0, S - K) + 0.05:
        return None
    sigma = 0.5
    for _ in range(80):
        price = bs_call(S, K, T, sigma)
        sq = math.sqrt(T)
        d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / (sigma * sq)
        vega = S * _n(d1) * sq
        diff = price - C
        if abs(diff) < 1e-5:
            return sigma if 0.01 < sigma < 5.0 else None
        if vega < 1e-10: break
        sigma -= diff / vega
        if sigma <= 0: sigma = 1e-6
    return sigma if 0.01 < sigma < 5.0 else None


def load_day(day):
    """Returns dict[ts] -> dict[product] -> (bb, ba, mid)."""
    by_ts = defaultdict(dict)
    with open(DATA / f"prices_round_3_day_{day}.csv") as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            ts = int(row["timestamp"])
            prod = row["product"]
            try:
                bb = int(row["bid_price_1"]) if row["bid_price_1"] else None
                ba = int(row["ask_price_1"]) if row["ask_price_1"] else None
                mid = float(row["mid_price"]) if row["mid_price"] else None
            except (ValueError, KeyError):
                continue
            if mid is None: continue
            by_ts[ts][prod] = (bb, ba, mid)
    return dict(by_ts)


def adf_t(series):
    """Manual ADF via AR(1) regression of d_x on x_{t-1}."""
    n = len(series) - 1
    if n < 30: return float("nan"), float("nan")
    x = series[:-1]
    dx = [series[i+1] - series[i] for i in range(n)]
    sx = sum(x) / n; sdx = sum(dx) / n
    sxx = sum((xi - sx) ** 2 for xi in x)
    sxdx = sum((xi - sx) * (di - sdx) for xi, di in zip(x, dx))
    if sxx <= 0: return float("nan"), float("nan")
    beta = sxdx / sxx
    alpha = sdx - beta * sx
    resids = [(dx[i] - alpha - beta * x[i]) for i in range(n)]
    rss = sum(r * r for r in resids)
    sigma_e = math.sqrt(rss / (n - 2))
    se_beta = sigma_e / math.sqrt(sxx)
    t = beta / se_beta if se_beta > 0 else float("nan")
    half_life = -math.log(2) / math.log(1 + beta) if beta < 0 and beta > -1 else float("nan")
    return t, half_life


def stats(series):
    n = len(series)
    if n == 0: return None
    m = sum(series) / n
    v = sum((x - m) ** 2 for x in series) / n
    return n, m, math.sqrt(v)


def round_trip_cost(day_data, strike_set, n_legs_per_strike):
    """Estimate round-trip cost: sum over strikes of (typical spread × |legs|)."""
    spreads_per_strike = {K: [] for K in strike_set}
    for ts, prods in day_data.items():
        for K in strike_set:
            sym = f"VEV_{K}"
            if sym in prods:
                bb, ba, _ = prods[sym]
                if bb is not None and ba is not None:
                    spreads_per_strike[K].append(ba - bb)
    cost = 0.0
    for K, n_legs in n_legs_per_strike.items():
        if spreads_per_strike[K]:
            median_spread = sorted(spreads_per_strike[K])[len(spreads_per_strike[K]) // 2]
            cost += median_spread * abs(n_legs)
    return cost


def analyze_spread(name, series, day, day_data, leg_strikes, leg_qtys):
    s = stats(series)
    if s is None:
        return
    n, m, sd = s
    t, hl = adf_t(series)
    rtc = round_trip_cost(day_data, leg_strikes, dict(zip(leg_strikes, leg_qtys)))
    amp = 2 * sd
    ratio = amp / rtc if rtc > 0 else float("nan")
    sig_bar = "*" if abs(t) > 3.43 else " "  # 1% critical for ADF unit-root test
    print(f"  {name:>20}  N={n:>5} μ={m:>+8.2f}  σ={sd:>6.2f}  ADF t={t:>6.2f}{sig_bar}  hl={hl:>6.0f}  2σ={amp:>5.1f}  RTC≈{rtc:>4.1f}  2σ/RTC={ratio:>5.2f}")


def main():
    for day in (0, 1, 2):
        print(f"\n=== Day {day} ===")
        day_data = load_day(day)
        ts_sorted = sorted(day_data.keys())
        # Build aligned series
        rr_5200_5300_p = []
        rr_5100_5400_p = []
        bf_5300_p = []
        bf_5200_p = []  # using 5100-2*5200+5300
        rr_5200_5300_iv = []
        bf_5300_iv = []

        S_series = []
        for ts in ts_sorted:
            prods = day_data[ts]
            need_p = ["VELVETFRUIT_EXTRACT", "VEV_5100", "VEV_5200", "VEV_5300", "VEV_5400", "VEV_5500"]
            if not all(p in prods for p in need_p):
                continue
            S = prods["VELVETFRUIT_EXTRACT"][2]
            S_series.append(S)
            m5100 = prods["VEV_5100"][2]
            m5200 = prods["VEV_5200"][2]
            m5300 = prods["VEV_5300"][2]
            m5400 = prods["VEV_5400"][2]
            rr_5200_5300_p.append(m5200 - m5300)
            rr_5100_5400_p.append(m5100 - m5400)
            bf_5300_p.append(m5200 - 2 * m5300 + m5400)
            bf_5200_p.append(m5100 - 2 * m5200 + m5300)
            # IV-space
            T = (ROUND_TTE_DAYS - ts / 1_000_000.0) / 365.0
            iv5200 = implied_vol(m5200, S, 5200, T)
            iv5300 = implied_vol(m5300, S, 5300, T)
            iv5400 = implied_vol(m5400, S, 5400, T)
            if iv5200 is not None and iv5300 is not None:
                rr_5200_5300_iv.append((iv5200 - iv5300) * 1000)  # × 1000 = "vol points × 10"
            if iv5200 is not None and iv5300 is not None and iv5400 is not None:
                bf_5300_iv.append((iv5200 - 2 * iv5300 + iv5400) * 10000)

        print(f"  Underlying S range: {min(S_series):.0f} → {max(S_series):.0f}")
        print(f"  Price-space spreads:")
        analyze_spread("RR(5200-5300)",      rr_5200_5300_p, day, day_data, [5200, 5300],       [+1, -1])
        analyze_spread("RR(5100-5400)",      rr_5100_5400_p, day, day_data, [5100, 5400],       [+1, -1])
        analyze_spread("BF(5200-2*5300+5400)", bf_5300_p,    day, day_data, [5200, 5300, 5400], [+1, -2, +1])
        analyze_spread("BF(5100-2*5200+5300)", bf_5200_p,    day, day_data, [5100, 5200, 5300], [+1, -2, +1])
        print(f"  IV-space spreads (units below scaled for readability):")
        analyze_spread("RR(5200-5300)*1e3 IV",  rr_5200_5300_iv, day, day_data, [5200, 5300],       [+1, -1])
        analyze_spread("BF(5300)*1e4 IV",       bf_5300_iv,      day, day_data, [5200, 5300, 5400], [+1, -2, +1])


if __name__ == "__main__":
    main()
