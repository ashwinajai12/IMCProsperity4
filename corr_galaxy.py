"""Correlation and lead-lag sweep across Galaxy Sounds (R5 days 2/3/4).

Outputs:
  1. Log-price correlation (levels) - usually high for random walks (spurious).
  2. Log-return correlation at k=1,5,10,50,100 - the "real" correlation.
  3. Cross-correlation function (CCF) per pair, lags -20..+20 on k=1 returns.
     For each pair (X, Y): peak |corr| and at which lag.
     Lag > 0 means X leads Y; lag < 0 means Y leads X.
  4. Volatility (|return|) correlation - vol clustering across products.

Also writes galaxy_corr_heatmap.html with interactive heatmaps.
"""
import csv
from pathlib import Path
import json
import numpy as np
import pandas as pd

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT_HTML = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/galaxy_corr_heatmap.html")
PRODUCTS = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
SHORT = [p.replace("GALAXY_SOUNDS_", "") for p in PRODUCTS]
DAYS = [2, 3, 4]


def load_day(day):
    by_prod = {p: {} for p in PRODUCTS}
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            prod = row["product"]
            if prod not in by_prod or not row["mid_price"]:
                continue
            by_prod[prod][int(row["timestamp"])] = float(row["mid_price"])
    common = sorted(set.intersection(*[set(d.keys()) for d in by_prod.values()]))
    df = pd.DataFrame({p: [by_prod[p][t] for t in common] for p in PRODUCTS}, index=common)
    df.columns = SHORT
    return df


