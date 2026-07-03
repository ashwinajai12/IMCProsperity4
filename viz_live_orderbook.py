"""
Live-submission orderbook visualizer.

Consumes the JSON log the IMC platform produces for a live submission
(fields: activitiesLog, logs, tradeHistory) plus the .py file that was
submitted, replays the algo across the full run to derive quotes, and
renders a dark-theme book-over-time plot for a chosen window.

usage:
    python3 viz_live_orderbook.py <submission_id> [t_start] [t_end]

expects <submission_id>.log and <submission_id>.py in LIVE_DIR.
"""

import importlib.util
import io
import json
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

ROOT     = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
LIVE_DIR = Path("/Users/ashwinajai/Downloads")

SUB_ID  = sys.argv[1] if len(sys.argv) > 1 else "268663"
T_START = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
T_END   = int(sys.argv[3]) if len(sys.argv) > 3 else 25000

LOG_PATH = LIVE_DIR / SUB_ID / f"{SUB_ID}.log"
ALGO_PATH = LIVE_DIR / SUB_ID / f"{SUB_ID}.py"
OUT = ROOT / f"orderbook_live_{SUB_ID}_{T_START}_{T_END}.html"

PRODUCT = "ASH_COATED_OSMIUM"


def load_algo(path: Path):
    """Import the submitted algorithm module by file path."""
    spec = importlib.util.spec_from_file_location(f"live_{SUB_ID}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Trader, mod.Order, mod.OrderDepth, mod.TradingState


def load_live(path: Path):
    """Return (activities_df, trade_history) from the live JSON log."""
    with open(path) as f:
        data = json.load(f)
    # activitiesLog is a ;-separated CSV with header on line 0
    df = pd.read_csv(io.StringIO(data["activitiesLog"]), sep=";")
    return df, data["tradeHistory"], data.get("logs", [])


def replay_quotes(df_all, Trader, Order, OrderDepth, TradingState, t0, t1):
    """Walk the whole run so state evolves; keep quotes in window."""
    df = df_all[df_all["product"] == PRODUCT].sort_values("timestamp").reset_index(drop=True)
    # we also need INTA ticks to keep inta_mids up to date
    inta = df_all[df_all["product"] == "INTARIAN_PEPPER_ROOT"].sort_values("timestamp").reset_index(drop=True)
    by_ts = {}
    for _, r in df.iterrows():
        by_ts.setdefault(int(r["timestamp"]), {})[PRODUCT] = r
    for _, r in inta.iterrows():
        by_ts.setdefault(int(r["timestamp"]), {})["INTARIAN_PEPPER_ROOT"] = r

    trader = Trader()
    td_str = ""
    pos = {PRODUCT: 0, "INTARIAN_PEPPER_ROOT": 0}
    quotes = []

    for ts in sorted(by_ts.keys()):
        depths = {}
        for prod, row in by_ts[ts].items():
            od = OrderDepth()
            for i in (1, 2, 3):
                bp, bv = row.get(f"bid_price_{i}"), row.get(f"bid_volume_{i}")
                ap, av = row.get(f"ask_price_{i}"), row.get(f"ask_volume_{i}")
                if pd.notna(bp):
                    od.buy_orders[int(bp)] = int(bv)
                if pd.notna(ap):
                    od.sell_orders[int(ap)] = -int(av)
            depths[prod] = od

        state = TradingState()
        state.order_depths = depths
        state.position = dict(pos)
        state.traderData = td_str
        state.timestamp = ts

        try:
            result, _, td_str = trader.run(state)
        except Exception as e:
            print(f"trader crash at t={ts}: {e}")
            continue

        if t0 <= ts <= t1:
            for o in result.get(PRODUCT, []):
                side = "buy" if o.quantity > 0 else "sell"
                quotes.append((ts, o.price, side, abs(o.quantity)))

        # approximate fills so position tracks reality for later ticks
        for prod, orders in result.items():
            od = depths.get(prod)
            if od is None:
                continue
            for o in orders:
                if o.quantity > 0:
                    remaining = o.quantity
                    for ap in sorted(od.sell_orders):
                        if ap <= o.price and remaining > 0:
                            take = min(remaining, -od.sell_orders[ap])
                            pos[prod] += take
                            remaining -= take
                else:
                    remaining = -o.quantity
                    for bp in sorted(od.buy_orders, reverse=True):
                        if bp >= o.price and remaining > 0:
                            take = min(remaining, od.buy_orders[bp])
                            pos[prod] -= take
                            remaining -= take

    return quotes


def extract_fills(trade_history, t0, t1):
    out = []
    for t in trade_history:
        if t.get("symbol") != PRODUCT:
            continue
        ts = int(t["timestamp"])
        if not (t0 <= ts <= t1):
            continue
        if t.get("buyer") == "SUBMISSION":
            out.append((ts, int(t["price"]), "buy", int(t["quantity"])))
        elif t.get("seller") == "SUBMISSION":
            out.append((ts, int(t["price"]), "sell", int(t["quantity"])))
    return out


def find_limit_violations(logs_field):
    """Return list of timestamps where the platform flagged a position-limit breach."""
    if not logs_field:
        return []
    hits = []
    for entry in logs_field:
        blob = (entry.get("sandboxLog") or "") + (entry.get("lambdaLog") or "")
        if "exceeded limit" in blob and PRODUCT in blob:
            hits.append(int(entry["timestamp"]))
    return hits


def main():
    print(f"loading {LOG_PATH}")
    df_all, trade_history, logs_field = load_live(LOG_PATH)

    violations = find_limit_violations(logs_field)
    if violations:
        in_win = [t for t in violations if T_START <= t <= T_END]
        print(f"position-limit breaches: {len(violations)} total, {len(in_win)} in window")

    df = df_all[(df_all["product"] == PRODUCT)
                & (df_all["timestamp"] >= T_START)
                & (df_all["timestamp"] <= T_END)].sort_values("timestamp").reset_index(drop=True)

    Trader, Order, OrderDepth, TradingState = load_algo(ALGO_PATH)
    print(f"replaying {ALGO_PATH.name}…")
    quotes = replay_quotes(df_all, Trader, Order, OrderDepth, TradingState, T_START, T_END)
    fills = extract_fills(trade_history, T_START, T_END)
    print(f"snapshots={len(df)}  quotes={len(quotes)}  fills={len(fills)}")

    rows = []
    for _, r in df.iterrows():
        ts = int(r["timestamp"])
        for lvl in (1, 2, 3):
            bp, bv = r[f"bid_price_{lvl}"], r[f"bid_volume_{lvl}"]
            if pd.notna(bp): rows.append((ts, int(bp), int(bv), "bid", lvl))
            ap, av = r[f"ask_price_{lvl}"], r[f"ask_volume_{lvl}"]
            if pd.notna(ap): rows.append((ts, int(ap), int(av), "ask", lvl))
    book = pd.DataFrame(rows, columns=["ts", "price", "vol", "side", "level"])

    ASK  = "#ef4444"
    BID  = "#3b82f6"
    FILL = "#fb923c"
    STAR = "#f8fafc"
    VIOL = "#facc15"

    fig = go.Figure()

    fig.add_hline(y=10000, line=dict(color="#64748b", width=1, dash="dot"))

    # shade position-limit violation ticks (in-window only)
    for ts in violations:
        if T_START <= ts <= T_END:
            fig.add_vrect(
                x0=ts - 50, x1=ts + 50,
                fillcolor=VIOL, opacity=0.10,
                line_width=0, layer="below",
            )

    for lvl in (2, 3):
        a = book[(book.side == "ask") & (book.level == lvl)].sort_values("ts")
        b = book[(book.side == "bid") & (book.level == lvl)].sort_values("ts")
        fig.add_trace(go.Scatter(
            x=a.ts, y=a.price, mode="lines",
            line=dict(color=ASK, width=1), opacity=0.35 if lvl == 2 else 0.2,
            hoverinfo="skip", showlegend=False,
        ))
        fig.add_trace(go.Scatter(
            x=b.ts, y=b.price, mode="lines",
            line=dict(color=BID, width=1), opacity=0.35 if lvl == 2 else 0.2,
            hoverinfo="skip", showlegend=False,
        ))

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

    l1_ask = book[(book.side == "ask") & (book.level == 1)]
    l1_bid = book[(book.side == "bid") & (book.level == 1)]

    def scale(v, vmax):
        return (9 + 17 * (v.clip(upper=vmax) / vmax) ** 0.5)

    vmax = max(l1_ask.vol.max() if len(l1_ask) else 1,
               l1_bid.vol.max() if len(l1_bid) else 1, 1)

    fig.add_trace(go.Scatter(
        x=l1_ask.ts, y=l1_ask.price, mode="markers",
        marker=dict(size=scale(l1_ask.vol, vmax), color=ASK, opacity=0.9,
                    line=dict(width=0.6, color="#7f1d1d")),
        name="best ask",
        customdata=l1_ask.vol,
        hovertemplate="t=%{x}<br>ask %{y} × %{customdata}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=l1_bid.ts, y=l1_bid.price, mode="markers",
        marker=dict(size=scale(l1_bid.vol, vmax), color=BID, opacity=0.9,
                    line=dict(width=0.6, color="#1e3a8a")),
        name="best bid",
        customdata=l1_bid.vol,
        hovertemplate="t=%{x}<br>bid %{y} × %{customdata}<extra></extra>",
    ))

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

    subtitle = f"live submission {SUB_ID}"
    if violations:
        subtitle += f" · {len(violations)} pos-limit breaches (yellow bands)"

    fig.update_layout(
        title=dict(
            text=f"<b>{PRODUCT}</b>  ·  {subtitle}  ·  t={T_START}–{T_END}",
            x=0.02, xanchor="left",
            font=dict(size=17, color="#e2e8f0",
                      family="Inter, ui-sans-serif, system-ui, sans-serif"),
        ),
        annotations=[dict(
            xref="paper", yref="paper", x=0.02, y=-0.14, xanchor="left",
            text=("<i>black stars are our quotes · orange crosses are live fills "
                  "· yellow bands mark ticks where the platform rejected an "
                  "order-set for exceeding the position limit</i>"),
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
