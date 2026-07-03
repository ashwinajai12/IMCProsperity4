"""Build a self-contained 50x50 Pearson-correlation HTML for R5 products.

Correlation is computed on 1-tick log returns of mid_price. Output lets you switch
between Day 2 / Day 3 / Day 4 / Pooled, with family-grouped product ordering and
dotted lines between families to make the structure readable.
"""
import csv
import json
from pathlib import Path
import numpy as np

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ROUND_5")
OUT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/r5_correlation_viz.html")
DAYS = [2, 3, 4]


def family_key(p: str) -> str:
    parts = p.split("_")
    # Two-word families
    if parts[0] in ("GALAXY", "OXYGEN", "SLEEP", "UV"):
        return f"{parts[0]}_{parts[1]}"
    return parts[0]


def load_mid_panel(day: int):
    """Returns (timestamps, products_sorted, mid_matrix). mid[t,p] = mid_price."""
    by_prod: dict[str, dict[int, float]] = {}
    path = ROOT / f"prices_round_5_day_{day}.csv"
    with path.open() as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            p = row["product"]
            ts = int(row["timestamp"])
            mid = float(row["mid_price"]) if row["mid_price"] else None
            if p not in by_prod:
                by_prod[p] = {}
            if mid is not None:
                by_prod[p][ts] = mid
    products = sorted(by_prod.keys())
    all_ts = sorted(set().union(*[set(by_prod[p].keys()) for p in products]))
    M = np.full((len(all_ts), len(products)), np.nan)
    for j, p in enumerate(products):
        for i, ts in enumerate(all_ts):
            v = by_prod[p].get(ts)
            if v is not None:
                M[i, j] = v
    return all_ts, products, M


