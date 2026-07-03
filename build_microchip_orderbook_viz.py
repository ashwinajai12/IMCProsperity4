"""Build a self-contained HTML order-book heatmap for MICROCHIP across R5 days 2/3/4.

Each chip gets a heatmap whose y-axis is integer price levels and x-axis is timestamps
stitched as t = day_index * 1_000_000 + raw_timestamp. At each downsampled timestamp the
3-deep bid and 3-deep ask sides are shaded (green = bid volume, red = ask volume); the
mid price is overlaid as a blue line.

Downsampled by DOWNSAMPLE_K to keep payload + render light. Bump it down to 1 if you
want every tick (file becomes ~10x bigger and slower to draw).
"""
import csv
import json
import math
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/microchip_orderbook_viz.html")

PRODUCTS = [
    "MICROCHIP_CIRCLE",
    "MICROCHIP_OVAL",
    "MICROCHIP_RECTANGLE",
    "MICROCHIP_SQUARE",
    "MICROCHIP_TRIANGLE",
]
DAYS = [2, 3, 4]
DOWNSAMPLE_K = 10  # take every 10th tick (raw spacing 100 ts -> 1000 ts effective)


def parse_int(x):
    if x is None or x == "":
        return None
    try:
        return int(float(x))
    except ValueError:
        return None


def parse_float(x):
    if x is None or x == "":
        return None
    try:
        return float(x)
    except ValueError:
        return None


def load_chip_all_days(chip):
    """Return downsampled, stitched arrays for one chip across all DAYS."""
    out = {"t": [], "mid": [], "bid_p": [], "bid_v": [], "ask_p": [], "ask_v": []}
    for di, day in enumerate(DAYS):
        path = ROOT / f"prices_round_5_day_{day}.csv"
        idx_in_day = 0
        with path.open() as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                if row["product"] != chip:
                    continue
                if idx_in_day % DOWNSAMPLE_K == 0:
                    t = di * 1_000_000 + int(row["timestamp"])
                    out["t"].append(t)
                    out["mid"].append(parse_float(row["mid_price"]))
                    out["bid_p"].append([parse_int(row[f"bid_price_{k}"]) for k in (1, 2, 3)])
                    out["bid_v"].append([parse_int(row[f"bid_volume_{k}"]) for k in (1, 2, 3)])
                    out["ask_p"].append([parse_int(row[f"ask_price_{k}"]) for k in (1, 2, 3)])
                    out["ask_v"].append([parse_int(row[f"ask_volume_{k}"]) for k in (1, 2, 3)])
                idx_in_day += 1
    return out


