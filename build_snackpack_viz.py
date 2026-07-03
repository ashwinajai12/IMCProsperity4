"""SNACKPACK visualizer — per-leg mid/bid/ask + trade prints + optional log-return
and Z panels (galaxy/pebbles style), plus two top panels:

  * basket-sum spread: sum(5 mids) − 50,221  (loose family centroid; std ≈ 190)
  * triplet spread: (PIST+RASP+STRAW) + 2·(CHOC+VAN) − 70,160  (the actually
    mean-reverting Engle-Granger spread, β=−1.99 rounded to −2)

Reads CSVs straight from ROUND_5/ (not the SNACKPACK/ exports — those are for
external use). Writes self-contained snackpack_viz.html.
"""
import csv
import json
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/snackpack_viz.html")

PRODUCTS = [
    "SNACKPACK_CHOCOLATE",
    "SNACKPACK_PISTACHIO",
    "SNACKPACK_RASPBERRY",
    "SNACKPACK_STRAWBERRY",
    "SNACKPACK_VANILLA",
]
DAYS = [2, 3, 4]
SUM_CENTROID = 50_221      # observed average of sum(5 mids) — not an exact peg
TRIPLET = ("SNACKPACK_PISTACHIO", "SNACKPACK_RASPBERRY", "SNACKPACK_STRAWBERRY")
COMPLEMENT = ("SNACKPACK_CHOCOLATE", "SNACKPACK_VANILLA")
TRIPLET_BETA = -2          # OLS β=−1.99 rounded
TRIPLET_INTERCEPT = 70_160  # makes triplet-spread average ≈ 0


def load_prices(day: int):
    out = {p: {"t": [], "mid": [], "bid": [], "ask": []} for p in PRODUCTS}
    path = ROOT / f"prices_round_5_day_{day}.csv"
    with path.open() as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            prod = row["product"]
            if prod not in out:
                continue
            d = out[prod]
            d["t"].append(int(row["timestamp"]))
            d["bid"].append(float(row["bid_price_1"]) if row["bid_price_1"] else None)
            d["ask"].append(float(row["ask_price_1"]) if row["ask_price_1"] else None)
            d["mid"].append(float(row["mid_price"]) if row["mid_price"] else None)
    return out


def load_trades(day: int, prices_by_prod):
    mids = {prod: dict(zip(d["t"], d["mid"])) for prod, d in prices_by_prod.items()}
    out = {p: {"t": [], "px": [], "qty": [], "side": []} for p in PRODUCTS}
    path = ROOT / f"trades_round_5_day_{day}.csv"
    with path.open() as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            prod = row["symbol"]
            if prod not in out:
                continue
            ts = int(row["timestamp"])
            px = float(row["price"])
            qty = int(row["quantity"])
            mid = mids[prod].get(ts)
            if mid is None:
                side = "flat"
            elif px > mid:
                side = "lift"
            elif px < mid:
                side = "hit"
            else:
                side = "flat"
            out[prod]["t"].append(ts)
            out[prod]["px"].append(px)
            out[prod]["qty"].append(qty)
            out[prod]["side"].append(side)
    return out


def compute_baskets(prices_by_prod):
    """Returns {t, sum_spread_mid/bid/ask, triplet_spread_mid/bid/ask}."""
    base = prices_by_prod[PRODUCTS[0]]["t"]
    n = len(base)

    sum_mid, sum_bid, sum_ask = [], [], []
    trip_mid, trip_bid, trip_ask = [], [], []

    for i in range(n):
        sm = sb = sa = 0.0
        tm_t = tm_c = 0.0
        tb_t = tb_c = 0.0  # bid sums for triplet/complement
        ta_t = ta_c = 0.0
        ok_mid = ok_bid = ok_ask = True

        for p in PRODUCTS:
            mid = prices_by_prod[p]["mid"][i]
            bid = prices_by_prod[p]["bid"][i]
            ask = prices_by_prod[p]["ask"][i]
            if mid is None: ok_mid = False
            else: sm += mid
            if bid is None: ok_bid = False
            else: sb += bid
            if ask is None: ok_ask = False
            else: sa += ask

            if p in TRIPLET:
                if mid is not None: tm_t += mid
                if bid is not None: tb_t += bid
                if ask is not None: ta_t += ask
            else:
                if mid is not None: tm_c += mid
                if bid is not None: tb_c += bid
                if ask is not None: ta_c += ask

        sum_mid.append(round(sm - SUM_CENTROID, 2) if ok_mid else None)
        sum_bid.append(round(sb - SUM_CENTROID, 2) if ok_bid else None)
        sum_ask.append(round(sa - SUM_CENTROID, 2) if ok_ask else None)

        # triplet spread = sum_T - β·sum_C - intercept = sum_T + 2·sum_C - 70160
        if ok_mid:
            trip_mid.append(round(tm_t - TRIPLET_BETA * tm_c - TRIPLET_INTERCEPT, 2))
        else:
            trip_mid.append(None)
        if ok_bid:
            trip_bid.append(round(tb_t - TRIPLET_BETA * tb_c - TRIPLET_INTERCEPT, 2))
        else:
            trip_bid.append(None)
        if ok_ask:
            trip_ask.append(round(ta_t - TRIPLET_BETA * ta_c - TRIPLET_INTERCEPT, 2))
        else:
            trip_ask.append(None)

    return {
        "t": base,
        "sum_mid": sum_mid, "sum_bid": sum_bid, "sum_ask": sum_ask,
        "trip_mid": trip_mid, "trip_bid": trip_bid, "trip_ask": trip_ask,
    }