def cross_corr(x, y, max_lag=20):
    """corr(x_t, y_{t+lag}) for lag in [-max_lag, max_lag].
    lag>0 means y is ahead -> x leads y.
    """
    x = np.asarray(x, dtype=float); y = np.asarray(y, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x = x[mask]; y = y[mask]
    if len(x) < 2 * max_lag + 100:
        return np.full(2 * max_lag + 1, np.nan), np.arange(-max_lag, max_lag + 1)
    lags = np.arange(-max_lag, max_lag + 1)
    out = np.full(len(lags), np.nan)
    n = len(x)
    for i, lag in enumerate(lags):
        if lag >= 0:
            a = x[:n - lag]; b = y[lag:]
        else:
            a = x[-lag:]; b = y[:n + lag]
        if len(a) < 100: continue
        sa = a.std(); sb = b.std()
        if sa == 0 or sb == 0: continue
        out[i] = np.corrcoef(a, b)[0, 1]
    return out, lags


def hdr(s):
    print(f"\n{'='*78}\n{s}\n{'='*78}")


def main():
    levels = pd.concat([load_day(d) for d in DAYS], ignore_index=True)
    log_lvl = np.log(levels)
    log_ret_1 = log_lvl.diff().dropna()

    hdr("1) Log-PRICE correlation (levels) - high here is spurious for random walks")
    print(log_lvl.corr().round(3).to_string())

    hdr("2) Log-RETURN correlation at multiple horizons k")
    horizons = [1, 5, 10, 50, 100]
    return_corrs = {}
    for k in horizons:
        ret_k = log_lvl.diff(k).dropna()
        c = ret_k.corr()
        return_corrs[k] = c
        print(f"\nk = {k}")
        print(c.round(3).to_string())

    hdr("3) Cross-correlation lead-lag (k=1 log returns, lags -20..+20)")
    print(f"{'pair (X, Y)':<40}  {'peak |r|':>9}  {'at lag':>7}  {'r@lag0':>7}  interpretation")
    pair_ccfs = {}
    for i, x in enumerate(SHORT):
        for j, y in enumerate(SHORT):
            if i >= j: continue
            ccf, lags = cross_corr(log_ret_1[x].values, log_ret_1[y].values, max_lag=20)
            pair_ccfs[f"{x}|{y}"] = ccf.tolist()
            ai = int(np.nanargmax(np.abs(ccf)))
            peak_lag = int(lags[ai]); peak = float(ccf[ai])
            r0 = float(ccf[20])
            if abs(peak) < 0.02:
                interp = "noise"
            elif peak_lag > 0:
                interp = f"{x} leads {y} by {peak_lag} ticks"
            elif peak_lag < 0:
                interp = f"{y} leads {x} by {-peak_lag} ticks"
            else:
                interp = "contemporaneous"
            print(f"  ({x:<16}, {y:<16})  {peak:>9.3f}  {peak_lag:>7d}  {r0:>7.3f}  {interp}")

    hdr("4) Volatility (|log return|) correlation - is vol synced across products?")
    abs_ret = log_ret_1.abs()
    print(abs_ret.corr().round(3).to_string())

    hdr("5) Per-day stability of contemporaneous return correlation (k=1)")
    for d in DAYS:
        df_d = load_day(d)
        ret_d = np.log(df_d).diff().dropna()
        print(f"\nday {d}:")
        print(ret_d.corr().round(3).to_string())

    # === HTML heatmap output ===
    payload = {
        "labels": SHORT,
        "lags": list(range(-20, 21)),
        "log_price_corr": log_lvl.corr().round(4).values.tolist(),
        "return_corrs": {str(k): return_corrs[k].round(4).values.tolist() for k in horizons},
        "abs_ret_corr": abs_ret.corr().round(4).values.tolist(),
        "pair_ccfs": pair_ccfs,
    }
    html = HTML_TEMPLATE.replace("__PAYLOAD__", json.dumps(payload))
    OUT_HTML.write_text(html)
    print(f"\nWrote heatmap: {OUT_HTML}")


HTML_TEMPLATE = """<!doctype html>
<html><head><meta charset=\"utf-8\"/><title>Galaxy Correlation</title>
<script src=\"https://cdn.plot.ly/plotly-2.35.2.min.js\"></script>
<style>
body { font-family: -apple-system, sans-serif; background: #0e1117; color: #e6e6e6; margin: 16px; }
h1 { font-size: 17px; margin: 0 0 12px; }
.row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.card { background: #11151c; border: 1px solid #1f2430; border-radius: 4px; padding: 4px; }
label { font-size: 13px; }
select { background: #1c1f26; color: #e6e6e6; border: 1px solid #2e3340; padding: 4px 8px; border-radius: 4px; }
</style></head>
<body>
<h1>Galaxy Sounds — Correlation & Lead-Lag (R5 combined days 2-4)</h1>
<div class=\"row\">
  <label>Return horizon (k): <select id=\"khoriz\">
    <option value=\"1\">1</option><option value=\"5\">5</option><option value=\"10\">10</option><option value=\"50\">50</option><option value=\"100\">100</option>
  </select></label>
</div>
<div class=\"row\">
  <div class=\"card\"><div id=\"price_lvl\" style=\"width:380px;height:380px\"></div></div>
  <div class=\"card\"><div id=\"ret_corr\" style=\"width:380px;height:380px\"></div></div>
  <div class=\"card\"><div id=\"absret_corr\" style=\"width:380px;height:380px\"></div></div>
</div>
<div class=\"row\">
  <div class=\"card\"><div id=\"ccf\" style=\"width:1180px;height:520px\"></div></div>
</div>
<script>
const D = __PAYLOAD__;
const labels = D.labels;

function heatmap(div, z, title, zmin=-1, zmax=1) {
  Plotly.newPlot(div, [{
    z, x: labels, y: labels, type: 'heatmap',
    colorscale: 'RdBu', zmin, zmax, zmid: 0,
    text: z.map(r => r.map(v => v.toFixed(3))), texttemplate: '%{text}',
    hovertemplate: 'x=%{x}<br>y=%{y}<br>r=%{z:.4f}<extra></extra>'
  }], {
    title: { text: title, font: { size: 12, color: '#e6e6e6' } },
    paper_bgcolor: '#11151c', plot_bgcolor: '#11151c', font: { color: '#e6e6e6' },
    margin: { l: 100, r: 16, t: 36, b: 80 },
    yaxis: { autorange: 'reversed' }
  }, { displaylogo: false, responsive: true });
}

function ccfPlot() {
  const lags = D.lags;
  const traces = [];
  for (const key of Object.keys(D.pair_ccfs)) {
    const [a, b] = key.split('|');
    traces.push({ x: lags, y: D.pair_ccfs[key], mode: 'lines+markers', name: a + ' vs ' + b, line: { width: 1 }, marker: { size: 4 } });
  }
  Plotly.newPlot('ccf', traces, {
    title: { text: 'Cross-correlation of log returns (k=1) — lag>0 means X leads Y', font: { size: 12, color: '#e6e6e6' } },
    paper_bgcolor: '#11151c', plot_bgcolor: '#11151c', font: { color: '#e6e6e6' },
    margin: { l: 60, r: 16, t: 36, b: 40 },
    xaxis: { title: 'lag (ticks)', gridcolor: '#1f2430' },
    yaxis: { title: 'corr(X_t, Y_{t+lag})', gridcolor: '#1f2430', zeroline: true, zerolinecolor: '#444' },
    shapes: [{ type: 'line', xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1, line: { color: '#666', width: 1, dash: 'dot' } }],
    legend: { font: { size: 10 } }
  }, { displaylogo: false, responsive: true });
}

function render() {
  const k = document.getElementById('khoriz').value;
  heatmap('price_lvl', D.log_price_corr, 'log-PRICE corr (levels)');
  heatmap('ret_corr', D.return_corrs[k], `log-RETURN corr (k=${k})`, -0.1, 0.1);
  heatmap('absret_corr', D.abs_ret_corr, '|log return| corr (vol sync)', 0, 0.5);
  ccfPlot();
}

document.getElementById('khoriz').addEventListener('change', render);
render();
</script></body></html>
"""


if __name__ == "__main__":
    main()
