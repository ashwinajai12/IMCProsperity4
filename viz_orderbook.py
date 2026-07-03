"""
Orderbook-over-time snippet for ASH_COATED_OSMIUM.

Styled after the Prosperity Rainforest-Resin reference plot:
  - Large red circles    : best ask volume (L1)
  - Large blue circles   : best bid volume (L1)
  - Thin red/blue lines  : outer book edges (L2, L3)
  - Small red/blue dots  : resting L2 / L3 prints
  - Black stars          : our quotes (orders submitted)
  - Orange crosses       : our fills (SUBMISSION trades)
  - Dotted line at 10000 : fair
"""

import json
import re
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")

# usage: python3 viz_orderbook.py [day] [t_start] [t_end]
#   day in {-2, -1, 0}, defaults to 0
DAY     = int(sys.argv[1]) if len(sys.argv) > 1 else 0
T_START = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
T_END   = int(sys.argv[3]) if len(sys.argv) > 3 else 25000

PRICES = ROOT / "ROUND1" / f"prices_round_1_day_{DAY}.csv"
LOG    = Path(f"/private/tmp/trader3_r1d{DAY}.log")
OUT    = ROOT / f"orderbook_ash_day{DAY}.html"

PRODUCT = "ASH_COATED_OSMIUM"

sys.path.insert(0, str(ROOT))
from ashwin_trader3 import Trader, Order, OrderDepth, TradingState


def load_prices(t0, t1):
    df = pd.read_csv(PRICES, sep=";")
    df = df[df["product"] == PRODUCT].copy()
    df = df[(df["timestamp"] >= t0) & (df["timestamp"] <= t1)]
    return df.sort_values("timestamp").reset_index(drop=True)


def replay_quotes(t0, t1):
    """Walk the whole day so state evolves correctly, keep quotes in window."""
    trader = Trader()
    td_str = ""
    all_df = pd.read_csv(PRICES, sep=";")
    all_df = all_df[all_df["product"] == PRODUCT].sort_values("timestamp").reset_index(drop=True)

    pos = 0
    quotes = []

    for _, row in all_df.iterrows():
        ts = int(row["timestamp"])
        od = OrderDepth()
        for i in (1, 2, 3):
            bp, bv = row[f"bid_price_{i}"], row[f"bid_volume_{i}"]
            ap, av = row[f"ask_price_{i}"], row[f"ask_volume_{i}"]
            if pd.notna(bp):
                od.buy_orders[int(bp)] = int(bv)
            if pd.notna(ap):
                od.sell_orders[int(ap)] = -int(av)

        state = TradingState()
        state.order_depths = {PRODUCT: od}
        state.position = {PRODUCT: pos}
        state.traderData = td_str
        state.timestamp = ts

        result, _, td_str = trader.run(state)
        submitted = result.get(PRODUCT, [])

        if t0 <= ts <= t1:
            for o in submitted:
                side = "buy" if o.quantity > 0 else "sell"
                quotes.append((ts, o.price, side, abs(o.quantity)))

        # approximate fills against the resting book so pos tracks reality
        for o in submitted:
            if o.quantity > 0:
                remaining = o.quantity
                for ap in sorted(od.sell_orders):
                    if ap <= o.price and remaining > 0:
                        take = min(remaining, -od.sell_orders[ap])
                        pos += take
                        remaining -= take
            else:
                remaining = -o.quantity
                for bp in sorted(od.buy_orders, reverse=True):
                    if bp >= o.price and remaining > 0:
                        take = min(remaining, od.buy_orders[bp])
                        pos -= take
                        remaining -= take

    return quotes


