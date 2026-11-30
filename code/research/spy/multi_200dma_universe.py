#!/usr/bin/env python3
"""Same frozen 200-day timing rule across a diverse US ETF + large-cap universe.

Frozen rule (unchanged from the SPY test):
  - Signal at month-end close vs the ticker's 200-day SMA
  - Fill at the next session open
  - 100% the ticker if close > 200d SMA, else 100% bonds
  - Primary bond sleeve: IEF; variant: BIL (cash-like; SGOV history is too short)
  - 0.14% per side, charged on both legs of a switch
  - SMA computed on the ticker's full history (warmup before IEF/BIL listing)

Each ticker is tested on its longest overlap with IEF (from ~2002-08).
BIL-sleeve uses each ticker's overlap with BIL (from ~2007-06).

Stocks are current large-cap survivors — survivorship bias applies.
Research / education only. Not investment advice.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

# Reuse the frozen simulator
sys.path.insert(0, str(Path(__file__).resolve().parent))
from spy_200dma_bond_timing import (  # noqa: E402
    BASE_BAND,
    BASE_SMA,
    CASH0,
    FEE_REALISTIC,
    buy_and_hold_asset,
    calendar_cagr,
    first_tradeable_start,
    max_drawdown,
    metrics,
    sharpe_252,
    simulate_timing,
)

SEOUL = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
END_DATE = "2026-11-27"
DOWNLOAD_START = "1998-01-01"

BROAD = ["SPY", "QQQ", "IWM", "DIA", "MDY", "EFA", "EEM", "VNQ"]
# SPY is the reference from the prior test; included so the universe results
# sit on the same rule and costs.
SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLU", "XLB"]
STOCKS = ["AAPL", "MSFT", "JPM", "XOM", "JNJ", "KO", "WMT", "CAT"]
BONDS = ["IEF", "BIL"]

GROUP = {}
for t in BROAD:
    GROUP[t] = "broad"
for t in SECTORS:
    GROUP[t] = "sector"
for t in STOCKS:
    GROUP[t] = "stock"

UNIVERSE = BROAD + SECTORS + STOCKS  # SPY first among broad, as reference


def now_kst() -> str:
    return datetime.now(SEOUL).strftime("%Y-%m-%d %H:%M KST (Asia/Seoul)")


def download_all() -> dict[str, pd.DataFrame]:
    tickers = list(dict.fromkeys(UNIVERSE + BONDS))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    raw = yf.download(
        tickers,
        start=DOWNLOAD_START,
        end="2026-11-28",
        auto_adjust=True,
        progress=False,
        threads=False,
        group_by="ticker",
    )
    out: dict[str, pd.DataFrame] = {}
    for t in tickers:
        if isinstance(raw.columns, pd.MultiIndex):
            if t not in raw.columns.get_level_values(0):
                raise RuntimeError(f"missing ticker {t}")
            df = raw[t].copy()
        else:
            df = raw.copy()
        df.columns = [str(c).title() for c in df.columns]
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "Close"])
        df.index = pd.to_datetime(df.index)
        if df.index.tz is not None:
            df.index = df.index.tz_convert("America/New_York").tz_localize(None)
        out[t] = df.sort_index().loc[:END_DATE]
    packed = []
    for t, df in out.items():
        tmp = df.copy()
        tmp["Ticker"] = t
        packed.append(tmp)
    pd.concat(packed).to_pickle(DATA_DIR / "multi_200dma_ohlc.pkl")
    return out


def calendar_year_return(equity: pd.Series, year: int) -> float | None:
    part = equity.loc[equity.index.year == year]
    if len(part) < 3:
        return None
    prev = equity.loc[equity.index < part.index[0]]
    base = float(prev.iloc[-1]) if len(prev) else float(part.iloc[0])
    if base <= 0:
        return None
    return (float(part.iloc[-1]) / base - 1) * 100


def flags(strat, bh) -> dict:
    # MDD is negative; higher (closer to 0) is better
    cagr_win = strat["cagr_pct"] is not None and bh["cagr_pct"] is not None and strat["cagr_pct"] > bh["cagr_pct"]
    mdd_win = strat["max_drawdown_pct"] > bh["max_drawdown_pct"]
    sharpe_win = (
        strat["sharpe"] is not None
        and bh["sharpe"] is not None
        and strat["sharpe"] > bh["sharpe"]
    )
    return {
        "cagr_win": bool(cagr_win),
        "mdd_win": bool(mdd_win),
        "sharpe_win": bool(sharpe_win),
        "cagr_delta_pp": None if strat["cagr_pct"] is None or bh["cagr_pct"] is None else round(strat["cagr_pct"] - bh["cagr_pct"], 2),
        "mdd_delta_pp": round(strat["max_drawdown_pct"] - bh["max_drawdown_pct"], 2),  # positive = shallower DD
        "sharpe_delta": None if strat["sharpe"] is None or bh["sharpe"] is None else round(strat["sharpe"] - bh["sharpe"], 2),
    }


def row_from(ticker, group, sleeve, strat, bh, y2022_s, y2022_b) -> dict:
    m = {
        "ticker": ticker,
        "group": group,
        "sleeve": sleeve,
        "start": strat.start,
        "end": strat.end,
        "strat_cagr_pct": round(strat.cagr_pct, 2),
        "strat_mdd_pct": round(strat.max_drawdown_pct, 2),
        "strat_sharpe": None if strat.sharpe != strat.sharpe else round(strat.sharpe, 2),
        "strat_total_return_pct": round(strat.total_return_pct, 2),
        "strat_trades": strat.num_trades,
        "strat_switches": strat.num_switches,
        "time_in_bonds_pct": round(strat.time_in_bonds_pct, 1),
        "bh_cagr_pct": round(bh.cagr_pct, 2),
        "bh_mdd_pct": round(bh.max_drawdown_pct, 2),
        "bh_sharpe": None if bh.sharpe != bh.sharpe else round(bh.sharpe, 2),
        "bh_total_return_pct": round(bh.total_return_pct, 2),
        "y2022_strat_pct": None if y2022_s is None else round(y2022_s, 2),
        "y2022_bh_pct": None if y2022_b is None else round(y2022_b, 2),
    }
    sm = {
        "cagr_pct": m["strat_cagr_pct"],
        "max_drawdown_pct": m["strat_mdd_pct"],
        "sharpe": m["strat_sharpe"],
    }
    bm = {
        "cagr_pct": m["bh_cagr_pct"],
        "max_drawdown_pct": m["bh_mdd_pct"],
        "sharpe": m["bh_sharpe"],
    }
    m.update(flags(sm, bm))
    if y2022_s is not None and y2022_b is not None:
        m["y2022_win"] = bool(y2022_s > y2022_b)
        m["y2022_delta_pp"] = round(y2022_s - y2022_b, 2)
    else:
        m["y2022_win"] = None
        m["y2022_delta_pp"] = None
    return m


def combine_equal_weight(equities: dict[str, pd.Series], start, end, init_each: float = CASH0) -> pd.Series:
    """Equal cash in each sleeve at the common start; no cross-rebalancing."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    aligned = []
    for name, eq in equities.items():
        part = eq.loc[(eq.index >= start) & (eq.index <= end)]
        if part.empty:
            raise RuntimeError(f"{name} has no equity in {start.date()}..{end.date()}")
        # rescale so first bar = init_each (already should be, but WF/windows may differ)
        aligned.append(part / float(part.iloc[0]) * init_each)
    tot = aligned[0].copy()
    for s in aligned[1:]:
        tot = tot.add(s, fill_value=np.nan)
    # if a name misses a day, don't silently drop capital; require intersection
    idx = aligned[0].index
    for s in aligned[1:]:
        idx = idx.intersection(s.index)
    tot = sum(s.reindex(idx) for s in aligned)
    tot.name = "ew"
    return tot


