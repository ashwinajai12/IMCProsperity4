"""Build a visualizer for Spread = Price_FLAMES - 0.258 * Price_WINDS (raw prices).

Shows:
  - Top panel: FLAMES and WINDS raw mid prices on twin axes (so they can be compared visually)
  - Middle panel: Spread = F - 0.258*W with rolling mean +- thr*sigma bands
  - Bottom panel: rolling Z-score of the spread with +-2 markers

Also reports stats: ADF, Hurst, half-life per day and combined.
"""
import csv
import json
from pathlib import Path
import numpy as np
from statsmodels.tsa.stattools import adfuller

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/flames_winds_spread.html")
DAYS = [2, 3, 4]
BETA = 0.258


def load_pair(day):
    keep = {"GALAXY_SOUNDS_SOLAR_FLAMES", "GALAXY_SOUNDS_SOLAR_WINDS"}
    by_prod = {p: {} for p in keep}
    with (ROOT / f"prices_round_5_day_{day}.csv").open() as f:
        r = csv.DictReader(f, delimiter=";")
        for row in r:
            if row["product"] in keep and row["mid_price"]:
                by_prod[row["product"]][int(row["timestamp"])] = float(row["mid_price"])
    common = sorted(set(by_prod["GALAXY_SOUNDS_SOLAR_FLAMES"]) & set(by_prod["GALAXY_SOUNDS_SOLAR_WINDS"]))
    F = np.array([by_prod["GALAXY_SOUNDS_SOLAR_FLAMES"][t] for t in common])
    W = np.array([by_prod["GALAXY_SOUNDS_SOLAR_WINDS"][t] for t in common])
    return common, F, W


def hurst_var_agg(x):
    x = np.asarray(x, dtype=float); x = x[np.isfinite(x)]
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


def half_life(s):
    s = s - np.nanmean(s)
    s_lag = s[:-1]; s_diff = np.diff(s)
    if np.nanstd(s_lag) == 0: return np.nan
    beta = np.nansum(s_lag * s_diff) / np.nansum(s_lag * s_lag)
    if beta >= 0: return np.inf
    return -np.log(2) / beta


def rolling_z(arr, W):
    a = np.asarray(arr, dtype=float)
    z = np.full_like(a, np.nan)
    cumsum = 0.0; cumsq = 0.0; buf = []
    for i, v in enumerate(a):
        if np.isfinite(v):
            buf.append(v); cumsum += v; cumsq += v * v
            if len(buf) > W:
                old = buf.pop(0); cumsum -= old; cumsq -= old * old
            n = len(buf)
            if n >= 5:
                mu = cumsum / n
                var = max(cumsq / n - mu * mu, 0)
                sd = np.sqrt(var)
                if sd > 1e-12: z[i] = (v - mu) / sd
    return z


def reversion_test(spread, z, thr=2.0, K=10):
    n = len(spread)
    idx = np.where(np.isfinite(z))[0]
    idx = idx[idx + K < n]
    if len(idx) == 0: return 0, 0, np.nan
    z_in = z[idx]; move = spread[idx + K] - spread[idx]
    pos = z_in >= thr; neg = z_in <= -thr
    n_pos = int(pos.sum()); n_neg = int(neg.sum())
    rev_pos = (move[pos] < 0).mean() if n_pos else np.nan
    rev_neg = (move[neg] > 0).mean() if n_neg else np.nan
    if n_pos and n_neg:
        rev = (rev_pos * n_pos + rev_neg * n_neg) / (n_pos + n_neg)
    elif n_pos: rev = rev_pos
    elif n_neg: rev = rev_neg
    else: rev = np.nan
    return n_pos, n_neg, rev


def hdr(s): print(f"\n{'='*78}\n{s}\n{'='*78}")


