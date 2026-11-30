#!/usr/bin/env python3
"""backtest-expert process: SPY 200-day SMA timing, bonds when below.

Hypothesis (frozen before looking at results):
  Holding SPY only when its close is above the 200-day SMA, and otherwise
  holding intermediate Treasuries (IEF), cuts equity-crash damage enough to
  beat buy-and-hold SPY on a risk-adjusted basis and to beat a static 60/40
  SPY/IEF portfolio on return.

Primary rule (zero discretion):
  - Signal at month-end close: if SPY close > 200-day SMA, target SPY; else IEF
  - Fill at the next session's open
  - 100% in one asset; bond returns are earned while out of SPY (not cash)
  - No shorts, no leverage, no extra stops
  - Band = 0 for the pre-registered rule (a 1–3% hysteresis band is robustness only)

Costs (same as the prior SMA test):
  - Realistic: 0.14% per side (0.10% commission + 0.04% slippage)
  - Stress: 0.28% per side (2x)
  - A switch charges both the sell and the buy.

Variants: daily signals; bond leg IEF vs TLT vs BIL (BIL stands in for SGOV);
SMA 100/150/200/250; bands 0/1/2/3%.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from dataclasses import dataclass, asdict
from datetime import datetime
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

SEOUL = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
# Optional. Set EVALUATE_BACKTEST to evaluate_backtest.py if you keep a local copy.
EVAL_SCRIPT = Path(os.environ["EVALUATE_BACKTEST"]) if os.environ.get("EVALUATE_BACKTEST") else ROOT / "evaluate_backtest.py"
REPORT_DIR = ROOT / "reports" / "dma200"

CASH0 = 100_000.0
FEE_REALISTIC = 0.0014
FEE_STRESS = 0.0028
SMA_GRID = [100, 150, 200, 250]
BAND_GRID = [0.0, 0.01, 0.02, 0.03]
BASE_SMA = 200
BASE_BAND = 0.0
IS_YEARS = 5
OOS_YEARS = 1
DOWNLOAD_START = "2001-01-01"
# last bar requested by the brief
END_DATE = "2026-11-27"
SUB_START = "2015-01-01"
TICKERS = ["SPY", "IEF", "TLT", "BIL", "SGOV"]


def now_kst() -> str:
    return datetime.now(SEOUL).strftime("%Y-%m-%d %H:%M KST (Asia/Seoul)")


def load_prices() -> dict[str, pd.DataFrame]:
    cache = DATA_DIR / "etf_ohlc.parquet"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    raw = yf.download(
        TICKERS,
        start=DOWNLOAD_START,
        end="2026-11-28",
        auto_adjust=True,
        progress=False,
        threads=False,
        group_by="ticker",
    )
    out: dict[str, pd.DataFrame] = {}
    for t in TICKERS:
        df = raw[t].copy()
        df.columns = [str(c).title() for c in df.columns]
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(how="all")
        df = df.dropna(subset=["Open", "Close"])
        df.index = pd.to_datetime(df.index)
        if df.index.tz is not None:
            df.index = df.index.tz_convert("America/New_York").tz_localize(None)
        df = df.sort_index()
        # clip to requested last bar
        df = df.loc[:END_DATE]
        out[t] = df
    # cache as pickle (no pyarrow needed)
    packed = []
    for ticker, df in out.items():
        tmp = df.copy()
        tmp["Ticker"] = ticker
        packed.append(tmp)
    pd.concat(packed).to_pickle(DATA_DIR / "etf_ohlc.pkl")
    return out


def align(a: pd.DataFrame, b: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    idx = a.index.intersection(b.index)
    return a.loc[idx].copy(), b.loc[idx].copy()


def month_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(idx, index=idx)
    return pd.DatetimeIndex(s.groupby(idx.to_period("M")).max())


def calendar_cagr(final: float, start: float, first, last) -> float:
    days = (pd.Timestamp(last) - pd.Timestamp(first)).days
    years = days / 365.25
    if years <= 0 or start <= 0 or final <= 0:
        return float("nan")
    return (final / start) ** (1 / years) - 1


def max_drawdown(equity: pd.Series) -> float:
    peak = equity.cummax()
    return float((equity / peak - 1.0).min())


def sharpe_252(equity: pd.Series) -> float:
    rets = equity.pct_change().dropna()
    if rets.empty or float(rets.std(ddof=1)) == 0:
        return float("nan")
    return float(np.sqrt(252) * rets.mean() / rets.std(ddof=1))


def update_target(current: str | None, close: float, sma: float, band: float) -> str:
    """Return 'spy' or 'bond'. Band=0 is a hard close > sma rule."""
    if band <= 0:
        return "spy" if close > sma else "bond"
    upper = sma * (1 + band)
    lower = sma * (1 - band)
    if current is None:
        return "spy" if close > sma else "bond"
    if current == "spy" and close < lower:
        return "bond"
    if current == "bond" and close > upper:
        return "spy"
    return current


@dataclass
class Trade:
    asset: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    ret_pct: float


@dataclass
class RunResult:
    label: str
    start: str
    end: str
    equity_final: float
    total_return_pct: float
    cagr_pct: float
    max_drawdown_pct: float
    sharpe: float
    num_trades: int
    num_switches: int
    win_rate_pct: float | None
    avg_win_pct: float | None
    avg_loss_pct: float | None
    time_in_bonds_pct: float
    time_in_spy_pct: float
    trades: list[Trade]
    equity: pd.Series


def _leg_ret(exit_px: float, entry_px: float, fee: float) -> float:
    return ((exit_px * (1 - fee)) / (entry_px * (1 + fee)) - 1) * 100


def simulate_timing(
    spy: pd.DataFrame,
    bond: pd.DataFrame,
    sma_n: int,
    band: float,
    fee: float,
    trade_start,
    trade_end,
    signal: str = "month",
    init_cash: float = CASH0,
    label: str = "",
) -> RunResult:
    # SMA on full SPY history (warmup before the bond listing / window start)
    sma_full = spy["Close"].rolling(sma_n, min_periods=sma_n).mean()
    spy, bond = align(spy, bond)
    idx = spy.index
    sma = sma_full.reindex(idx)
    start, end = pd.Timestamp(trade_start), pd.Timestamp(trade_end)
    window = idx[(idx >= start) & (idx <= end)]
    if len(window) < 5:
        raise RuntimeError(f"empty window {trade_start}..{trade_end}")

    if signal == "month":
        sig_days = month_ends(idx)
    elif signal == "daily":
        sig_days = idx
    else:
        raise ValueError(signal)

    # Build exec_date -> target from signals (next open). Use only valid SMA.
    exec_target: dict[pd.Timestamp, str] = {}
    target: str | None = None
    for d in sig_days:
        if d not in sma.index or pd.isna(sma.loc[d]):
            continue
        target = update_target(target, float(spy["Close"].loc[d]), float(sma.loc[d]), band)
        loc = idx.get_loc(d)
        if isinstance(loc, slice):
            continue
        if loc + 1 < len(idx):
            exec_target[idx[loc + 1]] = target

    # Last target known before or at start, for first fill in window
    pre = [e for e in exec_target.keys() if e <= window[0]]
    pending = exec_target[pre[-1]] if pre else None
    # If the first window bar itself is an exec date, that overwrites pending below

    cash = init_cash
    shares = 0.0
    held: str | None = None
    entry_px = None
    entry_time = None
    trades: list[Trade] = []
    equity_vals = []
    bond_days = 0
    spy_days = 0
    switches = 0

    def mark(t):
        if held == "spy":
            return shares * float(spy["Close"].loc[t])
        if held == "bond":
            return shares * float(bond["Close"].loc[t])
        return cash

    def close_leg(t, px, fee, trades, cash_from):
        nonlocal shares, held, entry_px, entry_time, cash
        cash = cash_from
        trades.append(
            Trade(
                asset=held,
                entry_time=str(pd.Timestamp(entry_time).date()),
                exit_time=str(t.date()),
                entry_price=float(entry_px),
                exit_price=float(px),
                ret_pct=float(_leg_ret(px, entry_px, fee)),
            )
        )
        shares = 0.0
        held = None
        entry_px = None
        entry_time = None

    for t in window:
        desired = exec_target.get(t, pending)
        if t in exec_target:
            pending = exec_target[t]
            desired = pending

        if desired is not None:
            o_spy = float(spy["Open"].loc[t])
            o_bond = float(bond["Open"].loc[t])
            if held is None:
                px = o_spy if desired == "spy" else o_bond
                notional = cash / (1 + fee)
                shares = notional / px
                cash = 0.0
                held = desired
                entry_px = px
                entry_time = t
            elif held != desired:
                # sell then buy
                px_sell = o_spy if held == "spy" else o_bond
                proceeds = shares * px_sell * (1 - fee)
                close_leg(t, px_sell, fee, trades, proceeds)
                px_buy = o_spy if desired == "spy" else o_bond
                notional = cash / (1 + fee)
                shares = notional / px_buy
                cash = 0.0
                held = desired
                entry_px = px_buy
                entry_time = t
                switches += 1

        eq = mark(t)
        equity_vals.append(eq)
        if held == "bond":
            bond_days += 1
        elif held == "spy":
            spy_days += 1

    # finalize open leg at last close
    last = window[-1]
    if held is not None:
        px = float(spy["Close"].loc[last] if held == "spy" else bond["Close"].loc[last])
        proceeds = shares * px * (1 - fee)
        close_leg(last, px, fee, trades, proceeds)
        equity_vals[-1] = cash
        shares = 0.0

    equity = pd.Series(equity_vals, index=window, name="equity")
    wins = [tr.ret_pct for tr in trades if tr.ret_pct > 0]
    losses = [tr.ret_pct for tr in trades if tr.ret_pct < 0]
    n = len(trades)
    n_days = len(window)
    final = float(equity.iloc[-1])
    return RunResult(
        label=label,
        start=str(window[0].date()),
        end=str(window[-1].date()),
        equity_final=final,
        total_return_pct=(final / init_cash - 1) * 100,
        cagr_pct=calendar_cagr(final, init_cash, window[0], window[-1]) * 100,
        max_drawdown_pct=max_drawdown(equity) * 100,
        sharpe=sharpe_252(equity),
        num_trades=n,
        num_switches=switches,
        win_rate_pct=(len(wins) / n * 100) if n else None,
        avg_win_pct=float(np.mean(wins)) if wins else None,
        avg_loss_pct=float(-np.mean(losses)) if losses else None,
        time_in_bonds_pct=100.0 * bond_days / n_days,
        time_in_spy_pct=100.0 * spy_days / n_days,
        trades=trades,
        equity=equity,
    )


def buy_and_hold_asset(
    prices: pd.DataFrame,
    fee: float,
    trade_start,
    trade_end,
    init_cash: float = CASH0,
    label: str = "buy_and_hold",
) -> RunResult:
    start, end = pd.Timestamp(trade_start), pd.Timestamp(trade_end)
    window = prices.index[(prices.index >= start) & (prices.index <= end)]
    first, last = window[0], window[-1]
    entry = float(prices["Open"].loc[first])
    shares = (init_cash / (1 + fee)) / entry
    equity = shares * prices["Close"].loc[window]
    exit_px = float(prices["Close"].loc[last])
    final = shares * exit_px * (1 - fee)
    equity = equity.copy()
    equity.iloc[-1] = final
    ret = _leg_ret(exit_px, entry, fee)
    tr = Trade(
        asset=label,
        entry_time=str(first.date()),
        exit_time=str(last.date()),
        entry_price=entry,
        exit_price=exit_px,
        ret_pct=ret,
    )
    return RunResult(
        label=label,
        start=str(first.date()),
        end=str(last.date()),
        equity_final=final,
        total_return_pct=(final / init_cash - 1) * 100,
        cagr_pct=calendar_cagr(final, init_cash, first, last) * 100,
        max_drawdown_pct=max_drawdown(equity) * 100,
        sharpe=sharpe_252(equity),
        num_trades=1,
        num_switches=0,
        win_rate_pct=100.0 if ret > 0 else 0.0,
        avg_win_pct=ret if ret > 0 else None,
        avg_loss_pct=(-ret if ret < 0 else None),
        time_in_bonds_pct=0.0 if "spy" in label.lower() or label.upper() == "SPY" else 100.0,
        time_in_spy_pct=100.0 if "spy" in label.lower() or label.upper() == "SPY" else 0.0,
        trades=[tr],
        equity=equity,
    )


def sixty_forty(
    spy: pd.DataFrame,
    bond: pd.DataFrame,
    fee: float,
    trade_start,
    trade_end,
    spy_w: float = 0.60,
    init_cash: float = CASH0,
    label: str = "60/40 SPY/IEF monthly",
) -> RunResult:
    """Monthly rebalance to spy_w / (1-spy_w) at next open; fees on traded notional."""
    spy, bond = align(spy, bond)
    idx = spy.index
    start, end = pd.Timestamp(trade_start), pd.Timestamp(trade_end)
    window = idx[(idx >= start) & (idx <= end)]
    ends = set(month_ends(idx))
    # rebalance exec = next open after month-end; also rebalance at first open
    exec_reb = {window[0]}
    for d in ends:
        if d not in idx:
            continue
        loc = idx.get_loc(d)
        if loc + 1 < len(idx) and idx[loc + 1] in window:
            exec_reb.add(idx[loc + 1])

    shares_s = 0.0
    shares_b = 0.0
    equity_vals = []
    n_reb = 0

    def value_at(t, use="close"):
        col = "Close" if use == "close" else "Open"
        return shares_s * float(spy[col].loc[t]) + shares_b * float(bond[col].loc[t])

    for t in window:
        if t in exec_reb:
            if shares_s == 0 and shares_b == 0:
                eq = init_cash
            else:
                eq = value_at(t, use="open")
            tgt_s = eq * spy_w
            tgt_b = eq * (1 - spy_w)
            cur_s = shares_s * float(spy["Open"].loc[t])
            cur_b = shares_b * float(bond["Open"].loc[t])
            # trade toward target; fee on |delta|
            d_s = tgt_s - cur_s
            d_b = tgt_b - cur_b
            # paying fees reduces equity slightly; apply fee on traded notional and resize
            traded = abs(d_s) + abs(d_b)
            eq_after = eq - traded * fee
            tgt_s = eq_after * spy_w
            tgt_b = eq_after * (1 - spy_w)
            shares_s = tgt_s / float(spy["Open"].loc[t])
            shares_b = tgt_b / float(bond["Open"].loc[t])
            n_reb += 1
        equity_vals.append(value_at(t, use="close"))

    last = window[-1]
    # finalize: no forced liquidation fee for a going-concern benchmark? For apples-to-apples
    # with other runs, charge exit fees on both legs at last close.
    gs = shares_s * float(spy["Close"].loc[last])
    gb = shares_b * float(bond["Close"].loc[last])
    final = (gs + gb) * (1 - fee)
    equity_vals[-1] = final
    equity = pd.Series(equity_vals, index=window, name="equity")
    return RunResult(
        label=label,
        start=str(window[0].date()),
        end=str(window[-1].date()),
        equity_final=final,
        total_return_pct=(final / init_cash - 1) * 100,
        cagr_pct=calendar_cagr(final, init_cash, window[0], window[-1]) * 100,
        max_drawdown_pct=max_drawdown(equity) * 100,
        sharpe=sharpe_252(equity),
        num_trades=n_reb,
        num_switches=0,
        win_rate_pct=None,
        avg_win_pct=None,
        avg_loss_pct=None,
        time_in_bonds_pct=40.0,
        time_in_spy_pct=60.0,
        trades=[],
        equity=equity,
    )


def metrics(r: RunResult, include_trades: bool = False) -> dict:
    d = {
        "label": r.label,
        "start": r.start,
        "end": r.end,
        "equity_final": round(r.equity_final, 2),
        "total_return_pct": round(r.total_return_pct, 2),
        "cagr_pct": None if r.cagr_pct != r.cagr_pct else round(r.cagr_pct, 2),
        "max_drawdown_pct": round(r.max_drawdown_pct, 2),
        "sharpe": None if r.sharpe != r.sharpe else round(r.sharpe, 2),
        "num_trades": r.num_trades,
        "num_switches": r.num_switches,
        "win_rate_pct": None if r.win_rate_pct is None else round(r.win_rate_pct, 2),
        "avg_win_pct": None if r.avg_win_pct is None else round(r.avg_win_pct, 2),
        "avg_loss_pct": None if r.avg_loss_pct is None else round(r.avg_loss_pct, 2),
        "time_in_bonds_pct": round(r.time_in_bonds_pct, 1),
        "time_in_spy_pct": round(r.time_in_spy_pct, 1),
    }
    if include_trades:
        d["trades"] = [asdict(t) for t in r.trades]
    return d


def slice_equity_stats(equity: pd.Series, start, end, init_override=None) -> dict:
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    part = equity.loc[(equity.index >= s) & (equity.index <= e)]
    if part.empty:
        return {"error": f"no bars {start}..{end}"}
    # Use first close-to-last close return (path already includes costs along the way)
    start_eq = float(part.iloc[0]) if init_override is None else float(init_override)
    # For calendar windows, start from previous close if available for a full-year return?
    # Use first equity in window as base (intraday already marked at close). Fine.
    final = float(part.iloc[-1])
    ret = (final / start_eq - 1) * 100
    return {
        "start": str(part.index[0].date()),
        "end": str(part.index[-1].date()),
        "total_return_pct": round(ret, 2),
        "cagr_pct": round(calendar_cagr(final, start_eq, part.index[0], part.index[-1]) * 100, 2),
        "max_drawdown_pct": round(max_drawdown(part) * 100, 2),
        "sharpe": round(sharpe_252(part), 2) if sharpe_252(part) == sharpe_252(part) else None,
    }


def year_by_year(equity_map: dict[str, pd.Series]) -> list[dict]:
    # common years
    any_eq = next(iter(equity_map.values()))
    years = range(any_eq.index[0].year, any_eq.index[-1].year + 1)
    rows = []
    for y in years:
        row = {"year": y}
        for name, eq in equity_map.items():
            part = eq.loc[str(y)]
            if len(part) < 3:
                continue
            # year return: from last close of prior year if present, else first close
            prev = eq.loc[eq.index < part.index[0]]
            base = float(prev.iloc[-1]) if len(prev) else float(part.iloc[0])
            final = float(part.iloc[-1])
            row[name] = {
                "total_return_pct": round((final / base - 1) * 100, 2),
                "max_drawdown_pct": round(max_drawdown(part) * 100, 2),
            }
        if len(row) > 1:
            rows.append(row)
    return rows


def walk_forward(spy, bond, fee, trade_start, trade_end, signal="month") -> dict:
    start, end = pd.Timestamp(trade_start), pd.Timestamp(trade_end)
    windows = []
    is_start = start
    while True:
        is_end = is_start + pd.DateOffset(years=IS_YEARS) - pd.Timedelta(days=1)
        oos_start = is_end + pd.Timedelta(days=1)
        oos_end = is_start + pd.DateOffset(years=IS_YEARS + OOS_YEARS) - pd.Timedelta(days=1)
        if oos_start > end:
            break
        if oos_end > end:
            oos_end = end
        if spy.index[(spy.index >= oos_start) & (spy.index <= oos_end)].empty:
            break
        windows.append((is_start, is_end, oos_start, oos_end))
        is_start = is_start + pd.DateOffset(years=OOS_YEARS)

    details = []
    stitched = []
    capital = CASH0
    all_trades: list[Trade] = []
    for is_s, is_e, oos_s, oos_e in windows:
        scored = []
        for n in SMA_GRID:
            for b in BAND_GRID:
                r = simulate_timing(
                    spy, bond, n, b, fee, is_s, is_e, signal=signal, label=f"{n}/{b}"
                )
                scored.append((r.cagr_pct if r.cagr_pct == r.cagr_pct else -999, n, b, r))
        scored.sort(key=lambda x: (x[0], x[3].sharpe if x[3].sharpe == x[3].sharpe else -999), reverse=True)
        _cagr, n, b, best = scored[0]
        oos = simulate_timing(
            spy, bond, n, b, fee, oos_s, oos_e, signal=signal, init_cash=capital, label=f"{n}/{b}"
        )
        oos_bh = buy_and_hold_asset(spy, fee, oos_s, oos_e, label="SPY")
        details.append(
            {
                "is_start": str(is_s.date()),
                "is_end": str(is_e.date()),
                "oos_start": str(oos_s.date()),
                "oos_end": str(oos_e.date()),
                "chosen": {"sma": n, "band": b},
                "is": metrics(best),
                "oos": metrics(oos),
                "oos_spy_bh_cagr_pct": round(oos_bh.cagr_pct, 2),
                "oos_spy_bh_return_pct": round(oos_bh.total_return_pct, 2),
                "grid_top3": [
                    {"sma": nn, "band": bb, "is_cagr_pct": round(rr.cagr_pct, 2)}
                    for _, nn, bb, rr in scored[:3]
                ],
            }
        )
        # collect OOS trades at unit stats (percent per leg already in oos.trades)
        all_trades.extend(oos.trades)
        stitched.append(oos.equity)
        capital = float(oos.equity.iloc[-1])

    oos_equity = pd.concat(stitched)
    oos_equity = oos_equity[~oos_equity.index.duplicated(keep="last")].sort_index()
    final = float(oos_equity.iloc[-1])
    wins = [t.ret_pct for t in all_trades if t.ret_pct > 0]
    losses = [t.ret_pct for t in all_trades if t.ret_pct < 0]
    n = len(all_trades)
    combined = {
        "start": str(oos_equity.index[0].date()),
        "end": str(oos_equity.index[-1].date()),
        "equity_final": round(final, 2),
        "total_return_pct": round((final / CASH0 - 1) * 100, 2),
        "cagr_pct": round(calendar_cagr(final, CASH0, oos_equity.index[0], oos_equity.index[-1]) * 100, 2),
        "max_drawdown_pct": round(max_drawdown(oos_equity) * 100, 2),
        "sharpe": round(sharpe_252(oos_equity), 2),
        "num_trades": n,
        "win_rate_pct": None if not n else round(len(wins) / n * 100, 2),
        "avg_win_pct": None if not wins else round(float(np.mean(wins)), 2),
        "avg_loss_pct": None if not losses else round(float(-np.mean(losses)), 2),
        "n_windows": len(windows),
    }
    is_c = [d["is"]["cagr_pct"] for d in details if d["is"]["cagr_pct"] is not None]
    oos_c = [d["oos"]["cagr_pct"] for d in details if d["oos"]["cagr_pct"] is not None]
    mean_is = float(np.mean(is_c)) if is_c else None
    mean_oos = float(np.mean(oos_c)) if oos_c else None
    ratio = (mean_oos / mean_is) if (mean_is and mean_is > 0 and mean_oos is not None) else None
    return {
        "windows": details,
        "combined_oos": combined,
        "mean_is_cagr_pct": None if mean_is is None else round(mean_is, 2),
        "mean_oos_cagr_pct": None if mean_oos is None else round(mean_oos, 2),
        "oos_over_is_ratio": None if ratio is None else round(ratio, 2),
        "oos_below_half_is": bool(ratio is not None and ratio < 0.5),
        "equity": oos_equity,
        "trade_metrics_for_eval": {
            "num_trades": n,
            "win_rate_pct": None if not n else len(wins) / n * 100,
            "avg_win_pct": None if not wins else float(np.mean(wins)),
            "avg_loss_pct": None if not losses else float(-np.mean(losses)),
            "max_drawdown_pct": abs(max_drawdown(oos_equity) * 100),
            "years": (oos_equity.index[-1] - oos_equity.index[0]).days / 365.25,
        },
    }


def run_evaluator(label, trades, win_rate, avg_win, avg_loss, mdd_abs, years, params, slippage, outdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    if not EVAL_SCRIPT.exists():
        return {"label": label, "skipped": "set EVALUATE_BACKTEST to evaluate_backtest.py"}
    if trades is None or win_rate is None or avg_win is None or avg_loss is None:
        return {"label": label, "error": "missing trade stats"}
    cmd = [
        sys.executable,
        str(EVAL_SCRIPT),
        "--total-trades", str(int(trades)),
        "--win-rate", str(win_rate),
        "--avg-win-pct", str(avg_win),
        "--avg-loss-pct", str(avg_loss),
        "--max-drawdown-pct", str(abs(mdd_abs)),
        "--years-tested", str(int(years)),
        "--num-parameters", str(int(params)),
        "--output-dir", str(outdir),
    ]
    if slippage:
        cmd.append("--slippage-tested")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    payload = {"label": label, "returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr.strip()}
    jsons = sorted(outdir.glob("backtest_eval_*.json"), key=lambda p: p.stat().st_mtime)
    if jsons:
        payload["eval"] = json.loads(jsons[-1].read_text())
        payload["eval_json"] = str(jsons[-1])
        payload["eval_md"] = str(jsons[-1].with_suffix(".md"))
    return payload


def plot_equity_dd(series: dict[str, pd.Series], path: Path, title: str, footnote: str):
    colors = {
        "SPY 200d / IEF (month-end)": "#1f6feb",
        "Buy & hold SPY": "#4a4a4a",
        "60/40 SPY/IEF": "#2a9d8f",
    }
    fig, axes = plt.subplots(
        2, 1, figsize=(11.2, 8.0), sharex=True, gridspec_kw={"height_ratios": [3, 1.4]}
    )
    ax, axd = axes

    def to100(s):
        return s / float(s.iloc[0]) * 100

    for name, eq in series.items():
        c = colors.get(name, None)
        ax.plot(to100(eq), label=name, color=c, linewidth=1.7)
        dd = (eq / eq.cummax() - 1.0) * 100
        axd.plot(dd, label=name, color=c, linewidth=1.2)
    ax.set_title(title)
    ax.set_ylabel("Index (100 = start)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper left", frameon=False)
    axd.set_ylabel("Drawdown %")
    axd.set_ylim(None, 2)
    axd.axhline(0, color="#999", linewidth=0.6)
    axd.grid(True, alpha=0.3)
    axd.text(0.99, 0.08, footnote, transform=axd.transAxes, ha="right", va="bottom", fontsize=8, color="#555")
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def first_tradeable_start(spy: pd.DataFrame, bond: pd.DataFrame, max_sma: int = 200) -> pd.Timestamp:
    """First next-open after a month-end with a valid SMA, on dates the bond also trades.

    SMA is computed on the *full* SPY series so warmup before the bond's listing is used.
    """
    sma = spy["Close"].rolling(max_sma, min_periods=max_sma).mean()
    common = spy.index.intersection(bond.index)
    valid = common[sma.reindex(common).notna()]
    if len(valid) == 0:
        raise RuntimeError("no overlapping dates with a valid SMA")
    me = month_ends(spy.index)
    me = me[me.isin(valid)]
    if len(me) == 0:
        first_sig = valid[0]
    else:
        first_sig = me[0]
    loc = spy.index.get_loc(first_sig)
    if loc + 1 < len(spy.index) and spy.index[loc + 1] in bond.index:
        return spy.index[loc + 1]
    # if next SPY bar is not a bond bar, first common bar after the signal
    later = valid[valid > first_sig]
    return later[0] if len(later) else first_sig


def main() -> None:
    ran_at = now_kst()
    prices = load_prices()
    for t, df in prices.items():
        print(f"{t}: {df.index[0].date()} → {df.index[-1].date()}  n={len(df)}")

    spy, ief = prices["SPY"], prices["IEF"]
    tlt, bil = prices["TLT"], prices["BIL"]

    full_start = first_tradeable_start(spy, ief, max_sma=200)
    full_end = pd.Timestamp(END_DATE)
    print(f"Full sample start (200d SMA ready on full SPY, IEF listed): {full_start.date()}")

    # Primary
    primary = simulate_timing(
        spy, ief, BASE_SMA, BASE_BAND, FEE_REALISTIC, full_start, full_end,
        signal="month", label="month-end 200/IEF 0.14%",
    )
    stress = simulate_timing(
        spy, ief, BASE_SMA, BASE_BAND, FEE_STRESS, full_start, full_end,
        signal="month", label="month-end 200/IEF 0.28%",
    )
    daily = simulate_timing(
        spy, ief, BASE_SMA, BASE_BAND, FEE_REALISTIC, full_start, full_end,
        signal="daily", label="daily 200/IEF 0.14%",
    )
    spy_bh = buy_and_hold_asset(spy, FEE_REALISTIC, full_start, full_end, label="SPY")
    ief_bh = buy_and_hold_asset(ief, FEE_REALISTIC, full_start, full_end, label="IEF")
    alloc6040 = sixty_forty(spy, ief, FEE_REALISTIC, full_start, full_end)

    # Bond-leg variants on full IEF/TLT window
    tlt_run = simulate_timing(
        spy, tlt, BASE_SMA, BASE_BAND, FEE_REALISTIC, full_start, full_end,
        signal="month", label="month-end 200/TLT 0.14%",
    )

    # BIL common window (BIL from 2007-05-30)
    bil_start = first_tradeable_start(spy, bil, max_sma=200)
    print(f"BIL comparison start (SPY 200d already valid): {bil_start.date()}")
    ief_on_bil = simulate_timing(
        spy, ief, BASE_SMA, BASE_BAND, FEE_REALISTIC, bil_start, full_end,
        signal="month", label="200/IEF on BIL window",
    )
    tlt_on_bil = simulate_timing(
        spy, tlt, BASE_SMA, BASE_BAND, FEE_REALISTIC, bil_start, full_end,
        signal="month", label="200/TLT on BIL window",
    )
    bil_run = simulate_timing(
        spy, bil, BASE_SMA, BASE_BAND, FEE_REALISTIC, bil_start, full_end,
        signal="month", label="200/BIL on BIL window",
    )
    spy_bh_bil = buy_and_hold_asset(spy, FEE_REALISTIC, bil_start, full_end, label="SPY")
    alloc_bil = sixty_forty(spy, ief, FEE_REALISTIC, bil_start, full_end)

    # 2015-present (same primary rule, warmup signals allowed)
    sub = simulate_timing(
        spy, ief, BASE_SMA, BASE_BAND, FEE_REALISTIC, SUB_START, full_end,
        signal="month", label="month-end 200/IEF from 2015",
    )
    sub_daily = simulate_timing(
        spy, ief, BASE_SMA, BASE_BAND, FEE_REALISTIC, SUB_START, full_end,
        signal="daily", label="daily 200/IEF from 2015",
    )
    sub_bh = buy_and_hold_asset(spy, FEE_REALISTIC, SUB_START, full_end, label="SPY from 2015")
    sub_6040 = sixty_forty(spy, ief, FEE_REALISTIC, SUB_START, full_end)

    # Robustness grid (month-end, IEF, realistic, full sample)
    grid = []
    for n in SMA_GRID:
        for b in BAND_GRID:
            r = simulate_timing(
                spy, ief, n, b, FEE_REALISTIC, full_start, full_end,
                signal="month", label=f"sma{n} band{b:.0%}",
            )
            grid.append({"sma": n, "band": b, **metrics(r)})
    grid.sort(key=lambda d: (d["cagr_pct"] is not None, d["cagr_pct"] or -999), reverse=True)

    # Year-by-year + crash windows
    eqmap = {
        "timing": primary.equity,
        "spy_bh": spy_bh.equity,
        "alloc_60_40": alloc6040.equity,
        "tlt_timing": tlt_run.equity,
        "daily": daily.equity,
    }
    yearly = year_by_year(eqmap)
    crash_windows = {
        "gfc_2007-10-09_to_2009-03-09": ("2007-10-09", "2009-03-09"),
        "calendar_2008": ("2008-01-01", "2008-12-31"),
        "covid_2020-02-19_to_2020-03-23": ("2020-02-19", "2020-03-23"),
        "calendar_2020": ("2020-01-01", "2020-12-31"),
        "calendar_2022": ("2022-01-01", "2022-12-31"),
    }
    crashes = {}
    for name, (a, b) in crash_windows.items():
        crashes[name] = {
            k: slice_equity_stats(eq, a, b) for k, eq in {
                "timing_200_IEF": primary.equity,
                "daily_200_IEF": daily.equity,
                "timing_200_TLT": tlt_run.equity,
                "spy_bh": spy_bh.equity,
                "alloc_60_40": alloc6040.equity,
            }.items()
        }

    print("Running walk-forward (5y IS / 1y OOS, month-end, IEF)...")
    wf = walk_forward(spy, ief, FEE_REALISTIC, full_start, full_end, signal="month")
    wf_eq = wf.pop("equity")
    trade_eval = wf.pop("trade_metrics_for_eval")

    png = ROOT / "spy_200dma_bond_timing_equity.png"
    plot_equity_dd(
        {
            "SPY 200d / IEF (month-end)": primary.equity,
            "Buy & hold SPY": spy_bh.equity,
            "60/40 SPY/IEF": alloc6040.equity,
        },
        png,
        "SPY 200-day timing vs buy-and-hold vs 60/40",
        f"Month-end signal, next-open fill, 0.14%/side. {primary.start} → {primary.end}. Research only, not investment advice.",
    )

    years_full = (pd.Timestamp(primary.end) - pd.Timestamp(primary.start)).days / 365.25
    ev_primary = run_evaluator(
        "full-sample month-end 200/IEF realistic",
        primary.num_trades,
        primary.win_rate_pct,
        primary.avg_win_pct,
        primary.avg_loss_pct,
        abs(primary.max_drawdown_pct),
        math.floor(years_full),
        1,  # pre-registered rule has one parameter: SMA length
        True,
        REPORT_DIR / "primary",
    )
    ev_wf = run_evaluator(
        "walk-forward combined OOS",
        trade_eval["num_trades"],
        trade_eval["win_rate_pct"],
        trade_eval["avg_win_pct"],
        trade_eval["avg_loss_pct"],
        trade_eval["max_drawdown_pct"],
        math.floor(trade_eval["years"]),
        2,  # WF may choose SMA and band
        True,
        REPORT_DIR / "walkforward_oos",
    )
    ev_daily = run_evaluator(
        "full-sample daily 200/IEF realistic",
        daily.num_trades,
        daily.win_rate_pct,
        daily.avg_win_pct,
        daily.avg_loss_pct,
        abs(daily.max_drawdown_pct),
        math.floor(years_full),
        1,
        True,
        REPORT_DIR / "daily",
    )

    results = {
        "ran_at_kst": ran_at,
        "hypothesis": (
            "Holding SPY only when its close is above the 200-day SMA, and otherwise "
            "holding IEF, cuts equity-crash damage enough to beat buy-and-hold SPY on a "
            "risk-adjusted basis and to beat a static 60/40 SPY/IEF portfolio on return."
        ),
        "rules": {
            "primary": "month-end close vs 200-day SMA; next-open fill; 100% SPY or 100% IEF",
            "band": "0 for the pre-registered rule; 1–3% hysteresis tested in the grid",
            "costs": "0.14% per side realistic, 0.28% stress; charged on both legs of a switch",
            "full_sample": f"{primary.start} → {primary.end}",
            "subsample": f"{sub.start} → {sub.end}",
            "data": "yfinance auto_adjust=True; IEF/TLT from 2002-07-30, BIL from 2007-05-30, SGOV only from 2020-06-01 so BIL is the cash proxy",
        },
        "full_sample": {
            "primary_month_end_200_IEF": metrics(primary),
            "stress_month_end_200_IEF": metrics(stress),
            "daily_200_IEF": metrics(daily),
            "month_end_200_TLT": metrics(tlt_run),
            "spy_buy_and_hold": metrics(spy_bh),
            "ief_buy_and_hold": metrics(ief_bh),
            "static_60_40_spy_ief": metrics(alloc6040),
        },
        "bil_window": {
            "start": str(bil_start.date()),
            "month_end_200_IEF": metrics(ief_on_bil),
            "month_end_200_TLT": metrics(tlt_on_bil),
            "month_end_200_BIL": metrics(bil_run),
            "spy_buy_and_hold": metrics(spy_bh_bil),
            "static_60_40_spy_ief": metrics(alloc_bil),
        },
        "from_2015": {
            "month_end_200_IEF": metrics(sub),
            "daily_200_IEF": metrics(sub_daily),
            "spy_buy_and_hold": metrics(sub_bh),
            "static_60_40_spy_ief": metrics(sub_6040),
        },
        "parameter_grid": grid,
        "year_by_year": yearly,
        "crash_windows": crashes,
        "walk_forward": wf,
        "evaluations": {
            "primary": ev_primary,
            "walkforward_oos": ev_wf,
            "daily": ev_daily,
        },
        "chart_png": str(png),
        "disclaimer": "Research / education only. Not investment advice.",
    }
    out = ROOT / "spy_200dma_bond_timing_results.json"
    out.write_text(json.dumps(results, indent=2, default=str) + "\n")

    def fmt(x, s=""):
        if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
            return "n/a"
        return f"{x:.2f}{s}" if isinstance(x, float) else str(x)

    print("=" * 80)
    print(f"SPY 200d / bonds  |  {ran_at}")
    print(f"Full sample {primary.start} → {primary.end}  ({years_full:.2f} years)")
    print("=" * 80)
    rows = [
        primary, stress, daily, tlt_run, spy_bh, ief_bh, alloc6040,
    ]
    for r in rows:
        print(
            f"{r.label:32} CAGR {fmt(r.cagr_pct,'%'):>8}  MDD {fmt(r.max_drawdown_pct,'%'):>8}  "
            f"Sharpe {fmt(r.sharpe):>6}  Total {fmt(r.total_return_pct,'%'):>9}  "
            f"Trades {r.num_trades:3}  Sw {r.num_switches:3}  Bonds {fmt(r.time_in_bonds_pct,'%'):>6}"
        )
    print("\nBIL window:")
    for r in (ief_on_bil, tlt_on_bil, bil_run, spy_bh_bil, alloc_bil):
        print(
            f"{r.label:32} CAGR {fmt(r.cagr_pct,'%'):>8}  MDD {fmt(r.max_drawdown_pct,'%'):>8}  "
            f"Sharpe {fmt(r.sharpe):>6}  Trades {r.num_trades:3}  Bonds {fmt(r.time_in_bonds_pct,'%'):>6}"
        )
    print("\n2015-present:")
    for r in (sub, sub_daily, sub_bh, sub_6040):
        print(
            f"{r.label:32} CAGR {fmt(r.cagr_pct,'%'):>8}  MDD {fmt(r.max_drawdown_pct,'%'):>8}  "
            f"Sharpe {fmt(r.sharpe):>6}  Trades {r.num_trades:3}  Bonds {fmt(r.time_in_bonds_pct,'%'):>6}"
        )
    print("\nGrid top 8 by CAGR:")
    for d in grid[:8]:
        print(
            f"  SMA {d['sma']} band {d['band']:.0%}  CAGR {d['cagr_pct']}%  MDD {d['max_drawdown_pct']}%  "
            f"Sharpe {d['sharpe']}  Trades {d['num_trades']}  Bonds {d['time_in_bonds_pct']}%"
        )
    print(
        f"\nWalk-forward mean IS {wf['mean_is_cagr_pct']}%  mean OOS {wf['mean_oos_cagr_pct']}%  "
        f"OOS/IS {wf['oos_over_is_ratio']}  below_half={wf['oos_below_half_is']}"
    )
    print("  Combined OOS:", wf["combined_oos"])
    for d in wf["windows"]:
        ch = d["chosen"]
        print(
            f"    IS {d['is_start']}..{d['is_end']} -> SMA {ch['sma']} band {ch['band']}  "
            f"OOS {d['oos_start']}..{d['oos_end']}  OOS CAGR {d['oos']['cagr_pct']}%  "
            f"SPY {d['oos_spy_bh_cagr_pct']}%"
        )
    print("\nCrashes (total return %):")
    for name, block in crashes.items():
        bits = ", ".join(f"{k}={v.get('total_return_pct')}" for k, v in block.items())
        print(f"  {name}: {bits}")
    print("\nEvaluator:")
    for ev in (ev_primary, ev_wf, ev_daily):
        print(f"  {ev.get('label')}: {ev.get('stdout') or ev.get('stderr') or ev.get('error')}")
        if ev.get("eval"):
            e = ev["eval"]
            print(f"    decision={e.get('decision')} score={e.get('quality_score')} flags={e.get('blocking_reasons')}")
    print(f"\nWrote {out}")
    print(f"Chart {png}")


if __name__ == "__main__":
    main()