def portfolio_stats(equity: pd.Series, init_cash: float, label: str) -> dict:
    final = float(equity.iloc[-1])
    return {
        "label": label,
        "start": str(equity.index[0].date()),
        "end": str(equity.index[-1].date()),
        "cagr_pct": round(calendar_cagr(final, init_cash, equity.index[0], equity.index[-1]) * 100, 2),
        "max_drawdown_pct": round(max_drawdown(equity) * 100, 2),
        "sharpe": round(sharpe_252(equity), 2),
        "total_return_pct": round((final / init_cash - 1) * 100, 2),
        "y2022_pct": (lambda v: None if v is None else round(v, 2))(calendar_year_return(equity, 2022)),
    }


def summarize(rows: list[dict], label: str) -> dict:
    n = len(rows)
    def med(key):
        vals = [r[key] for r in rows if r.get(key) is not None]
        return None if not vals else round(float(np.median(vals)), 2)

    return {
        "label": label,
        "n": n,
        "cagr_wins": sum(1 for r in rows if r["cagr_win"]),
        "mdd_wins": sum(1 for r in rows if r["mdd_win"]),
        "sharpe_wins": sum(1 for r in rows if r["sharpe_win"]),
        "y2022_wins": sum(1 for r in rows if r.get("y2022_win") is True),
        "y2022_n": sum(1 for r in rows if r.get("y2022_win") is not None),
        "median_cagr_delta_pp": med("cagr_delta_pp"),
        "median_mdd_delta_pp": med("mdd_delta_pp"),
        "median_sharpe_delta": med("sharpe_delta"),
        "median_y2022_delta_pp": med("y2022_delta_pp"),
        "median_strat_trades": med("strat_trades"),
        "median_time_in_bonds_pct": med("time_in_bonds_pct"),
    }