def main():
    daily = {d: load_pair(d) for d in DAYS}

    all_t, all_F, all_W = [], [], []
    day_boundaries = []
    cursor = 0
    for d in DAYS:
        ts, F, W = daily[d]
        # Offset timestamps so days don't overlap on x-axis
        ts_off = [t + (d - 2) * 1_000_000 for t in ts]
        all_t.extend(ts_off); all_F.extend(F.tolist()); all_W.extend(W.tolist())
        cursor += len(ts)
        day_boundaries.append((d, ts_off[0], ts_off[-1]))
    all_t = np.array(all_t); all_F = np.array(all_F); all_W = np.array(all_W)
    spread = all_F - BETA * all_W

    hdr(f"Spread = FLAMES - {BETA} * WINDS  (raw prices)")
    print(f"n={len(spread)}   mean={spread.mean():.3f}   std={spread.std():.3f}")
    print(f"min={spread.min():.3f}   max={spread.max():.3f}   range={spread.max()-spread.min():.3f}")

    hdr("Stats per day and combined (raw-price spread, beta=0.258)")
    print(f"{'sample':<10}  {'mean':>10}  {'std':>10}  {'ADF':>8}  {'p':>8}  {'Hurst':>6}  {'half-life':>10}")
    for d in DAYS:
        ts, F, W = daily[d]
        s = F - BETA * W
        adf_stat, p, *_ = adfuller(s, autolag="AIC")
        H = hurst_var_agg(s); hl = half_life(s)
        hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
        print(f"  day {d:<6}  {s.mean():>10.3f}  {s.std():>10.3f}  {adf_stat:>8.2f}  {p:>8.4f}  {H:>6.3f}  {hl_s:>10}")
    adf_stat, p, *_ = adfuller(spread, autolag="AIC")
    H = hurst_var_agg(spread); hl = half_life(spread)
    hl_s = f"{hl:.0f}" if np.isfinite(hl) else "inf"
    print(f"  combined  {spread.mean():>10.3f}  {spread.std():>10.3f}  {adf_stat:>8.2f}  {p:>8.4f}  {H:>6.3f}  {hl_s:>10}")

    hdr("Reversion of raw-price spread (W=100 rolling Z) at |Z|>=2")
    z = rolling_z(spread, W=100)
    print(f"{'K':>4}  {'rev_ratio':>10}  (n_pos, n_neg)")
    for K in [1, 5, 10, 50, 100, 500]:
        n_p, n_n, rev = reversion_test(spread, z, thr=2.0, K=K)
        print(f"  {K:>3}  {rev:>10.3f}  ({n_p}, {n_n})")

    # === HTML output ===
    payload = {
        "t": all_t.tolist(),
        "F": all_F.tolist(),
        "W": all_W.tolist(),
        "spread": spread.tolist(),
        "z": [None if np.isnan(v) else v for v in z.tolist()],
        "beta": BETA,
        "day_boundaries": day_boundaries,
        "spread_mean": float(spread.mean()),
        "spread_std": float(spread.std()),
        "adf_p": float(p),
        "hurst": float(H) if not np.isnan(H) else None,
        "half_life": None if not np.isfinite(hl) else float(hl),
        "n": len(spread),
    }

    html = HTML_TEMPLATE.replace("__PAYLOAD__", json.dumps(payload))
    OUT.write_text(html)
    print(f"\nWrote {OUT}")


