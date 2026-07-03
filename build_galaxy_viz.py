"""Build a self-contained HTML visualizer for Galaxy Sounds products across R5 days 2/3/4."""
import csv
import json
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/galaxy_sounds_viz.html")

PRODUCTS = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
DAYS = [2, 3, 4]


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
    # Build a quick lookup: prod -> list of (timestamp, mid) for nearest-mid coloring.
    mids = {}
    for prod, d in prices_by_prod.items():
        mids[prod] = dict(zip(d["t"], d["mid"]))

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
                side = "lift"  # buyer aggressor (hit ask)
            elif px < mid:
                side = "hit"   # seller aggressor (hit bid)
            else:
                side = "flat"
            out[prod]["t"].append(ts)
            out[prod]["px"].append(px)
            out[prod]["qty"].append(qty)
            out[prod]["side"].append(side)
    return out


def build():
    data = {}
    for day in DAYS:
        prices = load_prices(day)
        trades = load_trades(day, prices)
        data[str(day)] = {"prices": prices, "trades": trades}

    payload = json.dumps(data, separators=(",", ":"))

    html = """<!doctype html>
<html lang=\"en\">
<head>
<meta charset=\"utf-8\"/>
<title>Galaxy Sounds — R5 Visualizer</title>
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
<h1>Galaxy Sounds — R5 Day 2/3/4</h1>
<div class=\"controls\">
  <label>Day: <select id=\"day\"><option value=\"2\">2</option><option value=\"3\">3</option><option value=\"4\">4</option></select></label>
  <label>Layout: <select id=\"layout\"><option value=\"stack\">Stacked (all 5)</option><option value=\"single\">Single product</option></select></label>
  <label id=\"prodWrap\" style=\"display:none\">Product: <select id=\"product\"></select></label>
  <label><input type=\"checkbox\" id=\"showBidAsk\" checked/> Show bid/ask</label>
  <label><input type=\"checkbox\" id=\"showTrades\" checked/> Show trades</label>
  <label><input type=\"checkbox\" id=\"showLogRet\"/> Show log returns</label>
  <label>Δ window: <select id=\"retWin\"><option value=\"1\">1</option><option value=\"5\">5</option><option value=\"10\">10</option><option value=\"50\">50</option></select></label>
  <label><input type=\"checkbox\" id=\"showZ\"/> Show Z-score</label>
  <label>Z window: <select id=\"zWin\"><option value=\"50\">50</option><option value=\"100\" selected>100</option><option value=\"200\">200</option><option value=\"500\">500</option><option value=\"1000\">1000</option></select></label>
  <label>Z thr: <select id=\"zThr\"><option value=\"1.5\">1.5</option><option value=\"2\" selected>2</option><option value=\"2.5\">2.5</option><option value=\"3\">3</option></select></label>
</div>
<div class=\"legend\">
  <span><span class=\"sw\" style=\"background:#7aa2f7\"></span>mid</span>
  <span><span class=\"sw\" style=\"background:#3aa66d\"></span>bid_1</span>
  <span><span class=\"sw\" style=\"background:#c75c5c\"></span>ask_1</span>
  <span><span class=\"sw\" style=\"background:#ff6b6b\"></span>trade @ ask (lift)</span>
  <span><span class=\"sw\" style=\"background:#3ddc97\"></span>trade @ bid (hit)</span>
  <span><span class=\"sw\" style=\"background:#cccccc\"></span>trade @ mid</span>
  <span><span class=\"sw\" style=\"background:#e0af68\"></span>log return (k-tick)</span>
  <span><span class=\"sw\" style=\"background:#bb9af7\"></span>rolling Z-score</span>
</div>
<div id=\"charts\" class=\"grid\"></div>

<script>
const DATA = __PAYLOAD__;
const PRODUCTS = __PRODUCTS__;

const PROD_SEL = document.getElementById('product');
PRODUCTS.forEach(p => {
  const o = document.createElement('option'); o.value = p; o.textContent = p.replace('GALAXY_SOUNDS_', ''); PROD_SEL.appendChild(o);
});

function logReturns(mid, k) {
  const out = new Array(mid.length).fill(null);
  for (let i = k; i < mid.length; i++) {
    const a = mid[i], b = mid[i - k];
    if (a != null && b != null && b > 0 && a > 0) out[i] = Math.log(a / b);
  }
  return out;
}

// Rolling Z-score of an array (with nulls allowed). For each i, look at last W
// non-null values strictly including i; Z = (x[i] - mean) / std (ddof=0). Need >= 5 obs.
function rollingZ(arr, W) {
  const z = new Array(arr.length).fill(null);
  // Ring buffer of last W finite values
  const buf = []; let sum = 0; let sumsq = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v != null && isFinite(v)) {
      buf.push(v); sum += v; sumsq += v * v;
      if (buf.length > W) {
        const old = buf.shift(); sum -= old; sumsq -= old * old;
      }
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

function buildTraces(day, prod, opts) {
  const px = DATA[day].prices[prod];
  const tr = DATA[day].trades[prod];
  const traces = [];
  // Price-panel traces -> xaxis/yaxis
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
        marker: { color: colorMap[k], size: groups[k].q.map(q => Math.min(4 + Math.sqrt(q) * 1.5, 14)), opacity: 0.7, line: { width: 0 } },
        customdata: groups[k].q,
        hovertemplate: 't=%{x}<br>px=%{y}<br>qty=%{customdata}<extra></extra>'
      });
    }
  }
  const ret = (opts.showLogRet || opts.showZ) ? logReturns(px.mid, opts.retWin) : null;
  // Log-returns panel
  if (opts.showLogRet) {
    traces.push({
      x: px.t, y: ret, mode: 'lines', name: `log ret (k=${opts.retWin})`,
      xaxis: opts.axRet.x, yaxis: opts.axRet.y,
      line: { color: '#e0af68', width: 1 },
      hovertemplate: 't=%{x}<br>log_ret=%{y:.5f}<extra></extra>'
    });
  }
  // Z-score panel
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

  // Build per-panel axis assignments. Always have a price panel; add ret/Z conditionally.
  // Axes: price -> x/y, ret -> x2/y2, z -> x3/y3 (if both); if only one of ret/Z, it uses x2/y2.
  const panels = ['price'];
  if (showLogRet) panels.push('ret');
  if (showZ) panels.push('z');

  const axMap = {};
  panels.forEach((name, idx) => {
    const suffix = idx === 0 ? '' : String(idx + 1);
    axMap[name] = { x: 'x' + suffix, y: 'y' + suffix, xRef: 'x' + suffix, yRef: 'y' + suffix, idx };
  });
  const opts = {
    showBidAsk, showTrades, showLogRet, showZ, retWin, zWin, zThr,
    axRet: axMap.ret || { x: 'x', y: 'y' },
    axZ: axMap.z || { x: 'x', y: 'y' },
  };

  // Stack vertically: price gets the lion's share; subordinate panels split the rest.
  function domainsFor(n) {
    if (n === 1) return [[0, 1]];
    if (n === 2) return [[0.34, 1], [0, 0.28]];
    return [[0.52, 1], [0.28, 0.48], [0, 0.22]]; // top-down
  }

  const baseLayout = (title, h) => {
    const lay = {
      title: { text: title, font: { size: 13, color: '#e6e6e6' } },
      paper_bgcolor: '#11151c', plot_bgcolor: '#11151c',
      font: { color: '#e6e6e6' },
      height: h, margin: { l: 60, r: 16, t: 28, b: 36 },
      showlegend: false,
      hovermode: 'closest',
      shapes: [],
    };
    const doms = domainsFor(panels.length);
    panels.forEach((name, i) => {
      const suffix = i === 0 ? '' : String(i + 1);
      const xKey = 'xaxis' + suffix;
      const yKey = 'yaxis' + suffix;
      const isLast = (i === panels.length - 1);
      // Sync x-axes: panels 2/3 match panel 1
      const xaxisCfg = {
        domain: [0, 1],
        anchor: 'y' + suffix,
        gridcolor: '#1f2430', zerolinecolor: '#1f2430',
      };
      if (i === 0) {
        if (panels.length > 1) xaxisCfg.matches = 'x' + String(panels.length); // match the bottom-most x
        xaxisCfg.showticklabels = isLast;
        if (isLast) xaxisCfg.title = 'timestamp';
      } else {
        xaxisCfg.matches = 'x';
        xaxisCfg.showticklabels = isLast;
        if (isLast) xaxisCfg.title = 'timestamp';
      }
      lay[xKey] = xaxisCfg;
      const yaxisCfg = {
        domain: doms[i],
        gridcolor: '#1f2430', zerolinecolor: '#2e3340',
        zeroline: (name !== 'price'),
      };
      if (name === 'price') yaxisCfg.title = 'price';
      else if (name === 'ret') yaxisCfg.title = `log ret (k=${retWin})`;
      else if (name === 'z') yaxisCfg.title = `Z (W=${zWin})`;
      lay[yKey] = yaxisCfg;
      // Zero line for return panel
      if (name === 'ret') {
        lay.shapes.push({ type: 'line', xref: 'x' + suffix + ' domain', yref: 'y' + suffix, x0: 0, x1: 1, y0: 0, y1: 0, line: { color: '#444', width: 1 } });
      }
      // ±zThr threshold lines + 0 line on Z panel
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
      Plotly.newPlot(div, buildTraces(day, prod, opts), baseLayout(prod.replace('GALAXY_SOUNDS_',''), heightFor(280)), config);
    });
  }
}

['day','layout','product','showBidAsk','showTrades','showLogRet','retWin','showZ','zWin','zThr'].forEach(id => {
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