def plot_deltas(ief_rows: list[dict], path: Path, title: str, footnote: str):
    # Keep requested order, SPY first
    rows = list(ief_rows)
    names = [r["ticker"] for r in rows]
    sharpe_d = [r["sharpe_delta"] if r["sharpe_delta"] is not None else 0 for r in rows]
    mdd_imp = [r["mdd_delta_pp"] if r["mdd_delta_pp"] is not None else 0 for r in rows]
    group_color = {"broad": "#1f6feb", "sector": "#2a9d8f", "stock": "#d9480f"}
    colors = [group_color[r["group"]] for r in rows]

    fig, axes = plt.subplots(1, 2, figsize=(12.4, 9.2), sharey=True)
    y = np.arange(len(names))

    ax = axes[0]
    ax.barh(y, sharpe_d, color=colors, height=0.7)
    ax.axvline(0, color="#444", linewidth=0.8)
    ax.set_xlabel("Sharpe delta (strategy − buy-and-hold)")
    ax.set_title("Sharpe")
    ax.grid(True, axis="x", alpha=0.3)
    ax.set_yticks(y)
    ax.set_yticklabels(names)
    ax.invert_yaxis()

    ax = axes[1]
    ax.barh(y, mdd_imp, color=colors, height=0.7)
    ax.axvline(0, color="#444", linewidth=0.8)
    ax.set_xlabel("Max-drawdown delta, pp (positive = shallower)")
    ax.set_title("Max drawdown")
    ax.grid(True, axis="x", alpha=0.3)

    handles = [
        plt.Line2D([0], [0], color=group_color[g], lw=8, label=lab)
        for g, lab in (("broad", "Broad ETFs"), ("sector", "Sector SPDRs"), ("stock", "Large-cap stocks"))
    ]
    axes[0].legend(handles=handles, loc="lower right", frameon=False, fontsize=8)
    fig.suptitle(title, y=0.995, fontsize=13)
    fig.tight_layout(rect=[0, 0.03, 1, 0.98])
    fig.text(0.99, 0.01, footnote, ha="right", va="bottom", fontsize=8, color="#555")
    fig.savefig(path, dpi=140)
    plt.close(fig)