HTML_TEMPLATE = """<!doctype html>
<html><head><meta charset=\"utf-8\"/><title>FLAMES vs WINDS Spread</title>
<script src=\"https://cdn.plot.ly/plotly-2.35.2.min.js\"></script>
<style>
body { font-family: -apple-system, sans-serif; background: #0e1117; color: #e6e6e6; margin: 16px; }
h1 { font-size: 17px; margin: 0 0 10px; }
.stats { font-size: 12px; color: #aaa; margin-bottom: 10px; }
.controls { margin-bottom: 8px; }
label { font-size: 13px; margin-right: 14px; }
select, input { background: #1c1f26; color: #e6e6e6; border: 1px solid #2e3340; padding: 4px 8px; border-radius: 4px; font-size: 13px; }
#chart { background: #11151c; border: 1px solid #1f2430; border-radius: 4px; }
</style></head>
<body>
<h1>SOLAR_FLAMES vs SOLAR_WINDS — Spread = F - 0.258 * W (raw prices, R5 days 2-4)</h1>
<div class=\"stats\" id=\"stats\"></div>
<div class=\"controls\">
  <label>Z window: <select id=\"zWin\">
    <option value=\"50\">50</option><option value=\"100\" selected>100</option><option value=\"200\">200</option><option value=\"500\">500</option><option value=\"1000\">1000</option>
  </select></label>
  <label>Z thr: <select id=\"zThr\">
    <option value=\"1.5\">1.5</option><option value=\"2\" selected>2</option><option value=\"2.5\">2.5</option><option value=\"3\">3</option>
  </select></label>
  <label>Slope lookback: <select id=\"slopeLb\">
    <option value=\"50\">50</option><option value=\"100\">100</option><option value=\"200\" selected>200</option><option value=\"500\">500</option>
  </select></label>
  <label>Filter mode: <select id=\"filterMode\">
    <option value=\"off\" selected>Off (raw |Z|≥thr)</option>
    <option value=\"momentum\">Trend-aligned momentum (Z+ ∧ slope+, Z− ∧ slope−)</option>
    <option value=\"counter\">Counter-trend reversion (Z+ ∧ slope−, Z− ∧ slope+)</option>
  </select></label>
  <label>Look-ahead K: <select id=\"K\">
    <option value=\"1\">1</option><option value=\"5\">5</option><option value=\"10\" selected>10</option><option value=\"50\">50</option><option value=\"100\">100</option>
  </select></label>
  <label><input type=\"checkbox\" id=\"showSig\" checked/> Highlight signals on spread</label>
  <label><input type=\"checkbox\" id=\"shadeRegime\" checked/> Shade slope regime on spread</label>
</div>
<div class=\"stats\" id=\"sigStats\"></div>
<div id=\"chart\" style=\"height:1040px\"></div>

<script>
const D = __PAYLOAD__;

document.getElementById('stats').innerHTML =
  `n = ${D.n}  &middot;  spread mean = ${D.spread_mean.toFixed(2)}  &middot;  spread std = ${D.spread_std.toFixed(2)}  &middot;  ADF p = ${D.adf_p.toFixed(4)}  &middot;  Hurst = ${D.hurst != null ? D.hurst.toFixed(3) : 'n/a'}  &middot;  half-life = ${D.half_life != null ? Math.round(D.half_life) + ' ticks' : 'inf'}`;

function rollingZ(arr, W) {
  const z = new Array(arr.length).fill(null);
  const buf = []; let sum = 0, sumsq = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v != null && isFinite(v)) {
      buf.push(v); sum += v; sumsq += v * v;
      if (buf.length > W) { const old = buf.shift(); sum -= old; sumsq -= old * old; }
      if (buf.length >= 5) {
        const n = buf.length, mu = sum / n;
        const sd = Math.sqrt(Math.max(sumsq / n - mu * mu, 0));
        if (sd > 1e-12) z[i] = (v - mu) / sd;
      }
    }
  }
  return z;
}
function rollingMean(arr, W) {
  const out = new Array(arr.length).fill(null);
  const buf = []; let sum = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v != null && isFinite(v)) {
      buf.push(v); sum += v;
      if (buf.length > W) sum -= buf.shift();
      if (buf.length >= 5) out[i] = sum / buf.length;
    }
  }
  return out;
}
function rollingStd(arr, W) {
  const out = new Array(arr.length).fill(null);
  const buf = []; let sum = 0, sumsq = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v != null && isFinite(v)) {
      buf.push(v); sum += v; sumsq += v * v;
      if (buf.length > W) { const old = buf.shift(); sum -= old; sumsq -= old * old; }
      if (buf.length >= 5) {
        const n = buf.length, mu = sum / n;
        out[i] = Math.sqrt(Math.max(sumsq / n - mu * mu, 0));
      }
    }
  }
  return out;
}

function slopeOf(arr, lookback) {
  const out = new Array(arr.length).fill(null);
  for (let i = lookback; i < arr.length; i++) {
    const a = arr[i], b = arr[i - lookback];
    if (a != null && b != null) out[i] = (a - b) / lookback;
  }
  return out;
}

function render() {
  const W = parseInt(document.getElementById('zWin').value, 10);
  const thr = parseFloat(document.getElementById('zThr').value);
  const slopeLb = parseInt(document.getElementById('slopeLb').value, 10);
  const filterMode = document.getElementById('filterMode').value;
  const K = parseInt(document.getElementById('K').value, 10);
  const showSig = document.getElementById('showSig').checked;
  const shadeRegime = document.getElementById('shadeRegime').checked;

  const z = rollingZ(D.spread, W);
  const mu = rollingMean(D.spread, W);
  const sd = rollingStd(D.spread, W);
  const slope = slopeOf(mu, slopeLb);
  const upper = mu.map((m, i) => (m != null && sd[i] != null) ? m + thr * sd[i] : null);
  const lower = mu.map((m, i) => (m != null && sd[i] != null) ? m - thr * sd[i] : null);

  // Signal markers on the spread panel — separated into LONG and SHORT entries.
  // Color-code by outcome: green = win, red = loss, gray = pending/no-data.
  const longX = [], longY = [], longC = [];
  const shortX = [], shortY = [], shortC = [];
  let nLong = 0, nShort = 0, wins = 0, losses = 0, sumPnL = 0;

  function record(i, side) {
    const sNow = D.spread[i];
    const sFut = (i + K < D.spread.length) ? D.spread[i + K] : null;
    let pnl = null, color = '#888';
    if (sFut != null) {
      pnl = (side === 'long') ? (sFut - sNow) : (sNow - sFut);
      if (pnl > 0) { color = '#3ddc97'; wins++; }
      else if (pnl < 0) { color = '#ff6b6b'; losses++; }
      else color = '#aaa';
      sumPnL += pnl;
    }
    if (side === 'long') {
      longX.push(D.t[i]); longY.push(sNow); longC.push(color); nLong++;
    } else {
      shortX.push(D.t[i]); shortY.push(sNow); shortC.push(color); nShort++;
    }
  }

  if (showSig) {
    for (let i = 0; i < z.length; i++) {
      if (z[i] == null) continue;
      const sl = slope[i];
      const high = z[i] >= thr;
      const low = z[i] <= -thr;
      if (!high && !low) continue;
      if (filterMode === 'off') {
        if (high) record(i, 'short');   // raw mean-revert convention: fade extremes (matches earlier viz)
        else if (low) record(i, 'long');
      } else if (filterMode === 'momentum') {
        // Z+ & slope+ -> long ; Z- & slope- -> short
        if (sl == null) continue;
        if (high && sl > 0) record(i, 'long');
        else if (low && sl < 0) record(i, 'short');
      } else if (filterMode === 'counter') {
        // Z+ & slope- -> short ; Z- & slope+ -> long
        if (sl == null) continue;
        if (high && sl < 0) record(i, 'short');
        else if (low && sl > 0) record(i, 'long');
      }
    }
  }
  const total = nLong + nShort;
  const winRate = (wins + losses) > 0 ? wins / (wins + losses) : NaN;
  document.getElementById('sigStats').innerHTML =
    `signals: ${total} (long ${nLong}, short ${nShort})` +
    (isNaN(winRate) ? '' :
     `  &middot;  win rate (K=${K}): ${(winRate * 100).toFixed(1)}%  &middot;  total PnL: ${sumPnL.toFixed(1)}  &middot;  avg PnL: ${(sumPnL / (wins + losses)).toFixed(2)}`);

  // Build slope-regime shading (green where slope>0, red where slope<0) on the spread panel.
  const regimeShapes = [];
  if (shadeRegime) {
    let i = 0;
    while (i < slope.length) {
      if (slope[i] == null) { i++; continue; }
      const sign = slope[i] > 0 ? 1 : (slope[i] < 0 ? -1 : 0);
      if (sign === 0) { i++; continue; }
      let j = i;
      while (j + 1 < slope.length && slope[j + 1] != null &&
             ((slope[j + 1] > 0 ? 1 : (slope[j + 1] < 0 ? -1 : 0)) === sign)) j++;
      regimeShapes.push({
        type: 'rect', xref: 'x3', yref: 'y3 domain',
        x0: D.t[i], x1: D.t[j], y0: 0, y1: 1,
        fillcolor: sign > 0 ? 'rgba(58, 166, 109, 0.07)' : 'rgba(199, 92, 92, 0.07)',
        line: { width: 0 }, layer: 'below'
      });
      i = j + 1;
    }
  }

  const traces = [
    // Top panel: FLAMES and WINDS (twin y-axes via secondary)
    { x: D.t, y: D.F, mode: 'lines', name: 'FLAMES', line: { color: '#7aa2f7', width: 1 }, xaxis: 'x', yaxis: 'y',  hovertemplate: 't=%{x}<br>F=%{y}<extra></extra>' },
    { x: D.t, y: D.W, mode: 'lines', name: 'WINDS', line: { color: '#bb9af7', width: 1 }, xaxis: 'x', yaxis: 'y2', hovertemplate: 't=%{x}<br>W=%{y}<extra></extra>' },
    // Spread panel + rolling mean + bands
    { x: D.t, y: D.spread, mode: 'lines', name: 'Spread', line: { color: '#e0af68', width: 1 }, xaxis: 'x3', yaxis: 'y3', hovertemplate: 't=%{x}<br>s=%{y:.3f}<extra></extra>' },
    { x: D.t, y: mu, mode: 'lines', name: 'rolling mean', line: { color: '#999', width: 1, dash: 'dot' }, xaxis: 'x3', yaxis: 'y3', hoverinfo: 'skip' },
    { x: D.t, y: upper, mode: 'lines', name: `+${thr}σ`, line: { color: '#c75c5c', width: 1, dash: 'dash' }, xaxis: 'x3', yaxis: 'y3', hoverinfo: 'skip' },
    { x: D.t, y: lower, mode: 'lines', name: `−${thr}σ`, line: { color: '#3aa66d', width: 1, dash: 'dash' }, xaxis: 'x3', yaxis: 'y3', hoverinfo: 'skip' },
    // Signal markers — color = win/loss after K-tick lookahead
    { x: longX, y: longY, mode: 'markers', name: `LONG entries`, marker: { color: longC, size: 7, symbol: 'triangle-up', line: { width: 0.5, color: '#222' } }, xaxis: 'x3', yaxis: 'y3', hovertemplate: 't=%{x}<br>s=%{y:.3f}<extra>LONG</extra>' },
    { x: shortX, y: shortY, mode: 'markers', name: `SHORT entries`, marker: { color: shortC, size: 7, symbol: 'triangle-down', line: { width: 0.5, color: '#222' } }, xaxis: 'x3', yaxis: 'y3', hovertemplate: 't=%{x}<br>s=%{y:.3f}<extra>SHORT</extra>' },
    // Z panel
    { x: D.t, y: z, mode: 'lines', name: 'Z-score', line: { color: '#bb9af7', width: 1 }, xaxis: 'x4', yaxis: 'y4', hovertemplate: 't=%{x}<br>Z=%{y:.2f}<extra></extra>' },
    // Slope panel
    { x: D.t, y: slope, mode: 'lines', name: `slope (lb=${slopeLb})`, line: { color: '#7dcfff', width: 1 }, xaxis: 'x5', yaxis: 'y5', hovertemplate: 't=%{x}<br>slope=%{y:.4f}<extra></extra>' },
  ];

  const dayShapes = [];
  for (const [d, t0, t1] of D.day_boundaries) {
    if (d === 2) continue;
    dayShapes.push({ type: 'line', xref: 'x', yref: 'paper', x0: t0, x1: t0, y0: 0, y1: 1, line: { color: '#444', width: 1, dash: 'dot' } });
  }
  const zShapes = [
    { type: 'line', xref: 'x4 domain', yref: 'y4', x0: 0, x1: 1, y0:  thr, y1:  thr, line: { color: '#ff6b6b', width: 1, dash: 'dash' } },
    { type: 'line', xref: 'x4 domain', yref: 'y4', x0: 0, x1: 1, y0: -thr, y1: -thr, line: { color: '#3ddc97', width: 1, dash: 'dash' } },
    { type: 'line', xref: 'x4 domain', yref: 'y4', x0: 0, x1: 1, y0:    0, y1:    0, line: { color: '#444', width: 1 } },
  ];
  const slopeShapes = [
    { type: 'line', xref: 'x5 domain', yref: 'y5', x0: 0, x1: 1, y0: 0, y1: 0, line: { color: '#444', width: 1 } },
  ];

  const layout = {
    paper_bgcolor: '#11151c', plot_bgcolor: '#11151c', font: { color: '#e6e6e6', size: 11 },
    margin: { l: 70, r: 70, t: 16, b: 36 },
    showlegend: true, legend: { orientation: 'h', y: 1.04, x: 0 },
    xaxis:  { domain: [0, 1], anchor: 'y',  matches: 'x5', gridcolor: '#1f2430', showticklabels: false },
    yaxis:  { domain: [0.78, 1.0], title: 'FLAMES', gridcolor: '#1f2430' },
    yaxis2: { overlaying: 'y', side: 'right', title: 'WINDS', gridcolor: '#1f2430' },
    xaxis3: { domain: [0, 1], anchor: 'y3', matches: 'x5', gridcolor: '#1f2430', showticklabels: false },
    yaxis3: { domain: [0.40, 0.74], title: `Spread = F - ${D.beta} * W`, gridcolor: '#1f2430' },
    xaxis4: { domain: [0, 1], anchor: 'y4', matches: 'x5', gridcolor: '#1f2430', showticklabels: false },
    yaxis4: { domain: [0.20, 0.36], title: `Z (W=${W})`, gridcolor: '#1f2430', zeroline: true },
    xaxis5: { domain: [0, 1], anchor: 'y5', title: 'timestamp (offset by day)', gridcolor: '#1f2430' },
    yaxis5: { domain: [0.0, 0.16], title: `slope (lb=${slopeLb})`, gridcolor: '#1f2430', zeroline: true },
    shapes: [...regimeShapes, ...dayShapes, ...zShapes, ...slopeShapes],
    hovermode: 'x unified',
  };

  Plotly.newPlot('chart', traces, layout, { displaylogo: false, responsive: true, scrollZoom: true });
}

['zWin','zThr','slopeLb','filterMode','K','showSig','shadeRegime'].forEach(id => document.getElementById(id).addEventListener('change', render));
render();
</script></body></html>
"""


if __name__ == "__main__":
    main()
