"""Order-book visualizer for the 5 Galaxy Sounds products across R5 days 2/3/4.

Shows for the selected product:
  - mid_price line (blue)
  - 3 bid levels (green shades, dark = best, light = deepest)
  - 3 ask levels (red shades, dark = best, light = deepest)
  - optional volume bubbles at each level (size scales with volume)
  - optional fill between bid_1 and ask_1 to visualize the touch spread

Day boundaries marked with dotted vertical lines.
"""
import csv
import json
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/galaxy_orderbook_viz.html")

PRODUCTS = [
    "GALAXY_SOUNDS_BLACK_HOLES",
    "GALAXY_SOUNDS_DARK_MATTER",
    "GALAXY_SOUNDS_PLANETARY_RINGS",
    "GALAXY_SOUNDS_SOLAR_FLAMES",
    "GALAXY_SOUNDS_SOLAR_WINDS",
]
DAYS = [2, 3, 4]


def load_day(day):
    out = {p: {"t": [], "mid": [],
                "b1p": [], "b1v": [], "b2p": [], "b2v": [], "b3p": [], "b3v": [],
                "a1p": [], "a1v": [], "a2p": [], "a2v": [], "a3p": [], "a3v": []}
           for p in PRODUCTS}
    path = ROOT / f"prices_round_5_day_{day}.csv"
    with path.open() as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            prod = row["product"]
            if prod not in out: continue
            d = out[prod]
            ts = int(row["timestamp"])
            t_offset = ts + (day - 2) * 1_000_000
            d["t"].append(t_offset)
            for k_csv, k_out in [
                ("bid_price_1","b1p"),("bid_volume_1","b1v"),
                ("bid_price_2","b2p"),("bid_volume_2","b2v"),
                ("bid_price_3","b3p"),("bid_volume_3","b3v"),
                ("ask_price_1","a1p"),("ask_volume_1","a1v"),
                ("ask_price_2","a2p"),("ask_volume_2","a2v"),
                ("ask_price_3","a3p"),("ask_volume_3","a3v"),
                ("mid_price","mid"),
            ]:
                v = row.get(k_csv, "")
                d[k_out].append(float(v) if v else None)
    return out


def main():
    data = {}
    boundaries = []
    for day in DAYS:
        d = load_day(day)
        data[str(day)] = d
        # capture day boundaries from first product
        first_prod = PRODUCTS[0]
        if d[first_prod]["t"]:
            boundaries.append({"day": day, "t0": d[first_prod]["t"][0], "t1": d[first_prod]["t"][-1]})

    # Combined: stitch days together by appending in order
    combined = {p: {k: [] for k in data["2"][PRODUCTS[0]]} for p in PRODUCTS}
    for day in DAYS:
        for p in PRODUCTS:
            for k in combined[p]:
                combined[p][k].extend(data[str(day)][p][k])

    payload = {
        "products": PRODUCTS,
        "days": DAYS,
        "boundaries": boundaries,
        "byday": data,
        "combined": combined,
    }

    html = HTML.replace("__PAYLOAD__", json.dumps(payload, separators=(",", ":")))
    OUT.write_text(html)
    print(f"Wrote {OUT} ({OUT.stat().st_size/1024/1024:.2f} MB)")