def returns_panel(M: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        log_M = np.log(M)
    R = np.diff(log_M, axis=0)
    # Drop any row that has a NaN in any product (keeps the panel rectangular)
    mask = np.all(np.isfinite(R), axis=1)
    return R[mask]


def main():
    products_canon: list[str] | None = None
    panels = {}
    for d in DAYS:
        ts, prods, M = load_mid_panel(d)
        if products_canon is None:
            products_canon = prods
        else:
            assert prods == products_canon, f"Product list differs on day {d}"
        panels[d] = M

    R_per_day = {d: returns_panel(panels[d]) for d in DAYS}
    R_pool = np.vstack([R_per_day[d] for d in DAYS])

    cor_per_day = {d: np.corrcoef(R_per_day[d], rowvar=False) for d in DAYS}
    cor_pool = np.corrcoef(R_pool, rowvar=False)

    # Order products: family first, then alphabetical inside the family
    ordered_idx = sorted(
        range(len(products_canon)),
        key=lambda i: (family_key(products_canon[i]), products_canon[i]),
    )
    products_ordered = [products_canon[i] for i in ordered_idx]

    def reorder(C):
        return C[np.ix_(ordered_idx, ordered_idx)].round(4).tolist()

    matrices = {
        "day_2": reorder(cor_per_day[2]),
        "day_3": reorder(cor_per_day[3]),
        "day_4": reorder(cor_per_day[4]),
        "pooled": reorder(cor_pool),
    }
    n_obs = {
        "day_2": int(R_per_day[2].shape[0]),
        "day_3": int(R_per_day[3].shape[0]),
        "day_4": int(R_per_day[4].shape[0]),
        "pooled": int(R_pool.shape[0]),
    }

    # Family boundaries (cell indices where family changes)
    fams = [family_key(p) for p in products_ordered]
    boundaries = [i for i in range(1, len(fams)) if fams[i] != fams[i - 1]]

    payload = {
        "products": products_ordered,
        "families": fams,
        "matrices": matrices,
        "boundaries": boundaries,
        "n_obs": n_obs,
    }

    html = HTML_TEMPLATE.replace("__PAYLOAD__", json.dumps(payload, separators=(",", ":")))
    OUT.write_text(html)
    print(f"Wrote {OUT} ({OUT.stat().st_size/1024:.0f} KB)")
    print(f"products: {len(products_ordered)}, family boundaries at indices: {boundaries}")
    for k, n in n_obs.items():
        print(f"  {k}: {n} return-tick observations")


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>R5 Correlation Matrix (50x50)</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<style>
  html, body { margin: 0; background: #0e1117; color: #e6e6e6; font-family: -apple-system, BlinkMacSystemFont, sans-serif; }
  header { padding: 12px 16px; border-bottom: 1px solid #1f2430; display: flex; gap: 16px; align-items: center; flex-wrap: wrap; }
  header h1 { margin: 0; font-size: 16px; font-weight: 600; }
  header .meta { color: #8a8f99; font-size: 12px; }
  .controls { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  .controls label { font-size: 12px; color: #cfd2d8; }
  .seg { display: inline-flex; border: 1px solid #2a2f38; border-radius: 4px; overflow: hidden; }
  .seg button { background: #1c1f26; color: #e6e6e6; border: none; padding: 5px 10px; font-size: 12px; cursor: pointer; }
  .seg button.active { background: #3a4252; color: #ffffff; }
  .seg button:hover { background: #2a2f38; }
  .toggle { font-size: 12px; color: #cfd2d8; }
  #plot { width: 100vw; height: calc(100vh - 56px); }
</style>
</head>
<body>
<header>
  <h1>R5 Correlation Matrix &mdash; log returns of mid<sub>t</sub>/mid<sub>t-1</sub></h1>
  <div class="controls">
    <span class="meta">Period:</span>
    <span class="seg" id="period">
      <button data-k="day_2">Day 2</button>
      <button data-k="day_3">Day 3</button>
      <button data-k="day_4">Day 4</button>
      <button data-k="pooled" class="active">Pooled</button>
    </span>
    <label class="toggle"><input type="checkbox" id="show-text" checked/> show values</label>
    <label class="toggle"><input type="checkbox" id="hide-diag"/> blank diagonal</label>
    <label class="toggle"><input type="checkbox" id="show-bounds" checked/> family separators</label>
    <span class="meta" id="meta-info"></span>
  </div>
</header>
<div id="plot"></div>

<script>
const PAYLOAD = __PAYLOAD__;

let currentKey = 'pooled';

const COLORSCALE = [
  [0.00, '#c75c5c'],
  [0.20, '#6b3838'],
  [0.45, '#161a22'],
  [0.50, '#11151c'],
  [0.55, '#161a22'],
  [0.80, '#2d5a3e'],
  [1.00, '#3aa66d'],
];

function getMatrix() {
  const M = PAYLOAD.matrices[currentKey].map(row => row.slice());
  if (document.getElementById('hide-diag').checked) {
    for (let i = 0; i < M.length; i++) M[i][i] = null;
  }
  return M;
}

function buildText(M) {
  return M.map(row => row.map(v => v == null ? '' : (Math.abs(v) >= 0.005 ? v.toFixed(2) : '0.00')));
}

function buildShapes() {
  if (!document.getElementById('show-bounds').checked) return [];
  const n = PAYLOAD.products.length;
  const shapes = [];
  for (const b of PAYLOAD.boundaries) {
    // vertical
    shapes.push({
      type: 'line', xref: 'x', yref: 'y',
      x0: b - 0.5, x1: b - 0.5, y0: -0.5, y1: n - 0.5,
      line: { color: 'rgba(160,160,160,0.35)', width: 1, dash: 'dot' },
    });
    // horizontal
    shapes.push({
      type: 'line', xref: 'x', yref: 'y',
      x0: -0.5, x1: n - 0.5, y0: b - 0.5, y1: b - 0.5,
      line: { color: 'rgba(160,160,160,0.35)', width: 1, dash: 'dot' },
    });
  }
  return shapes;
}

function draw() {
  const products = PAYLOAD.products;
  const M = getMatrix();
  const showText = document.getElementById('show-text').checked;
  const text = showText ? buildText(M) : null;

  const trace = {
    type: 'heatmap',
    z: M,
    x: products,
    y: products,
    zmin: -1, zmax: 1, zmid: 0,
    colorscale: COLORSCALE,
    colorbar: {
      title: { text: 'ρ', font: { color: '#cfd2d8' } },
      tickfont: { color: '#cfd2d8' },
      thickness: 12,
      outlinewidth: 0,
    },
    xgap: 0.5, ygap: 0.5,
    hovertemplate: '<b>%{y}</b><br><b>%{x}</b><br>ρ = %{z:.4f}<extra></extra>',
  };
  if (showText) {
    trace.text = text;
    trace.texttemplate = '%{text}';
    trace.textfont = { size: 8, color: 'rgba(230,230,230,0.85)' };
  }

  const layout = {
    paper_bgcolor: '#0e1117',
    plot_bgcolor: '#0e1117',
    font: { color: '#cfd2d8', size: 11 },
    margin: { l: 200, r: 80, t: 8, b: 200 },
    xaxis: {
      tickfont: { size: 9 }, tickangle: -60, side: 'bottom',
      automargin: false, showgrid: false, zeroline: false,
      scaleanchor: 'y', constrain: 'domain',
    },
    yaxis: {
      tickfont: { size: 9 }, autorange: 'reversed',
      automargin: false, showgrid: false, zeroline: false,
      constrain: 'domain',
    },
    shapes: buildShapes(),
    annotations: [],
  };

  Plotly.react('plot', [trace], layout, { responsive: true, scrollZoom: false, displaylogo: false });

  const n = PAYLOAD.n_obs[currentKey];
  document.getElementById('meta-info').textContent =
    `n=${n.toLocaleString()} ticks · 50 products · sorted by family then name`;
}

document.querySelectorAll('#period button').forEach(b => {
  b.addEventListener('click', () => {
    document.querySelectorAll('#period button').forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    currentKey = b.dataset.k;
    draw();
  });
});
['show-text', 'hide-diag', 'show-bounds'].forEach(id => {
  document.getElementById(id).addEventListener('change', draw);
});

draw();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