HTML_TEMPLATE = """<!doctype html>
<html lang=\"en\">
<head>
<meta charset=\"utf-8\"/>
<title>MICROCHIP order book — R5 days 2/3/4</title>
<script src=\"https://cdn.plot.ly/plotly-2.35.2.min.js\"></script>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; margin: 16px; background: #0e1117; color: #e6e6e6; }
  h1 { font-size: 18px; margin: 0 0 12px; }
  .controls { display: flex; gap: 16px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
  label { font-size: 13px; }
  select, button { background: #1c1f26; color: #e6e6e6; border: 1px solid #2e3340; padding: 6px 10px; border-radius: 4px; font-size: 13px; }
  .grid { display: grid; grid-template-columns: 1fr; gap: 8px; }
  .chart { background: #11151c; border: 1px solid #1f2430; border-radius: 4px; }
  .legend { font-size: 12px; color: #aaa; margin-bottom: 8px; }
  .legend span { margin-right: 14px; }
  .sw { display: inline-block; width: 12px; height: 12px; vertical-align: middle; border-radius: 2px; margin-right: 4px; }
</style>
</head>
<body>
<h1>MICROCHIP order book — R5 days 2/3/4 (3-deep, downsampled every __K__ ticks)</h1>
<div class=\"controls\">
  <label>Layout: <select id=\"layout\">
    <option value=\"stack\">Stacked (all 5)</option>
    <option value=\"single\">Single chip</option>
  </select></label>
  <label id=\"prodWrap\" style=\"display:none\">Chip: <select id=\"product\"></select></label>
  <label>Volume scale:
    <select id=\"vscale\">
      <option value=\"linear\">linear</option>
      <option value=\"sqrt\" selected>sqrt</option>
      <option value=\"log\">log</option>
    </select>
  </label>
  <label><input type=\"checkbox\" id=\"showMid\" checked/> Show mid line</label>
  <label><input type=\"checkbox\" id=\"showBoundary\" checked/> Day boundaries</label>
</div>
<div class=\"legend\">
  <span><span class=\"sw\" style=\"background:rgba(58,166,109,1)\"></span>bid depth (3 levels)</span>
  <span><span class=\"sw\" style=\"background:rgba(199,92,92,1)\"></span>ask depth (3 levels)</span>
  <span><span class=\"sw\" style=\"background:#7aa2f7\"></span>mid price</span>
  <span style=\"color:#888\">|  brighter = larger resting size at that level/time</span>
</div>
<div id=\"charts\" class=\"grid\"></div>

<script>
const DATA = __PAYLOAD__;
const PRODUCTS = __PRODUCTS__;
const DAY_BOUNDARIES = [1000000, 2000000];

const PROD_SEL = document.getElementById('product');
PRODUCTS.forEach(p => {
  const o = document.createElement('option'); o.value = p; o.textContent = p.replace('MICROCHIP_', ''); PROD_SEL.appendChild(o);
});

function buildHeatmaps(prod) {
  const d = DATA[prod];
  const t = d.t;
  // Find integer price range covered by any of the 3 levels of bid/ask
  let pMin = Infinity, pMax = -Infinity;
  for (let i = 0; i < t.length; i++) {
    for (let k = 0; k < 3; k++) {
      const bp = d.bid_p[i][k]; if (bp != null) { if (bp < pMin) pMin = bp; if (bp > pMax) pMax = bp; }
      const ap = d.ask_p[i][k]; if (ap != null) { if (ap < pMin) pMin = ap; if (ap > pMax) pMax = ap; }
    }
  }
  if (!isFinite(pMin) || !isFinite(pMax)) return null;
  const prices = []; for (let p = pMin; p <= pMax; p++) prices.push(p);
  const pIdx = {}; prices.forEach((p, i) => pIdx[p] = i);

  const nP = prices.length, nT = t.length;
  // 0 means "no level here" -> rendered transparent via colorscale stop at 0
  const zBid = [], zAsk = [];
  for (let i = 0; i < nP; i++) { zBid.push(new Array(nT).fill(0)); zAsk.push(new Array(nT).fill(0)); }
  for (let j = 0; j < nT; j++) {
    for (let k = 0; k < 3; k++) {
      const bp = d.bid_p[j][k], bv = d.bid_v[j][k];
      if (bp != null && bv != null) zBid[pIdx[bp]][j] = bv;
      const ap = d.ask_p[j][k], av = d.ask_v[j][k];
      if (ap != null && av != null) zAsk[pIdx[ap]][j] = av;
    }
  }

  // Volume scale transform
  const scale = document.getElementById('vscale').value;
  function tx(v) {
    if (v === 0 || v == null) return 0;
    if (scale === 'sqrt') return Math.sqrt(v);
    if (scale === 'log') return Math.log(1 + v);
    return v;
  }
  let vMaxB = 0, vMaxA = 0;
  const zBidT = zBid.map(row => row.map(v => { const x = tx(v); if (x > vMaxB) vMaxB = x; return x; }));
  const zAskT = zAsk.map(row => row.map(v => { const x = tx(v); if (x > vMaxA) vMaxA = x; return x; }));
  return { t, prices, zBid: zBidT, zAsk: zAskT, mid: d.mid, vMaxB, vMaxA, pMin, pMax };
}

function bidColorscale() {
  return [
    [0,    'rgba(58,166,109,0.0)'],
    [0.0001,'rgba(58,166,109,0.18)'],
    [0.4,  'rgba(58,166,109,0.55)'],
    [1.0,  'rgba(58,166,109,1.0)'],
  ];
}
function askColorscale() {
  return [
    [0,    'rgba(199,92,92,0.0)'],
    [0.0001,'rgba(199,92,92,0.18)'],
    [0.4,  'rgba(199,92,92,0.55)'],
    [1.0,  'rgba(199,92,92,1.0)'],
  ];
}

function buildTraces(prod) {
  const h = buildHeatmaps(prod);
  if (!h) return [];
  const traces = [];
  traces.push({
    type: 'heatmap', name: 'bids',
    x: h.t, y: h.prices, z: h.zBid,
    colorscale: bidColorscale(), showscale: false,
    zmin: 0, zmax: Math.max(h.vMaxB, 1),
    xgap: 0, ygap: 0,
    hovertemplate: 't=%{x}<br>price=%{y}<br>bid_vol=%{z}<extra>bid</extra>',
  });
  traces.push({
    type: 'heatmap', name: 'asks',
    x: h.t, y: h.prices, z: h.zAsk,
    colorscale: askColorscale(), showscale: false,
    zmin: 0, zmax: Math.max(h.vMaxA, 1),
    xgap: 0, ygap: 0,
    hovertemplate: 't=%{x}<br>price=%{y}<br>ask_vol=%{z}<extra>ask</extra>',
  });
  if (document.getElementById('showMid').checked) {
    traces.push({
      type: 'scattergl', mode: 'lines', name: 'mid',
      x: h.t, y: h.mid,
      line: { color: '#7aa2f7', width: 1.2 },
      hovertemplate: 't=%{x}<br>mid=%{y}<extra>mid</extra>',
    });
  }
  return traces;
}

function baseLayout(title, height) {
  const shapes = [];
  if (document.getElementById('showBoundary').checked) {
    DAY_BOUNDARIES.forEach(bx => {
      shapes.push({
        type: 'line', xref: 'x', yref: 'paper',
        x0: bx, x1: bx, y0: 0, y1: 1,
        line: { color: '#888', width: 1, dash: 'dot' },
      });
    });
  }
  const ann = [];
  for (let i = 0; i < 3; i++) {
    ann.push({
      xref: 'x', yref: 'paper',
      x: i * 1000000 + 500000, y: 1.0,
      text: 'day ' + [2, 3, 4][i],
      showarrow: false,
      font: { size: 10, color: '#8a8f99' },
      yanchor: 'bottom',
    });
  }
  return {
    title: { text: title, font: { size: 13, color: '#e6e6e6' } },
    paper_bgcolor: '#11151c', plot_bgcolor: '#0a0d12',
    font: { color: '#e6e6e6' },
    height: height,
    margin: { l: 60, r: 16, t: 28, b: 36 },
    xaxis: { gridcolor: '#1f2430', zerolinecolor: '#1f2430', title: 'timestamp (stitched)' },
    yaxis: { gridcolor: '#1f2430', zerolinecolor: '#1f2430', title: 'price' },
    shapes, annotations: ann,
    showlegend: false,
    hovermode: 'closest',
  };
}

function render() {
  const layout = document.getElementById('layout').value;
  document.getElementById('prodWrap').style.display = (layout === 'single') ? '' : 'none';
  const container = document.getElementById('charts');
  container.innerHTML = '';
  const config = { displaylogo: false, responsive: true, scrollZoom: true };
  if (layout === 'single') {
    const prod = PROD_SEL.value;
    const div = document.createElement('div'); div.className = 'chart';
    container.appendChild(div);
    Plotly.newPlot(div, buildTraces(prod), baseLayout(prod, 620), config);
  } else {
    PRODUCTS.forEach(prod => {
      const div = document.createElement('div'); div.className = 'chart';
      container.appendChild(div);
      Plotly.newPlot(div, buildTraces(prod), baseLayout(prod.replace('MICROCHIP_', ''), 280), config);
    });
  }
}

['layout','product','vscale','showMid','showBoundary'].forEach(id => {
  document.getElementById(id).addEventListener('change', render);
});
render();
</script>
</body>
</html>
"""


def main():
    data = {p: load_chip_all_days(p) for p in PRODUCTS}
    payload = json.dumps(data, separators=(",", ":"))
    html = (HTML_TEMPLATE
            .replace("__PAYLOAD__", payload)
            .replace("__PRODUCTS__", json.dumps(PRODUCTS))
            .replace("__K__", str(DOWNSAMPLE_K)))
    OUT.write_text(html)
    print(f"Wrote {OUT} ({OUT.stat().st_size/1024/1024:.2f} MB)")
    for p in PRODUCTS:
        print(f"  {p}: {len(data[p]['t'])} downsampled points (every {DOWNSAMPLE_K} ticks)")


if __name__ == "__main__":
    main()