HTML = """<!doctype html>
<html><head><meta charset="utf-8"/><title>Galaxy Order Book</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<style>
body { font-family: -apple-system, sans-serif; background: #0e1117; color: #e6e6e6; margin: 16px; }
h1 { font-size: 17px; margin: 0 0 10px; }
.controls { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; margin-bottom: 8px; }
label { font-size: 13px; }
select { background: #1c1f26; color: #e6e6e6; border: 1px solid #2e3340; padding: 5px 9px; border-radius: 4px; }
.legend { font-size: 12px; color: #aaa; margin-bottom: 10px; }
.legend span { margin-right: 14px; }
.sw { display: inline-block; width: 12px; height: 12px; vertical-align: middle; border-radius: 2px; margin-right: 4px; }
.grid { display: grid; grid-template-columns: 1fr; gap: 8px; }
.chart { background: #11151c; border: 1px solid #1f2430; border-radius: 4px; }
.stats { font-size: 12px; color: #aaa; margin-bottom: 8px; }
</style></head>
<body>
<h1>Galaxy Sounds — Order Book Visualizer (R5 days 2/3/4)</h1>
<div class="controls">
  <label>Day: <select id="day">
    <option value="all" selected>All (stitched)</option>
    <option value="2">2</option><option value="3">3</option><option value="4">4</option>
  </select></label>
  <label>Layout: <select id="layout">
    <option value="single" selected>Single product</option>
    <option value="stack">Stacked (all 5)</option>
  </select></label>
  <label id="prodWrap">Product: <select id="product"></select></label>
  <label><input type="checkbox" id="showMid" checked/> mid_price</label>
  <label><input type="checkbox" id="showLvl1" checked/> level 1 (best bid/ask)</label>
  <label><input type="checkbox" id="showLvl2"/> level 2</label>
  <label><input type="checkbox" id="showLvl3"/> level 3</label>
  <label><input type="checkbox" id="fillSpread" checked/> shade touch spread</label>
  <label><input type="checkbox" id="showVol"/> volume bubbles</label>
  <label><input type="checkbox" id="showMicro"/> micro-price overlay</label>
</div>
<div class="controls">
  <strong style="font-size:12px;color:#aaa">Microstructure panels (single-product only):</strong>
  <label><input type="checkbox" id="showSpread"/> spread width</label>
  <label>alert thr: <select id="alertSpread"><option value="0">off</option><option value="2">2</option><option value="3" selected>3</option><option value="5">5</option><option value="10">10</option></select></label>
  <label><input type="checkbox" id="showFlicker"/> flicker (mid wiggle)</label>
  <label>flicker win: <select id="flickerWin"><option value="20">20</option><option value="50" selected>50</option><option value="100">100</option><option value="500">500</option></select></label>
  <label><input type="checkbox" id="showOBI"/> OBI (level-1 imbalance)</label>
</div>
<div class="legend">
  <span><span class="sw" style="background:#7aa2f7"></span>mid</span>
  <span><span class="sw" style="background:#3aa66d"></span>bid_1 (best)</span>
  <span><span class="sw" style="background:#5cbf8a"></span>bid_2</span>
  <span><span class="sw" style="background:#86d0a8"></span>bid_3 (deepest)</span>
  <span><span class="sw" style="background:#c75c5c"></span>ask_1 (best)</span>
  <span><span class="sw" style="background:#d27e7e"></span>ask_2</span>
  <span><span class="sw" style="background:#e0a0a0"></span>ask_3 (deepest)</span>
  <span><span class="sw" style="background:#e0af68"></span>micro-price</span>
  <span><span class="sw" style="background:#bb9af7"></span>spread / flicker / OBI</span>
</div>
<div id="stats" class="stats"></div>
<div id="charts" class="grid"></div>

<script>
const D = __PAYLOAD__;
const PRODUCTS = D.products;

const PROD_SEL = document.getElementById('product');
PRODUCTS.forEach(p => {
  const o = document.createElement('option');
  o.value = p; o.textContent = p.replace('GALAXY_SOUNDS_', '');
  PROD_SEL.appendChild(o);
});
PROD_SEL.value = 'GALAXY_SOUNDS_DARK_MATTER';

function getSeries(day, prod) {
  if (day === 'all') return D.combined[prod];
  return D.byday[day][prod];
}

// Micro-price: bid_p * ask_v / (bid_v + ask_v) + ask_p * bid_v / (bid_v + ask_v)
// Cross-weighted: large bid_volume tilts price toward the ASK (heavy buyers push price up).
function microPrice(s) {
  const out = new Array(s.t.length).fill(null);
  for (let i = 0; i < s.t.length; i++) {
    const bp = s.b1p[i], ap = s.a1p[i], bv = s.b1v[i], av = s.a1v[i];
    if (bp == null || ap == null || bv == null || av == null) continue;
    const tot = bv + av;
    if (tot <= 0) continue;
    out[i] = (bp * av + ap * bv) / tot;
  }
  return out;
}

function spreadWidth(s) {
  const out = new Array(s.t.length).fill(null);
  for (let i = 0; i < s.t.length; i++) {
    if (s.b1p[i] != null && s.a1p[i] != null) out[i] = s.a1p[i] - s.b1p[i];
  }
  return out;
}

// Flicker = rolling sum of |Δmid| over window W. High value = mid is bouncing back and forth.
function flicker(s, W) {
  const m = s.mid;
  const absDiff = new Array(m.length).fill(0);
  for (let i = 1; i < m.length; i++) {
    if (m[i] != null && m[i-1] != null) absDiff[i] = Math.abs(m[i] - m[i-1]);
  }
  const out = new Array(m.length).fill(null);
  let sum = 0;
  for (let i = 0; i < m.length; i++) {
    sum += absDiff[i];
    if (i >= W) sum -= absDiff[i - W];
    if (i >= W - 1) out[i] = sum;
  }
  return out;
}

// OBI = (bid_v - ask_v) / (bid_v + ask_v); range [-1, +1].
function obi(s) {
  const out = new Array(s.t.length).fill(null);
  for (let i = 0; i < s.t.length; i++) {
    const bv = s.b1v[i], av = s.a1v[i];
    if (bv == null || av == null) continue;
    const tot = bv + av;
    if (tot <= 0) continue;
    out[i] = (bv - av) / tot;
  }
  return out;
}

function buildTraces(s, opts) {
  const t = s.t;
  const traces = [];

  if (opts.fillSpread && opts.showLvl1) {
    traces.push({
      x: t, y: s.a1p, mode: 'lines', name: 'spread fill (top)',
      line: { width: 0 }, hoverinfo: 'skip', showlegend: false
    });
    traces.push({
      x: t, y: s.b1p, mode: 'lines', name: 'spread fill', fill: 'tonexty',
      fillcolor: 'rgba(122, 162, 247, 0.10)',
      line: { width: 0 }, hoverinfo: 'skip', showlegend: false
    });
  }

  // Deepest first so they sit behind nearer levels
  if (opts.showLvl3) {
    traces.push({ x: t, y: s.b3p, mode: 'lines', name: 'bid_3', line: { color: '#86d0a8', width: 1, dash: 'dot' }, hovertemplate: 't=%{x}<br>bid_3=%{y}<extra></extra>' });
    traces.push({ x: t, y: s.a3p, mode: 'lines', name: 'ask_3', line: { color: '#e0a0a0', width: 1, dash: 'dot' }, hovertemplate: 't=%{x}<br>ask_3=%{y}<extra></extra>' });
  }
  if (opts.showLvl2) {
    traces.push({ x: t, y: s.b2p, mode: 'lines', name: 'bid_2', line: { color: '#5cbf8a', width: 1, dash: 'dash' }, hovertemplate: 't=%{x}<br>bid_2=%{y}<extra></extra>' });
    traces.push({ x: t, y: s.a2p, mode: 'lines', name: 'ask_2', line: { color: '#d27e7e', width: 1, dash: 'dash' }, hovertemplate: 't=%{x}<br>ask_2=%{y}<extra></extra>' });
  }
  if (opts.showLvl1) {
    traces.push({ x: t, y: s.b1p, mode: 'lines', name: 'bid_1', line: { color: '#3aa66d', width: 1.5 }, hovertemplate: 't=%{x}<br>bid_1=%{y}<extra></extra>' });
    traces.push({ x: t, y: s.a1p, mode: 'lines', name: 'ask_1', line: { color: '#c75c5c', width: 1.5 }, hovertemplate: 't=%{x}<br>ask_1=%{y}<extra></extra>' });
  }
  if (opts.showMid) {
    traces.push({ x: t, y: s.mid, mode: 'lines', name: 'mid', line: { color: '#7aa2f7', width: 2 }, hovertemplate: 't=%{x}<br>mid=%{y}<extra></extra>' });
  }
  if (opts.showMicro) {
    traces.push({ x: t, y: microPrice(s), mode: 'lines', name: 'micro', line: { color: '#e0af68', width: 1.2 }, hovertemplate: 't=%{x}<br>micro=%{y:.3f}<extra></extra>' });
  }

  if (opts.showVol) {
    function bubble(x, y, v, color, name) {
      const px = [], py = [], pv = [];
      for (let i = 0; i < x.length; i++) {
        if (y[i] != null && v[i] != null && v[i] > 0) { px.push(x[i]); py.push(y[i]); pv.push(v[i]); }
      }
      // subsample for performance: every Nth point
      const step = Math.max(1, Math.floor(px.length / 2000));
      const xs = [], ys = [], vs = [];
      for (let i = 0; i < px.length; i += step) { xs.push(px[i]); ys.push(py[i]); vs.push(pv[i]); }
      traces.push({
        x: xs, y: ys, mode: 'markers', name: name + ' vol',
        marker: { color, size: vs.map(v => Math.min(3 + Math.sqrt(v) * 1.0, 12)), opacity: 0.45, line: { width: 0 } },
        customdata: vs, hovertemplate: 't=%{x}<br>p=%{y}<br>vol=%{customdata}<extra>' + name + '</extra>'
      });
    }
    if (opts.showLvl3) { bubble(t, s.b3p, s.b3v, '#86d0a8', 'bid_3'); bubble(t, s.a3p, s.a3v, '#e0a0a0', 'ask_3'); }
    if (opts.showLvl2) { bubble(t, s.b2p, s.b2v, '#5cbf8a', 'bid_2'); bubble(t, s.a2p, s.a2v, '#d27e7e', 'ask_2'); }
    if (opts.showLvl1) { bubble(t, s.b1p, s.b1v, '#3aa66d', 'bid_1'); bubble(t, s.a1p, s.a1v, '#c75c5c', 'ask_1'); }
  }

  return traces;
}

function layoutFor(title, h, dayShapes) {
  return {
    title: { text: title, font: { size: 13, color: '#e6e6e6' } },
    paper_bgcolor: '#11151c', plot_bgcolor: '#11151c',
    font: { color: '#e6e6e6' },
    height: h, margin: { l: 60, r: 16, t: 30, b: 36 },
    xaxis: { title: 'timestamp (offset by day)', gridcolor: '#1f2430', zerolinecolor: '#1f2430' },
    yaxis: { title: 'price', gridcolor: '#1f2430', zerolinecolor: '#1f2430' },
    showlegend: false,
    hovermode: 'closest',
    shapes: dayShapes,
  };
}

// Multi-panel layout: main + 0..3 sub-panels. Returns a Plotly layout config.
function multiLayout(title, h, dayShapes, subPanels) {
  // subPanels = [{name, title, color, dataY, refLines}]
  const n = 1 + subPanels.length;
  // Vertical domain partitioning: main gets 50% if any subs, otherwise 100%
  let domains;
  if (n === 1) domains = [[0, 1]];
  else if (n === 2) domains = [[0.34, 1], [0, 0.28]];
  else if (n === 3) domains = [[0.50, 1], [0.28, 0.46], [0, 0.22]];
  else domains = [[0.58, 1], [0.40, 0.55], [0.22, 0.37], [0, 0.18]];

  const layout = {
    title: { text: title, font: { size: 13, color: '#e6e6e6' } },
    paper_bgcolor: '#11151c', plot_bgcolor: '#11151c', font: { color: '#e6e6e6' },
    height: h, margin: { l: 60, r: 16, t: 30, b: 36 },
    showlegend: false, hovermode: 'closest', shapes: [...(dayShapes || [])],
  };

  // Main panel: x/y, syncs to bottom-most x via matches:'x_last'
  const lastSuffix = (n === 1) ? '' : String(n);
  layout.xaxis = {
    domain: [0, 1], anchor: 'y',
    matches: (n === 1) ? undefined : ('x' + lastSuffix),
    gridcolor: '#1f2430', zerolinecolor: '#1f2430',
    showticklabels: (n === 1),
    title: (n === 1) ? 'timestamp (offset by day)' : undefined,
  };
  layout.yaxis = { domain: domains[0], title: 'price', gridcolor: '#1f2430', zerolinecolor: '#1f2430' };

  // Sub panels: x{i+1}/y{i+1}
  subPanels.forEach((p, idx) => {
    const i = idx + 1;
    const isLast = (i === n - 1);
    const sfx = String(i + 1);
    layout['xaxis' + sfx] = {
      domain: [0, 1], anchor: 'y' + sfx,
      matches: 'x' + lastSuffix,
      gridcolor: '#1f2430', zerolinecolor: '#1f2430',
      showticklabels: isLast,
      title: isLast ? 'timestamp (offset by day)' : undefined,
    };
    layout['yaxis' + sfx] = {
      domain: domains[i], title: p.title, gridcolor: '#1f2430', zerolinecolor: '#2e3340', zeroline: true,
    };
    // Reference horizontal lines (e.g. spread alert, OBI ±1, zero)
    (p.refLines || []).forEach(r => {
      layout.shapes.push({ type: 'line', xref: 'x' + sfx + ' domain', yref: 'y' + sfx, x0: 0, x1: 1, y0: r.y, y1: r.y, line: { color: r.color || '#666', width: 1, dash: r.dash || 'dash' } });
    });
  });
  return layout;
}

function dayBoundaryShapes(day) {
  const shapes = [];
  if (day !== 'all') return shapes;
  for (const b of D.boundaries) {
    if (b.day === 2) continue;
    shapes.push({ type: 'line', xref: 'x', yref: 'paper', x0: b.t0, x1: b.t0, y0: 0, y1: 1, line: { color: '#444', width: 1, dash: 'dot' } });
  }
  return shapes;
}

function midStats(s) {
  // Compute simple stats on the mid_price for the displayed series.
  let n = 0, sum = 0, sumsq = 0, mn = +Infinity, mx = -Infinity, first = null, last = null;
  for (const v of s.mid) {
    if (v == null) continue;
    if (first == null) first = v;
    last = v;
    n++; sum += v; sumsq += v * v;
    if (v < mn) mn = v; if (v > mx) mx = v;
  }
  if (!n) return '';
  const mean = sum / n;
  const sd = Math.sqrt(Math.max(sumsq / n - mean * mean, 0));
  return `n=${n}  mean=${mean.toFixed(2)}  std=${sd.toFixed(2)}  range=[${mn.toFixed(0)}, ${mx.toFixed(0)}]  start→end: ${first.toFixed(0)} → ${last.toFixed(0)}`;
}

function render() {
  const day = document.getElementById('day').value;
  const layout = document.getElementById('layout').value;
  const opts = {
    showMid:    document.getElementById('showMid').checked,
    showMicro:  document.getElementById('showMicro').checked,
    showLvl1:   document.getElementById('showLvl1').checked,
    showLvl2:   document.getElementById('showLvl2').checked,
    showLvl3:   document.getElementById('showLvl3').checked,
    fillSpread: document.getElementById('fillSpread').checked,
    showVol:    document.getElementById('showVol').checked,
  };
  const showSpread = document.getElementById('showSpread').checked;
  const alertSpread = parseFloat(document.getElementById('alertSpread').value);
  const showFlicker = document.getElementById('showFlicker').checked;
  const flickerWin = parseInt(document.getElementById('flickerWin').value, 10);
  const showOBI = document.getElementById('showOBI').checked;

  document.getElementById('prodWrap').style.display = (layout === 'single') ? '' : 'none';

  const container = document.getElementById('charts');
  container.innerHTML = '';
  const config = { displaylogo: false, responsive: true, scrollZoom: true };
  const shapes = dayBoundaryShapes(day);

  if (layout === 'single') {
    const prod = PROD_SEL.value;
    const s = getSeries(day, prod);
    const subPanels = [];
    if (showSpread) {
      const sp = spreadWidth(s);
      const refs = [{ y: 0, color: '#666', dash: 'solid' }];
      if (alertSpread > 0) refs.push({ y: alertSpread, color: '#ff6b6b', dash: 'dash' });
      subPanels.push({ name: 'spread', title: 'spread (ask−bid)', dataY: sp, refLines: refs });
    }
    if (showFlicker) {
      const fl = flicker(s, flickerWin);
      subPanels.push({ name: 'flicker', title: `flicker Σ|Δmid| (W=${flickerWin})`, dataY: fl, refLines: [{ y: 0, color: '#666', dash: 'solid' }] });
    }
    if (showOBI) {
      const ob = obi(s);
      subPanels.push({ name: 'obi', title: 'OBI level-1', dataY: ob, refLines: [
        { y:  0, color: '#666', dash: 'solid' },
        { y: +0.5, color: '#3aa66d', dash: 'dot' },
        { y: -0.5, color: '#c75c5c', dash: 'dot' },
      ]});
    }
    document.getElementById('stats').textContent = `mid (${prod.replace('GALAXY_SOUNDS_','')}, day=${day}): ${midStats(s)}`;
    const traces = buildTraces(s, opts);
    // Append sub-panel traces with their axis assignments
    subPanels.forEach((p, idx) => {
      const sfx = String(idx + 2);
      let color = '#bb9af7';
      if (p.name === 'spread') color = '#bb9af7';
      else if (p.name === 'flicker') color = '#7dcfff';
      else if (p.name === 'obi') color = '#9ece6a';
      // Spread panel: shade red when above alert threshold
      if (p.name === 'spread' && alertSpread > 0) {
        const above = p.dataY.map(v => (v != null && v > alertSpread) ? v : null);
        traces.push({
          x: s.t, y: above, mode: 'lines', name: 'spread > alert',
          xaxis: 'x' + sfx, yaxis: 'y' + sfx,
          line: { color: '#ff6b6b', width: 2 }, hovertemplate: 't=%{x}<br>spread=%{y:.2f} (ALERT)<extra></extra>'
        });
      }
      traces.push({
        x: s.t, y: p.dataY, mode: 'lines', name: p.title,
        xaxis: 'x' + sfx, yaxis: 'y' + sfx,
        line: { color, width: 1 },
        hovertemplate: 't=%{x}<br>' + p.name + '=%{y:.3f}<extra></extra>'
      });
    });
    const totalH = 640 + subPanels.length * 140;
    const div = document.createElement('div'); div.className = 'chart';
    container.appendChild(div);
    Plotly.newPlot(div, traces, multiLayout(prod.replace('GALAXY_SOUNDS_',''), totalH, shapes, subPanels), config);
  } else {
    const lines = [];
    PRODUCTS.forEach(prod => {
      const s = getSeries(day, prod);
      lines.push(`${prod.replace('GALAXY_SOUNDS_','')}: ${midStats(s)}`);
      const div = document.createElement('div'); div.className = 'chart';
      container.appendChild(div);
      Plotly.newPlot(div, buildTraces(s, opts), layoutFor(prod.replace('GALAXY_SOUNDS_',''), 280, shapes), config);
    });
    document.getElementById('stats').innerHTML = lines.map(l => `<div>${l}</div>`).join('');
  }
}

['day','layout','product','showMid','showMicro','showLvl1','showLvl2','showLvl3','fillSpread','showVol',
 'showSpread','alertSpread','showFlicker','flickerWin','showOBI']
  .forEach(id => document.getElementById(id).addEventListener('change', render));
render();
</script>
</body></html>
"""


if __name__ == "__main__":
    main()