def parse_fills(t0, t1):
    text = LOG.read_text()
    i = text.find("Trade History:")
    if i < 0:
        return []
    blob = text[i + len("Trade History:"):].strip()
    blob = re.sub(r",(\s*[}\]])", r"\1", blob)
    trades = json.loads(blob)
    out = []
    for t in trades:
        if t["symbol"] != PRODUCT: continue
        ts = t["timestamp"]
        if not (t0 <= ts <= t1): continue
        if t["buyer"] == "SUBMISSION":
            out.append((ts, t["price"], "buy", t["quantity"]))
        elif t["seller"] == "SUBMISSION":
            out.append((ts, t["price"], "sell", t["quantity"]))
    return out


def main():
    df = load_prices(T_START, T_END)
    quotes = replay_quotes(T_START, T_END)
    fills = parse_fills(T_START, T_END)
    print(f"snapshots={len(df)}  quotes={len(quotes)}  fills={len(fills)}")

    # long-form book, preserving L1 separately so we can size it big
    rows = []
    for _, r in df.iterrows():
        ts = int(r["timestamp"])
        for lvl in (1, 2, 3):
            bp, bv = r[f"bid_price_{lvl}"], r[f"bid_volume_{lvl}"]
            if pd.notna(bp): rows.append((ts, int(bp), int(bv), "bid", lvl))
            ap, av = r[f"ask_price_{lvl}"], r[f"ask_volume_{lvl}"]
            if pd.notna(ap): rows.append((ts, int(ap), int(av), "ask", lvl))
    book = pd.DataFrame(rows, columns=["ts", "price", "vol", "side", "level"])

    ASK = "#ef4444"   # red-500
    BID = "#3b82f6"   # blue-500
    FILL = "#fb923c"  # orange-400
    STAR = "#f8fafc"  # slate-50 (near-white so it pops on dark bg)

    fig = go.Figure()

    # fair line
    fig.add_hline(
        y=10000, line=dict(color="#64748b", width=1, dash="dot"),
    )

    # L2 / L3 edge lines (thin, partly transparent) — draw before scatter
    for lvl in (2, 3):
        a = book[(book.side == "ask") & (book.level == lvl)].sort_values("ts")
        b = book[(book.side == "bid") & (book.level == lvl)].sort_values("ts")
        fig.add_trace(go.Scatter(
            x=a.ts, y=a.price, mode="lines",
            line=dict(color=ASK, width=1), opacity=0.35 if lvl == 2 else 0.2,
            name=f"ask L{lvl}", hoverinfo="skip", showlegend=False,
        ))
        fig.add_trace(go.Scatter(
            x=b.ts, y=b.price, mode="lines",
            line=dict(color=BID, width=1), opacity=0.35 if lvl == 2 else 0.2,
            name=f"bid L{lvl}", hoverinfo="skip", showlegend=False,
        ))

    # L2 / L3 dots (small)
    outer = book[book.level > 1]
    fig.add_trace(go.Scatter(
        x=outer[outer.side == "ask"].ts, y=outer[outer.side == "ask"].price,
        mode="markers",
        marker=dict(size=4, color=ASK, opacity=0.55, line=dict(width=0)),
        name="ask L2/L3", hovertemplate="t=%{x}<br>ask %{y}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=outer[outer.side == "bid"].ts, y=outer[outer.side == "bid"].price,
        mode="markers",
        marker=dict(size=4, color=BID, opacity=0.55, line=dict(width=0)),
        name="bid L2/L3", hovertemplate="t=%{x}<br>bid %{y}<extra></extra>",
    ))

    # L1 volume-scaled circles — the visual anchor
    l1_ask = book[(book.side == "ask") & (book.level == 1)]
    l1_bid = book[(book.side == "bid") & (book.level == 1)]

    def scale(v, vmax):
        # smooth sqrt scaling; clamp to [9, 26]
        return (9 + 17 * (v.clip(upper=vmax) / vmax) ** 0.5)

    vmax = max(l1_ask.vol.max() if len(l1_ask) else 1,
               l1_bid.vol.max() if len(l1_bid) else 1, 1)

    fig.add_trace(go.Scatter(
        x=l1_ask.ts, y=l1_ask.price, mode="markers",
        marker=dict(
            size=scale(l1_ask.vol, vmax),
            color=ASK, opacity=0.9,
            line=dict(width=0.6, color="#7f1d1d"),
        ),
        name="best ask",
        customdata=l1_ask.vol,
        hovertemplate="t=%{x}<br>ask %{y} × %{customdata}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=l1_bid.ts, y=l1_bid.price, mode="markers",
        marker=dict(
            size=scale(l1_bid.vol, vmax),
            color=BID, opacity=0.9,
            line=dict(width=0.6, color="#1e3a8a"),
        ),
        name="best bid",
        customdata=l1_bid.vol,
        hovertemplate="t=%{x}<br>bid %{y} × %{customdata}<extra></extra>",
    ))

    # Our quotes — black (actually near-white on dark bg) stars
    if quotes:
        q = pd.DataFrame(quotes, columns=["ts", "price", "side", "qty"])
        fig.add_trace(go.Scatter(
            x=q.ts, y=q.price, mode="markers",
            marker=dict(symbol="star", size=11, color=STAR,
                        line=dict(width=0.4, color="#0f172a")),
            name="our quote",
            customdata=list(zip(q.side, q.qty)),
            hovertemplate="t=%{x}<br>%{customdata[0]} %{y} × %{customdata[1]}<extra>quote</extra>",
        ))

    # Our fills — orange crosses
    if fills:
        f = pd.DataFrame(fills, columns=["ts", "price", "side", "qty"])
        fig.add_trace(go.Scatter(
            x=f.ts, y=f.price, mode="markers",
            marker=dict(symbol="cross", size=13, color=FILL,
                        line=dict(width=1.2, color="#7c2d12")),
            name="our fill",
            customdata=list(zip(f.side, f.qty)),
            hovertemplate="t=%{x}<br>%{customdata[0]} %{y} × %{customdata[1]}<extra>fill</extra>",
        ))

    ymin = min(book.price.min(), 9992) - 1
    ymax = max(book.price.max(), 10008) + 1

    fig.update_layout(
        title=dict(
            text=f"<b>{PRODUCT}</b>  ·  orderbook snippet  ·  t={T_START}–{T_END}",
            x=0.02, xanchor="left",
            font=dict(size=17, color="#e2e8f0",
                      family="Inter, ui-sans-serif, system-ui, sans-serif"),
        ),
        annotations=[dict(
            xref="paper", yref="paper", x=0.02, y=-0.14, xanchor="left",
            text=("<i>black stars are our quotes · orange crosses are fills "
                  "we got, profitable opportunities we took, or trades at 10,000 "
                  "used to unwind inventory</i>"),
            font=dict(size=11, color="#94a3b8",
                      family="Inter, ui-sans-serif, system-ui, sans-serif"),
            showarrow=False,
        )],
        xaxis=dict(
            title=dict(text="timestamp", font=dict(color="#94a3b8", size=11)),
            showgrid=True, gridcolor="#1e293b", gridwidth=1,
            zeroline=False, showline=False,
            tickfont=dict(size=10, color="#94a3b8"),
        ),
        yaxis=dict(
            title=dict(text="price", font=dict(color="#94a3b8", size=11)),
            range=[ymin, ymax],
            showgrid=True, gridcolor="#1e293b", gridwidth=1,
            zeroline=False, showline=False,
            tickfont=dict(size=10, color="#94a3b8"),
            dtick=2,
        ),
        plot_bgcolor="#0b1220",
        paper_bgcolor="#0b1220",
        font=dict(family="Inter, ui-sans-serif, system-ui, sans-serif",
                  color="#cbd5e1"),
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
            bgcolor="rgba(15,23,42,0.6)", borderwidth=0,
            font=dict(size=10, color="#cbd5e1"),
        ),
        margin=dict(l=60, r=30, t=70, b=70),
        height=620,
        hovermode="closest",
    )

    fig.write_html(str(OUT), include_plotlyjs=True)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