def main() -> None:
    ran_at = now_kst()
    prices = download_all()
    for t, df in prices.items():
        print(f"{t}: {df.index[0].date()} → {df.index[-1].date()}  n={len(df)}")

    ief, bil = prices["IEF"], prices["BIL"]
    ief_rows = []
    bil_rows = []
    ief_equities = {}
    bh_equities = {}
    starts = {}

    for ticker in UNIVERSE:
        asset = prices[ticker]
        group = GROUP[ticker]
        try:
            start_ief = first_tradeable_start(asset, ief, max_sma=BASE_SMA)
        except Exception as exc:
            print(f"SKIP {ticker} IEF: {exc}")
            continue
        end = asset.index.intersection(ief.index).max()
        if pd.Timestamp(end) > pd.Timestamp(END_DATE):
            end = pd.Timestamp(END_DATE)
        print(f"{ticker} IEF-sleeve {start_ief.date()} → {pd.Timestamp(end).date()}")
        strat = simulate_timing(
            asset, ief, BASE_SMA, BASE_BAND, FEE_REALISTIC, start_ief, end,
            signal="month", label=f"{ticker}/IEF",
        )
        bh = buy_and_hold_asset(asset, FEE_REALISTIC, start_ief, end, label=ticker)
        ief_rows.append(
            row_from(
                ticker, group, "IEF", strat, bh,
                calendar_year_return(strat.equity, 2022),
                calendar_year_return(bh.equity, 2022),
            )
        )
        ief_equities[ticker] = strat.equity
        bh_equities[ticker] = bh.equity
        starts[ticker] = start_ief

        try:
            start_bil = first_tradeable_start(asset, bil, max_sma=BASE_SMA)
        except Exception as exc:
            print(f"SKIP {ticker} BIL: {exc}")
            continue
        end_b = asset.index.intersection(bil.index).max()
        if pd.Timestamp(end_b) > pd.Timestamp(END_DATE):
            end_b = pd.Timestamp(END_DATE)
        strat_b = simulate_timing(
            asset, bil, BASE_SMA, BASE_BAND, FEE_REALISTIC, start_bil, end_b,
            signal="month", label=f"{ticker}/BIL",
        )
        bh_b = buy_and_hold_asset(asset, FEE_REALISTIC, start_bil, end_b, label=ticker)
        bil_rows.append(
            row_from(
                ticker, group, "BIL", strat_b, bh_b,
                calendar_year_return(strat_b.equity, 2022),
                calendar_year_return(bh_b.equity, 2022),
            )
        )

    # Common windows for equal-weight portfolios
    # All requested names (VNQ is typically the last to have a 200d SMA)
    common_start_all = max(starts[t] for t in starts)
    # Names already tradeable at IEF inception window (2002-08)
    early_cut = pd.Timestamp("2003-01-01")
    early_names = [t for t, s in starts.items() if s <= early_cut]
    common_start_early = max(starts[t] for t in early_names) if early_names else common_start_all

    def ew_pair(names, start, tag):
        # intersection end
        end = min(ief_equities[t].index.max() for t in names)
        strat_eq = combine_equal_weight({t: ief_equities[t] for t in names}, start, end)
        bh_eq = combine_equal_weight({t: bh_equities[t] for t in names}, start, end)
        init = CASH0 * len(names)
        s = portfolio_stats(strat_eq, init, f"EW timing {tag}")
        b = portfolio_stats(bh_eq, init, f"EW buy-and-hold {tag}")
        return {
            "names": names,
            "n": len(names),
            "timing": s,
            "buy_and_hold": b,
            "cagr_delta_pp": round(s["cagr_pct"] - b["cagr_pct"], 2),
            "mdd_delta_pp": round(s["max_drawdown_pct"] - b["max_drawdown_pct"], 2),
            "sharpe_delta": round(s["sharpe"] - b["sharpe"], 2),
            "y2022_delta_pp": (
                None
                if s["y2022_pct"] is None or b["y2022_pct"] is None
                else round(s["y2022_pct"] - b["y2022_pct"], 2)
            ),
        }

    ew_all = ew_pair(list(starts.keys()), common_start_all, "all names")
    ew_early = ew_pair(early_names, common_start_early, "available by 2003")
    # ETFs only (no stocks — avoids survivorship in the portfolio test)
    etf_names = [t for t in starts if GROUP[t] in ("broad", "sector")]
    ew_etf = ew_pair(etf_names, max(starts[t] for t in etf_names), "ETFs only")

    agg = {
        "ief_all": summarize(ief_rows, "IEF sleeve, each ticker's max IEF-overlap window"),
        "ief_etf": summarize([r for r in ief_rows if r["group"] != "stock"], "IEF sleeve, ETFs only"),
        "ief_stocks": summarize([r for r in ief_rows if r["group"] == "stock"], "IEF sleeve, large-cap stocks (survivorship bias)"),
        "bil_all": summarize(bil_rows, "BIL sleeve, each ticker's max BIL-overlap window"),
        "bil_etf": summarize([r for r in bil_rows if r["group"] != "stock"], "BIL sleeve, ETFs only"),
        "bil_stocks": summarize([r for r in bil_rows if r["group"] == "stock"], "BIL sleeve, large-cap stocks (survivorship bias)"),
    }

    png = ROOT / "multi_200dma_sharpe_mdd_deltas.png"
    plot_deltas(
        ief_rows,
        png,
        "200-day timing vs buy-and-hold (IEF sleeve)",
        "Month-end signal, next-open fill, 0.14%/side. Each ticker uses its longest IEF-overlap window. "
        "Stocks are current survivors. Research only, not investment advice.",
    )

    csv_path = ROOT / "multi_200dma_results.csv"
    pd.DataFrame(ief_rows + bil_rows).to_csv(csv_path, index=False)

    results = {
        "ran_at_kst": ran_at,
        "rule": {
            "signal": "month-end close vs 200-day SMA",
            "fill": "next session open",
            "sleeves": "IEF primary; BIL variant",
            "costs": "0.14% per side on both legs of a switch",
            "end": END_DATE,
        },
        "universe": {"broad": BROAD, "sectors": SECTORS, "stocks": STOCKS},
        "survivorship_bias": (
            "The eight stocks (AAPL, MSFT, JPM, XOM, JNJ, KO, WMT, CAT) are current "
            "large-cap survivors. Names that shrank, were acquired, or failed are absent, "
            "so stock buy-and-hold and timing results are both biased upward. Prefer the "
            "ETF counts for robustness."
        ),
        "ief_sleeve": ief_rows,
        "bil_sleeve": bil_rows,
        "aggregate": agg,
        "equal_weight": {
            "all_names": ew_all,
            "available_by_2003": ew_early,
            "etfs_only": ew_etf,
        },
        "chart_png": str(png),
        "csv": str(csv_path),
        "disclaimer": "Research / education only. Not investment advice.",
    }
    out = ROOT / "multi_200dma_results.json"
    out.write_text(json.dumps(results, indent=2, default=str) + "\n")

    def mark(win):
        return "Y" if win else "."

    print("\n" + "=" * 108)
    print(f"Multi-ticker 200d / IEF   {ran_at}")
    print("=" * 108)
    print(f"{'Ticker':<6} {'Start':<10} {'CAGR s/bh':>16} {'MDD s/bh':>20} {'Sharpe s/bh':>14} {'Tr':>3} {'Bond%':>6} {'W:C M S':>8} {'2022 s/bh':>18}")
    for r in ief_rows:
        print(
            f"{r['ticker']:<6} {r['start']:<10} "
            f"{r['strat_cagr_pct']:6.2f}/{r['bh_cagr_pct']:6.2f}  "
            f"{r['strat_mdd_pct']:7.2f}/{r['bh_mdd_pct']:7.2f}  "
            f"{r['strat_sharpe']:5.2f}/{r['bh_sharpe']:5.2f}  "
            f"{r['strat_trades']:3} {r['time_in_bonds_pct']:5.1f}  "
            f"{mark(r['cagr_win'])} {mark(r['mdd_win'])} {mark(r['sharpe_win'])}  "
            f"{r['y2022_strat_pct']}/{r['y2022_bh_pct']}"
        )
    print("\nAggregate IEF sleeve (max window per ticker):")
    for key in ("ief_all", "ief_etf", "ief_stocks"):
        a = agg[key]
        print(
            f"  {a['label']}: n={a['n']}  "
            f"CAGR wins {a['cagr_wins']}/{a['n']} (med Δ {a['median_cagr_delta_pp']}pp)  "
            f"MDD wins {a['mdd_wins']}/{a['n']} (med Δ {a['median_mdd_delta_pp']}pp)  "
            f"Sharpe wins {a['sharpe_wins']}/{a['n']} (med Δ {a['median_sharpe_delta']})  "
            f"2022 wins {a['y2022_wins']}/{a['y2022_n']} (med Δ {a['median_y2022_delta_pp']}pp)"
        )
    print("\nAggregate BIL sleeve:")
    for key in ("bil_all", "bil_etf"):
        a = agg[key]
        print(
            f"  {a['label']}: n={a['n']}  "
            f"CAGR {a['cagr_wins']}/{a['n']}  MDD {a['mdd_wins']}/{a['n']}  "
            f"Sharpe {a['sharpe_wins']}/{a['n']}  2022 {a['y2022_wins']}/{a['y2022_n']}"
        )
    print("\nEqual-weight portfolios (IEF sleeve, no cross-rebalance):")
    for name, ew in (("all", ew_all), ("pre-2003 names", ew_early), ("ETFs only", ew_etf)):
        print(
            f"  {name} n={ew['n']} {ew['timing']['start']}→{ew['timing']['end']}:  "
            f"timing CAGR {ew['timing']['cagr_pct']}% MDD {ew['timing']['max_drawdown_pct']}% Sharpe {ew['timing']['sharpe']}  "
            f"vs EW B&H CAGR {ew['buy_and_hold']['cagr_pct']}% MDD {ew['buy_and_hold']['max_drawdown_pct']}% Sharpe {ew['buy_and_hold']['sharpe']}  "
            f"ΔCAGR {ew['cagr_delta_pp']}pp  ΔMDD {ew['mdd_delta_pp']}pp  ΔSharpe {ew['sharpe_delta']}  "
            f"2022 {ew['timing']['y2022_pct']} vs {ew['buy_and_hold']['y2022_pct']}"
        )
    print(f"\nWrote {out}")
    print(f"CSV   {csv_path}")
    print(f"Chart {png}")


if __name__ == "__main__":
    main()