def build():
    data = {}
    for day in DAYS:
        prices = load_prices(day)
        trades = load_trades(day, prices)
        baskets = compute_baskets(prices)
        data[str(day)] = {"prices": prices, "trades": trades, "baskets": baskets}

    payload = json.dumps(data, separators=(",", ":"))

    triplet_label = "+".join(p.replace("SNACKPACK_", "") for p in TRIPLET)
    complement_label = "+".join(p.replace("SNACKPACK_", "") for p in COMPLEMENT)

    html = """<!doctype html>
<html lang=\"en\">
<head>
<meta charset=\"utf-8\"/>
<title>SNACKPACK — R5 Visualizer</title>
<script src=\"https://cdn.plot.l""" + """y/plotly-2.35.2.min.js\"></script>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; margin: 16px; background: #0e1117; color: #e6e6e6; }
  h1 { font-size: 18px; margin: 0 0 8px; }
  .controls { display: flex; gap: 16px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
  label { font-size: 13px; }
  select, button { background: #1c1f26; color: #e6e6e6; border: 1px solid #2e3340; padding: 6px 10px; border-radius: 4px; font-size: 13px; }
  .grid { display: grid; grid-template-columns: 1fr; gap: 8px; }
  .chart { background: #11151c; border: 1px solid #1f2430; border-radius: 4px; }
  .chart.basket { border-color: #2a3a52; }
  .chart.triplet { border-color: #3a2a52; }
  .legend { font-size: 12px; color: #aaa; margin-bottom: 8px; }
  .legend span { margin-right: 14px; }
  .sw { display: inline-block; width: 12px; height: 12px; vertical-align: middle; border-radius: 2px; margin-right: 4px; }
  .meta { color: #8a8f99; font-size: 12px; margin-bottom: 8px; }
  .meta b { color: #e6e6e6; }
</style>
</head>
<body>
<h1>SNACKPACK — R5 Day 2 / 3 / 4 &nbsp;·&nbsp; loose family (no exact peg)</h1>
<div class=\"meta\">
  <b>Top panel</b> = sum(5 mids) − 50,221 with bid/ask rails (loose family, σ ≈ 190 unlike PEBBLES' σ=2.8).<br/>
  <b>Second panel</b> = triplet basket-MR spread = (""" + triplet_label + """) + 2·(""" + complement_label + """) − 70,160. β=−2 rounded from OLS β=−1.99. Mean-reverting (Hurst 0.447, ADF p=0.013, half-life 409 ticks).
</div>
<div class=\"controls\">
  <label>Day: <select id=\"day\"><option value=\"2\">2</option><option value=\"3\">3</option><option value=\"4\">4</option></select></label>
  <label>Per-product layout: <select id=\"layout\"><option value=\"stack\">Stacked (all 5)</option><option value=\"single\">Single product</option></select></label>
  <label id=\"prodWrap\" style=\"display:none\">Product: <select id=\"product\"></select></label>
  <label><input type=\"checkbox\" id=\"showBidAsk\" checked/> Show bid/ask</label>
  <label><input type=\"checkbox\" id=\"showTrades\" checked/> Show trades</label>
  <label><input type=\"checkbox\" id=\"showLogRet\"/> Show log returns</label>
  <label>Δ window: <select id=\"retWin\"><option value=\"1\">1</option><option value=\"5\">5</option><option value=\"10\">10</option><option value=\"50\">50</option></select></label>
  <label><input type=\"checkbox\" id=\"showZ\"/> Show Z-score</label>
  <label>Z window: <select id=\"zWin\"><option value=\"50\">50</option><option value=\"100\" selected>100</option><option value=\"200\">200</option><option value=\"500\">500</option><option value=\"1000\">1000</option></select></label>
  <label>Z thr: <select id=\"zThr\"><option value=\"1.5\">1.5</option><option value=\"2\" selected>2</option><option value=\"2.5\">2.5</option><option value=\"3\">3</option></select></label>
  <label><input type=\"checkbox\" id=\"basketRails\" checked/> bid/ask rails on baskets</label>
</div>
<div class=\"legend\">
  <span><span class=\"sw\" style=\"background:#7aa2f7\"></span>mid / basket spread mid</span>
  <span><span class=\"sw\" style=\"background:#3aa66d\"></span>bid_1 / sum_bids spread</span>
  <span><span class=\"sw\" style=\"background:#c75c5c\"></span>ask_1 / sum_asks spread</span>
  <span><span class=\"sw\" style=\"background:#ff6b6b\"></span>trade @ ask (lift)</span>
  <span><span class=\"sw\" style=\"background:#3ddc97\"></span>trade @ bid (hit)</span>
  <span><span class=\"sw\" style=\"background:#cccccc\"></span>trade @ mid</span>
  <span><span class=\"sw\" style=\"background:#e0af68\"></span>log return (k-tick)</span>
  <span><span class=\"sw\" style=\"background:#bb9af7\"></span>rolling Z-score</span>
</div>
<div id=\"basket\" class=\"chart basket\" style=\"height: 220px; margin-bottom: 8px;\"></div>
<div id=\"triplet\" class=\"chart triplet\" style=\"height: 220px; margin-bottom: 8px;\"></div>
<div id=\"charts\" class=\"grid\"></div>

<script>
const DATA = __PAYLOAD__;
const PRODUCTS = __PRODUCTS__;
const TRIPLET_SIGMA = 174.0;

const PROD_SEL = document.getElementById('product');
PRODUCTS.forEach(p => {
  const o = document.createElement('option'); o.value = p; o.textContent = p.replace('SNACKPACK_', ''); PROD_SEL.appendChild(o);
});

function logReturns(mid, k) {
  const out = new Array(mid.length).fill(null);
  for (let i = k; i < mid.length; i++) {
    const a = mid[i], b = mid[i - k];
    if (a != null && b != null && b > 0 && a > 0) out[i] = Math.log(a / b);
  }
  return out;
}

function rollingZ(arr, W) {
  const z = new Array(arr.length).fill(null);
  const buf = []; let sum = 0; let sumsq = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v != null && isFinite(v)) {
      buf.push(v); sum += v; sumsq += v * v;
      if (buf.length > W) { const old = buf.shift(); sum -= old; sumsq -= old * old; }
      if (buf.length >= 5) {
        const n = buf.length;
        const mean = sum / n;
        const varr = Math.max(sumsq / n - mean * mean, 0);
        const sd = Math.sqrt(varr);
        if (sd > 1e-12) z[i] = (v - mean) / sd;
      }
    }
  }
  return z;
}

function drawBasketPanel() {
  const day = document.getElementById('day').value;
  const showRails = document.getElementById('basketRails').checked;
  const b = DATA[day].baskets;
  const traces = [];
  if (showRails) {
    traces.push({ x: b.t, y: b.sum_bid, mode: 'lines', name: 'sum_bids − 50,221',
      line: { color: '#3aa66d', width: 1, dash: 'dot' },
      hovertemplate: 't=%{x}<br>sum_bids−50,221=%{y:.1f}<extra></extra>' });
    traces.push({ x: b.t, y: b.sum_ask, mode: 'lines', name: 'sum_asks − 50,221',
      line: { color: '#c75c5c', width: 1, dash: 'dot' },
      hovertemplate: 't=%{x}<br>sum_asks−50,221=%{y:.1f}<extra></extra>' });
  }
  traces.push({ x: b.t, y: b.sum_mid, mode: 'lines', name: 'sum_mids − 50,221',
    line: { color: '#7aa2f7', width: 1.5 },
    hovertemplate: 't=%{x}<br>sum_mids−50,221=%{y:.2f}<extra></extra>' });
  const layout = {
    title: { text: 'BASKET SUM SPREAD = sum(5 mids) − 50,221  (loose, σ≈190)', font: { size: 13, color: '#e6e6e6' } },
    paper_bgcolor: '#11151c', plot_bgcolor: '#0a0d12',
    font: { color: '#e6e6e6' },
    margin: { l: 60, r: 16, t: 30, b: 36 },
    height: 220,
    showlegend: true, legend: { orientation: 'h', y: -0.15, font: { size: 11 } },
    hovermode: 'closest',
    xaxis: { gridcolor: '#1f2430', zerolinecolor: '#1f2430', title: 'timestamp' },
    yaxis: { gridcolor: '#1f2430', zerolinecolor: '#2a3a30', title: '$ vs 50,221', zeroline: true, zerolinewidth: 1.2 },
    shapes: [
      { type: 'line', xref: 'x domain', yref: 'y', x0: 0, x1: 1, y0: 0, y1: 0, line: { color: '#5b8a6a', width: 1.2 } },
    ],
  };
  Plotly.newPlot(document.getElementById('basket'), traces, layout, { displaylogo: false, responsive: true, scrollZoom: true });
}

function drawTripletPanel() {
  const day = document.getElementById('day').value;
  const showRails = document.getElementById('basketRails').checked;
  const b = DATA[day].baskets;
  const zThr = parseFloat(document.getElementById('zThr').value);
  const traces = [];
  if (showRails) {
    traces.push({ x: b.t, y: b.trip_bid, mode: 'lines', name: 'spread (sum_bids)',
      line: { color: '#3aa66d', width: 1, dash: 'dot' },
      hovertemplate: 't=%{x}<br>spread_bid=%{y:.1f}<extra></extra>' });
    traces.push({ x: b.t, y: b.trip_ask, mode: 'lines', name: 'spread (sum_asks)',
      line: { color: '#c75c5c', width: 1, dash: 'dot' },
      hovertemplate: 't=%{x}<br>spread_ask=%{y:.1f}<extra></extra>' });
  }
  traces.push({ x: b.t, y: b.trip_mid, mode: 'lines', name: 'spread (sum_mids)',
    line: { color: '#bb9af7', width: 1.5 },
    hovertemplate: 't=%{x}<br>spread=%{y:.2f}<extra></extra>' });
  const layout = {
    title: { text: 'TRIPLET MR SPREAD = (PIST+RASP+STRAW) + 2·(CHOC+VAN) − 70,160  (σ=174, HL=409)', font: { size: 13, color: '#e6e6e6' } },
    paper_bgcolor: '#11151c', plot_bgcolor: '#0a0d12',
    font: { color: '#e6e6e6' },
    margin: { l: 60, r: 16, t: 30, b: 36 },
    height: 220,
    showlegend: true, legend: { orientation: 'h', y: -0.15, font: { size: 11 } },
    hovermode: 'closest',
    xaxis: { gridcolor: '#1f2430', zerolinecolor: '#1f2430', title: 'timestamp' },
    yaxis: { gridcolor: '#1f2430', zerolinecolor: '#2a3a30', title: '$ vs fair', zeroline: true, zerolinewidth: 1.2 },
    shapes: [
      { type: 'line', xref: 'x domain', yref: 'y', x0: 0, x1: 1, y0: 0, y1: 0, line: { color: '#5b8a6a', width: 1.2 } },
      { type: 'line', xref: 'x domain', yref: 'y', x0: 0, x1: 1, y0: zThr*TRIPLET_SIGMA, y1: zThr*TRIPLET_SIGMA, line: { color: '#ff6b6b', width: 1, dash: 'dash' } },
      { type: 'line', xref: 'x domain', yref: 'y', x0: 0, x1: 1, y0: -zThr*TRIPLET_SIGMA, y1: -zThr*TRIPLET_SIGMA, line: { color: '#3ddc97', width: 1, dash: 'dash' } },
    ],
  };
  Plotly.newPlot(document.getElementById('triplet'), traces, layout, { displaylogo: false, responsive: true, scrollZoom: true });
}

function buildTraces(day, prod, opts) {
  const px = DATA[day].prices[prod];
  const tr = DATA[day].trades[prod];
  const traces = [];
  traces.push({ x: px.t, y: px.mid, mode: 'lines', name: 'mid', line: { color: '#7aa2f7', width: 1 }, xaxis: 'x', yaxis: 'y', hovertemplate: 't=%{x}<br>mid=%{y}<extra></extra>' });
  if (opts.showBidAsk) {
    traces.push({ x: px.t, y: px.bid, mode: 'lines', name: 'bid_1', line: { color: '#3aa66d', width: 1, dash: 'dot' }, xaxis: 'x', yaxis: 'y', hovertemplate: 't=%{x}<br>bid=%{y}<extra></extra>' });
    traces.push({ x: px.t, y: px.ask, mode: 'lines', name: 'ask_1', line: { color: '#c75c5c', width: 1, dash: 'dot' }, xaxis: 'x', yaxis: 'y', hovertemplate: 't=%{x}<br>ask=%{y}<extra></extra>' });
  }
  if (opts.showTrades) {
    const groups = { lift: { x: [], y: [], q: [] }, hit: { x: [], y: [], q: [] }, flat: { x: [], y: [], q: [] } };
    for (let i = 0; i < tr.t.length; i++) {
      const g = groups[tr.side[i]];
      g.x.push(tr.t[i]); g.y.push(tr.px[i]); g.q.push(tr.qty[i]);
    }
    const colorMap = { lift: '#ff6b6b', hit: '#3ddc97', flat: '#cccccc' };
    const labelMap = { lift: 'trade@ask', hit: 'trade@bid', flat: 'trade@mid' };
    for (const k of ['lift','hit','flat']) {
      if (groups[k].x.length === 0) continue;
      traces.push({
        x: groups[k].x, y: groups[k].y, mode: 'markers', name: labelMap[k],
        xaxis: 'x', yaxis: 'y',
        marker: { color: colorMap[k], size: groups[k].q.map(q => Math.min(4 + Math.sqrt(q) * 1.5, 14)), opacity: 0.8, line: { width: 0 } },
        customdata: groups[k].q,
        hovertemplate: 't=%{x}<br>px=%{y}<br>qty=%{customdata}<extra></extra>'
      });
    }
  }
  const ret = (opts.showLogRet || opts.showZ) ? logReturns(px.mid, opts.retWin) : null;
  if (opts.showLogRet) {
    traces.push({
      x: px.t, y: ret, mode: 'lines', name: `log ret (k=${opts.retWin})`,
      xaxis: opts.axRet.x, yaxis: opts.axRet.y,
      line: { color: '#e0af68', width: 1 },
      hovertemplate: 't=%{x}<br>log_ret=%{y:.5f}<extra></extra>'
    });
  }
  if (opts.showZ) {
    const z = rollingZ(ret, opts.zWin);
    traces.push({
      x: px.t, y: z, mode: 'lines', name: `Z (W=${opts.zWin})`,
      xaxis: opts.axZ.x, yaxis: opts.axZ.y,
      line: { color: '#bb9af7', width: 1 },
      hovertemplate: 't=%{x}<br>Z=%{y:.2f}<extra></extra>'
    });
  }
  return traces;
}

function render() {
  drawBasketPanel();
  drawTripletPanel();

  const day = document.getElementById('day').value;
  const layout = document.getElementById('layout').value;
  const showBidAsk = document.getElementById('showBidAsk').checked;
  const showTrades = document.getElementById('showTrades').checked;
  const showLogRet = document.getElementById('showLogRet').checked;
  const retWin = parseInt(document.getElementById('retWin').value, 10);
  const showZ = document.getElementById('showZ').checked;
  const zWin = parseInt(document.getElementById('zWin').value, 10);
  const zThr = parseFloat(document.getElementById('zThr').value);
  const prodWrap = document.getElementById('prodWrap');
  prodWrap.style.display = (layout === 'single') ? '' : 'none';

  const container = document.getElementById('charts');
  container.innerHTML = '';

  const panels = ['price'];
  if (showLogRet) panels.push('ret');
  if (showZ) panels.push('z');

  const axMap = {};
  panels.forEach((name, idx) => {
    const suffix = idx === 0 ? '' : String(idx + 1);
    axMap[name] = { x: 'x' + suffix, y: 'y' + suffix };
  });
  const opts = {
    showBidAsk, showTrades, showLogRet, showZ, retWin, zWin, zThr,
    axRet: axMap.ret || { x: 'x', y: 'y' },
    axZ: axMap.z || { x: 'x', y: 'y' },
  };

  function domainsFor(n) {
    if (n === 1) return [[0, 1]];
    if (n === 2) return [[0.34, 1], [0, 0.28]];
    return [[0.52, 1], [0.28, 0.48], [0, 0.22]];
  }

  const baseLayout = (title, h) => {
    const lay = {
      title: { text: title, font: { size: 13, color: '#e6e6e6' } },
      paper_bgcolor: '#11151c', plot_bgcolor: '#11151c',
      font: { color: '#e6e6e6' },
      height: h, margin: { l: 60, r: 16, t: 28, b: 36 },
      showlegend: false, hovermode: 'closest', shapes: [],
    };
    const doms = domainsFor(panels.length);
    panels.forEach((name, i) => {
      const suffix = i === 0 ? '' : String(i + 1);
      const xKey = 'xaxis' + suffix;
      const yKey = 'yaxis' + suffix;
      const isLast = (i === panels.length - 1);
      const xaxisCfg = { domain: [0, 1], anchor: 'y' + suffix, gridcolor: '#1f2430', zerolinecolor: '#1f2430' };
      if (i === 0) {
        if (panels.length > 1) xaxisCfg.matches = 'x' + String(panels.length);
        xaxisCfg.showticklabels = isLast;
        if (isLast) xaxisCfg.title = 'timestamp';
      } else {
        xaxisCfg.matches = 'x';
        xaxisCfg.showticklabels = isLast;
        if (isLast) xaxisCfg.title = 'timestamp';
      }
      lay[xKey] = xaxisCfg;
      const yaxisCfg = { domain: doms[i], gridcolor: '#1f2430', zerolinecolor: '#2e3340', zeroline: (name !== 'price') };
      if (name === 'price') yaxisCfg.title = 'price';
      else if (name === 'ret') yaxisCfg.title = `log ret (k=${retWin})`;
      else if (name === 'z') yaxisCfg.title = `Z (W=${zWin})`;
      lay[yKey] = yaxisCfg;
      if (name === 'ret') {
        lay.shapes.push({ type: 'line', xref: 'x' + suffix + ' domain', yref: 'y' + suffix, x0: 0, x1: 1, y0: 0, y1: 0, line: { color: '#444', width: 1 } });
      }
      if (name === 'z') {
        lay.shapes.push({ type: 'line', xref: 'x' + suffix + ' domain', yref: 'y' + suffix, x0: 0, x1: 1, y0: 0, y1: 0, line: { color: '#444', width: 1 } });
        lay.shapes.push({ type: 'line', xref: 'x' + suffix + ' domain', yref: 'y' + suffix, x0: 0, x1: 1, y0: zThr, y1: zThr, line: { color: '#ff6b6b', width: 1, dash: 'dash' } });
        lay.shapes.push({ type: 'line', xref: 'x' + suffix + ' domain', yref: 'y' + suffix, x0: 0, x1: 1, y0: -zThr, y1: -zThr, line: { color: '#3ddc97', width: 1, dash: 'dash' } });
      }
    });
    return lay;
  };

  const config = { displaylogo: false, responsive: true, scrollZoom: true };

  const heightFor = (base) => {
    if (panels.length === 1) return base;
    if (panels.length === 2) return Math.round(base * 1.4);
    return Math.round(base * 1.7);
  };

  if (layout === 'single') {
    const prod = PROD_SEL.value;
    const div = document.createElement('div'); div.className = 'chart';
    container.appendChild(div);
    Plotly.newPlot(div, buildTraces(day, prod, opts), baseLayout(prod, heightFor(600)), config);
  } else {
    PRODUCTS.forEach(prod => {
      const div = document.createElement('div'); div.className = 'chart';
      container.appendChild(div);
      Plotly.newPlot(div, buildTraces(day, prod, opts), baseLayout(prod.replace('SNACKPACK_',''), heightFor(280)), config);
    });
  }
}

['day','layout','product','showBidAsk','showTrades','showLogRet','retWin','showZ','zWin','zThr','basketRails'].forEach(id => {
  document.getElementById(id).addEventListener('change', render);
});
render();
</script>
</body>
</html>
"""
    html = html.replace("__PAYLOAD__", payload).replace("__PRODUCTS__", json.dumps(PRODUCTS))
    OUT.write_text(html)
    print(f"Wrote {OUT} ({OUT.stat().st_size/1024/1024:.2f} MB)")


if __name__ == "__main__":
    build()
