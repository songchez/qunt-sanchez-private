#!/usr/bin/env python3
"""Follow claude-trading-skills backtest-expert methodology on a SPY SMA crossover.

Hypothesis (stated before looking at results):
  A long-only simple moving-average crossover on SPY — fully invested when the
  fast SMA is above the slow SMA, cash otherwise — captures the US equity trend
  and reduces bear-market damage enough to beat buy-and-hold on a risk-adjusted
  basis after realistic costs.

Why this strategy (not 50/200 alone, not dual momentum):
  The previous smoke test used SMA 50/200 (~6 round trips since 2015), which
  the skill's own 30-trade minimum would mark NOT_EVALUABLE. Monthly dual
  momentum (SPY/EFA/AGG) typically has even fewer switches. SMA 10/20 is the
  canonical backtesting.py example, uses two round-number parameters, and
  produces enough trades to actually score. 20/50 and 50/200 stay in the
  robustness grid so we can compare to the earlier smoke test.

Rules (zero discretion):
  - Universe: SPY (adjusted Yahoo prices via yfinance)
  - Signal: computed on the daily close (fast SMA crosses slow SMA)
  - Fill: next session's open (avoids close-of-signal look-ahead)
  - Long only; death cross exits to cash; no shorts, no stops, no targets
  - Position size: 100% of equity when long, 0% when flat
  - Parameters: baseline fast=10, slow=20 (2 parameters)

Costs:
  - Realistic: 0.14% per side = 0.10% commission + 0.04% slippage
    (slippage is 2x the skill's typical mega-cap estimate of 0.02%)
  - Stress: 0.28% per side (2x realistic), as the skill requests

Walk-forward:
  Rolling 3-year in-sample, 1-year out-of-sample, optimize IS calendar CAGR
  over the parameter grid (fast < slow). OOS years are stitched in sequence.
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
# Optional. Set EVALUATE_BACKTEST to evaluate_backtest.py if you keep a local copy.
EVAL_SCRIPT = Path(os.environ["EVALUATE_BACKTEST"]) if os.environ.get("EVALUATE_BACKTEST") else ROOT / "evaluate_backtest.py"
REPORT_DIR = ROOT / "reports"
TICKER = "SPY"
DATA_START = "2008-01-01"  # warmup history for the slowest SMA
TEST_START = "2015-01-01"
BASE_FAST, BASE_SLOW = 10, 20
FAST_GRID = [10, 20, 30, 50]
SLOW_GRID = [50, 100, 150, 200]
# include the official 10/20 baseline and 20/50 in the grid
FAST_GRID = [10, 20, 30, 50]
SLOW_GRID = [20, 50, 100, 150, 200]
CASH0 = 100_000.0
FEE_REALISTIC = 0.0014  # 0.14% per side
FEE_STRESS = 0.0028  # 0.28% per side
IS_YEARS = 3
OOS_YEARS = 1


def now_kst() -> str:
    return datetime.now(SEOUL).strftime("%Y-%m-%d %H:%M KST (Asia/Seoul)")


def load_spy() -> pd.DataFrame:
    raw = yf.download(
        TICKER,
        start=DATA_START,
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    if raw is None or raw.empty:
        raise RuntimeError("yfinance returned no SPY data")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw = raw.rename(columns={c: str(c).title() for c in raw.columns})
    data = raw[["Open", "High", "Low", "Close", "Volume"]].dropna().copy()
    data.index = pd.to_datetime(data.index)
    if data.index.tz is not None:
        data.index = data.index.tz_convert("America/New_York").tz_localize(None)
    return data


def calendar_cagr(final: float, start: float, first, last) -> float:
    days = (pd.Timestamp(last) - pd.Timestamp(first)).days
    years = days / 365.25
    if years <= 0 or start <= 0 or final <= 0:
        return float("nan")
    return (final / start) ** (1 / years) - 1


def max_drawdown(equity: pd.Series) -> float:
    peak = equity.cummax()
    dd = equity / peak - 1.0
    return float(dd.min())  # negative


def sharpe_252(equity: pd.Series) -> float:
    rets = equity.pct_change().dropna()
    if rets.empty or rets.std(ddof=1) == 0:
        return float("nan")
    return float(np.sqrt(252) * rets.mean() / rets.std(ddof=1))


@dataclass
class Trade:
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    ret_pct: float  # percent, after fees


@dataclass
class RunResult:
    fast: int
    slow: int
    fee: float
    start: str
    end: str
    equity_final: float
    total_return_pct: float
    cagr_pct: float
    max_drawdown_pct: float
    sharpe: float
    num_trades: int
    win_rate_pct: float | None
    avg_win_pct: float | None
    avg_loss_pct: float | None  # positive number, per evaluator
    exposure_pct: float
    trades: list[Trade]
    equity: pd.Series | None = None


def simulate(
    data: pd.DataFrame,
    fast: int,
    slow: int,
    fee: float,
    start: str,
    end: str,
    init_cash: float = CASH0,
) -> RunResult:
    """Long-only SMA cross, signal on close, fill at next open, costs on notional."""
    if fast >= slow:
        raise ValueError("fast must be < slow")
    close = data["Close"]
    open_ = data["Open"]
    sma_f = close.rolling(fast, min_periods=fast).mean()
    sma_s = close.rolling(slow, min_periods=slow).mean()
    above = sma_f > sma_s
    # valid once both SMAs exist
    valid = sma_f.notna() & sma_s.notna()
    golden = valid & above & ~above.shift(1).fillna(False)
    death = valid & ~above & above.shift(1).fillna(False)
    # execute next bar's open
    buy_at = golden.shift(1).fillna(False)
    sell_at = death.shift(1).fillna(False)

    idx = data.index
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    in_window = (idx >= start_ts) & (idx <= end_ts)
    window_idx = idx[in_window]
    if len(window_idx) < 2:
        raise RuntimeError(f"No bars in window {start}..{end}")

    cash = init_cash
    shares = 0.0
    position = 0  # 0 or 1
    entry_px = None
    entry_time = None
    trades: list[Trade] = []
    equity_vals = []

    def mark(i, px_close):
        return cash + shares * px_close

    last_i = window_idx[-1]
    for t in window_idx:
        o, c = float(open_.loc[t]), float(close.loc[t])
        # entries/exits at today's open, based on yesterday's close signal
        if position == 1 and bool(sell_at.loc[t]):
            proceeds = shares * o
            cost = proceeds * fee
            cash = proceeds - cost
            ret_pct = (cash / (shares * entry_px) - 1.0) * 100 if entry_px else 0.0
            # more accurately: from equity committed at entry after fee
            trades.append(
                Trade(
                    entry_time=str(pd.Timestamp(entry_time).date()),
                    exit_time=str(t.date()),
                    entry_price=float(entry_px),
                    exit_price=o,
                    ret_pct=float(((o * (1 - fee)) / (entry_px * (1 + fee)) - 1) * 100),
                )
            )
            shares = 0.0
            position = 0
            entry_px = None
            entry_time = None
        if position == 0 and bool(buy_at.loc[t]):
            # spend all cash, pay fee
            notional = cash / (1 + fee)
            shares = notional / o
            cash = 0.0
            position = 1
            entry_px = o
            entry_time = t
        equity_vals.append(mark(t, c))

    # finalize open trade at last close (skill: close remaining exposure)
    if position == 1:
        t = last_i
        c = float(close.loc[t])
        proceeds = shares * c
        cost = proceeds * fee
        cash = proceeds - cost
        trades.append(
            Trade(
                entry_time=str(pd.Timestamp(entry_time).date()),
                exit_time=str(t.date()),
                entry_price=float(entry_px),
                exit_price=c,
                ret_pct=float(((c * (1 - fee)) / (entry_px * (1 + fee)) - 1) * 100),
            )
        )
        shares = 0.0
        position = 0
        equity_vals[-1] = cash

    equity = pd.Series(equity_vals, index=window_idx, name="equity")
    wins = [tr.ret_pct for tr in trades if tr.ret_pct > 0]
    losses = [tr.ret_pct for tr in trades if tr.ret_pct < 0]
    # trades that are exactly 0 go neither; evaluator needs avg win/loss
    n = len(trades)
    win_rate = (len(wins) / n * 100) if n else None
    avg_win = float(np.mean(wins)) if wins else None
    avg_loss = float(-np.mean(losses)) if losses else None  # positive
    # exposure: fraction of days with a position. Reconstruct from trades.
    long_days = 0
    pos = 0
    # Use equity path vs cash-only: approximate from trade intervals
    for tr in trades:
        a = pd.Timestamp(tr.entry_time)
        b = pd.Timestamp(tr.exit_time)
        long_days += int(((window_idx >= a) & (window_idx <= b)).sum())
    exposure = 100.0 * long_days / len(window_idx) if len(window_idx) else 0.0

    final = float(equity.iloc[-1])
    return RunResult(
        fast=fast,
        slow=slow,
        fee=fee,
        start=str(window_idx[0].date()),
        end=str(window_idx[-1].date()),
        equity_final=final,
        total_return_pct=(final / init_cash - 1) * 100,
        cagr_pct=calendar_cagr(final, init_cash, window_idx[0], window_idx[-1]) * 100,
        max_drawdown_pct=max_drawdown(equity) * 100,
        sharpe=sharpe_252(equity),
        num_trades=n,
        win_rate_pct=win_rate,
        avg_win_pct=avg_win,
        avg_loss_pct=avg_loss,
        exposure_pct=exposure,
        trades=trades,
        equity=equity,
    )


def buy_and_hold(data: pd.DataFrame, fee: float, start: str, end: str) -> RunResult:
    """Buy at first window open, sell at last close, one trade, same fee model."""
    close = data["Close"]
    open_ = data["Open"]
    idx = data.index
    window_idx = idx[(idx >= pd.Timestamp(start)) & (idx <= pd.Timestamp(end))]
    first, last = window_idx[0], window_idx[-1]
    entry = float(open_.loc[first])
    shares = (CASH0 / (1 + fee)) / entry
    equity = shares * close.loc[window_idx]
    # at end, sell with fee
    final_px = float(close.loc[last])
    final = shares * final_px * (1 - fee)
    equity = equity.copy()
    equity.iloc[-1] = final
    ret_pct = ((final_px * (1 - fee)) / (entry * (1 + fee)) - 1) * 100
    tr = Trade(
        entry_time=str(first.date()),
        exit_time=str(last.date()),
        entry_price=entry,
        exit_price=final_px,
        ret_pct=ret_pct,
    )
    return RunResult(
        fast=0,
        slow=0,
        fee=fee,
        start=str(first.date()),
        end=str(last.date()),
        equity_final=final,
        total_return_pct=(final / CASH0 - 1) * 100,
        cagr_pct=calendar_cagr(final, CASH0, first, last) * 100,
        max_drawdown_pct=max_drawdown(equity) * 100,
        sharpe=sharpe_252(equity),
        num_trades=1,
        win_rate_pct=100.0 if ret_pct > 0 else 0.0,
        avg_win_pct=ret_pct if ret_pct > 0 else None,
        avg_loss_pct=(-ret_pct if ret_pct < 0 else None),
        exposure_pct=100.0,
        trades=[tr],
        equity=equity,
    )


def param_grid() -> list[tuple[int, int]]:
    out = []
    for f in FAST_GRID:
        for s in SLOW_GRID:
            if f < s:
                out.append((f, s))
    return out


def metrics_dict(r: RunResult, include_trades=False) -> dict:
    d = {
        "fast": r.fast,
        "slow": r.slow,
        "fee": r.fee,
        "start": r.start,
        "end": r.end,
        "equity_final": round(r.equity_final, 2),
        "total_return_pct": round(r.total_return_pct, 2),
        "cagr_pct": round(r.cagr_pct, 2) if r.cagr_pct == r.cagr_pct else None,
        "max_drawdown_pct": round(r.max_drawdown_pct, 2),
        "sharpe": round(r.sharpe, 2) if r.sharpe == r.sharpe else None,
        "num_trades": r.num_trades,
        "win_rate_pct": None if r.win_rate_pct is None else round(r.win_rate_pct, 2),
        "avg_win_pct": None if r.avg_win_pct is None else round(r.avg_win_pct, 2),
        "avg_loss_pct": None if r.avg_loss_pct is None else round(r.avg_loss_pct, 2),
        "exposure_pct": round(r.exposure_pct, 1),
    }
    if include_trades:
        d["trades"] = [asdict(t) for t in r.trades]
    return d


def year_by_year(data, fast, slow, fee, start, end) -> list[dict]:
    rows = []
    years = range(pd.Timestamp(start).year, pd.Timestamp(end).year + 1)
    for y in years:
        ys, ye = f"{y}-01-01", f"{y}-12-31"
        if pd.Timestamp(ys) < pd.Timestamp(start):
            ys = start
        if pd.Timestamp(ye) > pd.Timestamp(end):
            ye = end
        w = data.index[(data.index >= ys) & (data.index <= ye)]
        if len(w) < 5:
            continue
        r = simulate(data, fast, slow, fee, ys, ye)
        b = buy_and_hold(data, fee, ys, ye)
        rows.append(
            {
                "year": y,
                "strategy": {
                    "cagr_pct": round(r.cagr_pct, 2),
                    "total_return_pct": round(r.total_return_pct, 2),
                    "max_drawdown_pct": round(r.max_drawdown_pct, 2),
                    "sharpe": None if r.sharpe != r.sharpe else round(r.sharpe, 2),
                    "num_trades": r.num_trades,
                },
                "buy_and_hold": {
                    "cagr_pct": round(b.cagr_pct, 2),
                    "total_return_pct": round(b.total_return_pct, 2),
                    "max_drawdown_pct": round(b.max_drawdown_pct, 2),
                    "sharpe": None if b.sharpe != b.sharpe else round(b.sharpe, 2),
                },
            }
        )
    return rows


def walk_forward(data, fee, test_start, test_end) -> dict:
    """Rolling 3y IS / 1y OOS, maximize IS calendar CAGR, stitch OOS equity."""
    grid = param_grid()
    start = pd.Timestamp(test_start)
    end = pd.Timestamp(test_end)
    # first IS: [start, start+3y), first OOS: next 1y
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
        # need some OOS bars
        if data.index[(data.index >= oos_start) & (data.index <= oos_end)].empty:
            break
        windows.append((is_start, is_end, oos_start, oos_end))
        is_start = is_start + pd.DateOffset(years=OOS_YEARS)
        # stop if next OOS would be empty
        if is_start + pd.DateOffset(years=IS_YEARS) > end:
            # still allow a partial last OOS if IS is complete and some OOS remains
            pass

    stitched = []
    details = []
    capital = CASH0
    for is_s, is_e, oos_s, oos_e in windows:
        scored = []
        for f, s in grid:
            r = simulate(data, f, s, fee, str(is_s.date()), str(is_e.date()))
            scored.append((r.cagr_pct if r.cagr_pct == r.cagr_pct else -999, r))
        scored.sort(key=lambda x: (x[0], x[1].sharpe if x[1].sharpe == x[1].sharpe else -999), reverse=True)
        best = scored[0][1]
        oos = simulate(
            data,
            best.fast,
            best.slow,
            fee,
            str(oos_s.date()),
            str(oos_e.date()),
            init_cash=capital,
        )
        # also IS and OOS buy-hold for comparison at same capital start for OOS
        oos_bh = buy_and_hold(data, fee, str(oos_s.date()), str(oos_e.date()))
        # rescale BH later; store raw
        details.append(
            {
                "is_start": str(is_s.date()),
                "is_end": str(is_e.date()),
                "oos_start": str(oos_s.date()),
                "oos_end": str(oos_e.date()),
                "chosen": f"{best.fast}/{best.slow}",
                "is": metrics_dict(best),
                "oos": metrics_dict(oos),
                "oos_buy_and_hold_return_pct": round(oos_bh.total_return_pct, 2),
                "oos_buy_and_hold_cagr_pct": round(oos_bh.cagr_pct, 2),
                "grid_top3": [
                    {"pair": f"{r.fast}/{r.slow}", "is_cagr_pct": round(r.cagr_pct, 2)}
                    for _, r in scored[:3]
                ],
            }
        )
        eq = oos.equity.copy()
        stitched.append(eq)
        capital = float(eq.iloc[-1])

    if not stitched:
        raise RuntimeError("No walk-forward windows produced")
    # stitch (windows should be contiguous and non-overlapping)
    oos_equity = pd.concat(stitched)
    oos_equity = oos_equity[~oos_equity.index.duplicated(keep="last")]
    oos_equity = oos_equity.sort_index()
    # Combined OOS metrics
    final = float(oos_equity.iloc[-1])
    # Collect OOS trades with returns in percent of that trade (not path-dependent)
    all_trades: list[Trade] = []
    # re-simulate each OOS at unit cash just to gather trade % — already in details
    # Rebuild trades by re-running each window at CASH0? Use details oos num, but we need avg win/loss.
    # Re-run with stored chosen params at CASH0 for trade-level stats, but equity path uses stitched capital.
    trade_objs = []
    for d, (is_s, is_e, oos_s, oos_e) in zip(details, windows):
        f, s = map(int, d["chosen"].split("/"))
        r = simulate(data, f, s, fee, str(oos_s.date()), str(oos_e.date()))
        trade_objs.extend(r.trades)

    wins = [t.ret_pct for t in trade_objs if t.ret_pct > 0]
    losses = [t.ret_pct for t in trade_objs if t.ret_pct < 0]
    n = len(trade_objs)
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
    # mean IS vs mean OOS CAGR (equal-weighted windows)
    is_cagrs = [d["is"]["cagr_pct"] for d in details if d["is"]["cagr_pct"] is not None]
    oos_cagrs = [d["oos"]["cagr_pct"] for d in details if d["oos"]["cagr_pct"] is not None]
    mean_is = float(np.mean(is_cagrs)) if is_cagrs else None
    mean_oos = float(np.mean(oos_cagrs)) if oos_cagrs else None
    ratio = None
    if mean_is and mean_is > 0 and mean_oos is not None:
        ratio = mean_oos / mean_is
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


def plot_equity(baseline: RunResult, stress: RunResult, bh: RunResult, wf_eq: pd.Series, path: Path):
    fig, axes = plt.subplots(2, 1, figsize=(11, 8.4), sharex=False)
    def to100(s):
        return s / float(s.iloc[0]) * 100

    ax = axes[0]
    ax.plot(to100(bh.equity), label="Buy & hold SPY", color="#4a4a4a", linewidth=1.6)
    ax.plot(
        to100(baseline.equity),
        label=f"SMA {BASE_FAST}/{BASE_SLOW} (0.14%/side)",
        color="#1f6feb",
        linewidth=1.8,
    )
    ax.plot(
        to100(stress.equity),
        label=f"SMA {BASE_FAST}/{BASE_SLOW} stress (0.28%/side)",
        color="#1f6feb",
        linewidth=1.1,
        linestyle="--",
        alpha=0.8,
    )
    ax.set_title("Full sample from 2015 (index = 100 at first bar)")
    ax.set_ylabel("Index")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper left", frameon=False)

    ax2 = axes[1]
    # Fair OOS panel: rebase both WF and buy-and-hold to 100 at the first OOS date
    start = wf_eq.index[0]
    bh_oos = bh.equity.loc[bh.equity.index >= start]
    ax2.plot(to100(bh_oos), label="Buy & hold from first OOS date", color="#4a4a4a", linewidth=1.6)
    ax2.plot(
        to100(wf_eq),
        label="Walk-forward OOS (stitched, 0.14%/side)",
        color="#d9480f",
        linewidth=1.8,
    )
    ax2.set_title(f"Walk-forward out-of-sample only (index = 100 at {start.date()})")
    ax2.set_ylabel("Index")
    ax2.grid(True, alpha=0.3)
    ax2.legend(loc="upper left", frameon=False)
    ax2.text(
        0.99,
        0.02,
        f"Data through {baseline.end}. Research only, not investment advice.",
        transform=ax2.transAxes,
        ha="right",
        va="bottom",
        fontsize=8,
        color="#555",
    )
    fig.suptitle("SPY SMA crossover vs buy-and-hold", y=0.995, fontsize=13)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def run_evaluator(label: str, trades, win_rate, avg_win, avg_loss, mdd_abs, years, params, slippage, outdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    if not EVAL_SCRIPT.exists():
        return {"label": label, "skipped": "set EVALUATE_BACKTEST to evaluate_backtest.py"}
    # evaluator requires avg_loss as positive; if no losses, it may still run with 0?
    # If avg_loss is None (no losses), pass a tiny number? Better skip or pass 0 and see.
    if trades is None or win_rate is None or avg_win is None or avg_loss is None:
        return {"label": label, "error": "missing trade stats (not enough wins/losses to score)"}
    cmd = [
        sys.executable,
        str(EVAL_SCRIPT),
        "--total-trades",
        str(int(trades)),
        "--win-rate",
        str(win_rate),
        "--avg-win-pct",
        str(avg_win),
        "--avg-loss-pct",
        str(avg_loss),
        "--max-drawdown-pct",
        str(abs(mdd_abs)),
        "--years-tested",
        str(int(years)),
        "--num-parameters",
        str(int(params)),
        "--output-dir",
        str(outdir),
    ]
    if slippage:
        cmd.append("--slippage-tested")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    payload = {
        "label": label,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }
    # pick newest json in outdir
    jsons = sorted(outdir.glob("backtest_eval_*.json"), key=lambda p: p.stat().st_mtime)
    if jsons:
        payload["eval"] = json.loads(jsons[-1].read_text())
        payload["eval_json"] = str(jsons[-1])
        payload["eval_md"] = str(jsons[-1].with_suffix(".md"))
    return payload


def main() -> None:
    data = load_spy()
    test_end = str(data.index.max().date())
    ran_at = now_kst()
    grid = param_grid()
    print(f"Loaded {TICKER} {data.index[0].date()} → {data.index[-1].date()} ({len(data)} bars)")
    print(f"Test window {TEST_START} → {test_end}")
    print(f"Grid {len(grid)} pairs, baseline {BASE_FAST}/{BASE_SLOW}")

    baseline = simulate(data, BASE_FAST, BASE_SLOW, FEE_REALISTIC, TEST_START, test_end)
    stress = simulate(data, BASE_FAST, BASE_SLOW, FEE_STRESS, TEST_START, test_end)
    bh = buy_and_hold(data, FEE_REALISTIC, TEST_START, test_end)
    # also 50/200 and 20/50 for the grid narrative
    sma_50200 = simulate(data, 50, 200, FEE_REALISTIC, TEST_START, test_end)
    sma_2050 = simulate(data, 20, 50, FEE_REALISTIC, TEST_START, test_end)

    grid_rows = []
    for f, s in grid:
        r = simulate(data, f, s, FEE_REALISTIC, TEST_START, test_end)
        grid_rows.append(metrics_dict(r))
    grid_rows.sort(key=lambda d: (d["cagr_pct"] is not None, d["cagr_pct"] or -999), reverse=True)

    # plateau check: std of CAGR among neighbors of baseline
    cagrs = [d["cagr_pct"] for d in grid_rows if d["cagr_pct"] is not None]
    yearly = year_by_year(data, BASE_FAST, BASE_SLOW, FEE_REALISTIC, TEST_START, test_end)
    pos_years = sum(1 for y in yearly if y["strategy"]["total_return_pct"] > 0)

    print("Running walk-forward...")
    wf = walk_forward(data, FEE_REALISTIC, TEST_START, test_end)
    wf_eq = wf.pop("equity")
    trade_eval = wf.pop("trade_metrics_for_eval")

    png = ROOT / "spy_sma_equity_vs_buyhold.png"
    plot_equity(baseline, stress, bh, wf_eq, png)
    print(f"Wrote {png}")

    years_full = (pd.Timestamp(baseline.end) - pd.Timestamp(baseline.start)).days / 365.25
    years_oos = trade_eval["years"]

    # Evaluations: full-sample baseline with slippage flag, and combined WF OOS
    ev_base = run_evaluator(
        f"full-sample SMA {BASE_FAST}/{BASE_SLOW} realistic costs",
        baseline.num_trades,
        baseline.win_rate_pct,
        baseline.avg_win_pct,
        baseline.avg_loss_pct,
        abs(baseline.max_drawdown_pct),
        math.floor(years_full),  # 11 for 11.9y; skill years component uses int
        2,
        True,
        REPORT_DIR / "baseline",
    )
    ev_wf = run_evaluator(
        "walk-forward combined OOS",
        trade_eval["num_trades"],
        trade_eval["win_rate_pct"],
        trade_eval["avg_win_pct"],
        trade_eval["avg_loss_pct"],
        trade_eval["max_drawdown_pct"],
        math.floor(years_oos),
        2,
        True,
        REPORT_DIR / "walkforward_oos",
    )
    ev_50200 = run_evaluator(
        "full-sample SMA 50/200 (comparison only)",
        sma_50200.num_trades,
        sma_50200.win_rate_pct,
        sma_50200.avg_win_pct,
        sma_50200.avg_loss_pct,
        abs(sma_50200.max_drawdown_pct),
        math.floor(years_full),
        2,
        True,
        REPORT_DIR / "sma_50_200",
    )

    results = {
        "ran_at_kst": ran_at,
        "hypothesis": (
            "A long-only SMA crossover on SPY, fully invested when the fast SMA is "
            "above the slow SMA and in cash otherwise, beats buy-and-hold on a "
            "risk-adjusted basis after realistic costs by cutting bear-market damage."
        ),
        "why_this_strategy": (
            "Extends the earlier SPY SMA smoke test. SMA 50/200 and monthly dual "
            "momentum usually produce too few trades for the skill's 30-trade minimum. "
            "SMA 10/20 is the canonical backtesting.py example, uses two round-number "
            "parameters, and generates enough trades to score. 20/50 and 50/200 remain "
            "in the robustness grid."
        ),
        "rules": {
            "ticker": TICKER,
            "baseline": f"{BASE_FAST}/{BASE_SLOW}",
            "signal": "crossover of daily close SMAs",
            "fill": "next session open",
            "position": "100% long or 100% cash; no short, no stop, no target",
            "data": "yfinance auto_adjust=True",
            "test_window": f"{TEST_START} → {test_end}",
            "warmup_from": str(data.index[0].date()),
            "bars_in_test": int(((data.index >= TEST_START) & (data.index <= test_end)).sum()),
        },
        "costs": {
            "realistic_per_side": FEE_REALISTIC,
            "stress_per_side": FEE_STRESS,
            "note": "0.10% commission + 0.04% slippage (2x typical mega-cap 0.02%); stress is 2x that.",
        },
        "buy_and_hold": metrics_dict(bh),
        "baseline_realistic": metrics_dict(baseline, include_trades=False),
        "baseline_stress": metrics_dict(stress),
        "sma_20_50": metrics_dict(sma_2050),
        "sma_50_200": metrics_dict(sma_50200),
        "parameter_grid": grid_rows,
        "year_by_year": yearly,
        "positive_years": pos_years,
        "years_tested_count": len(yearly),
        "walk_forward": wf,
        "evaluations": {
            "baseline_full_sample": ev_base,
            "walkforward_oos": ev_wf,
            "sma_50_200": ev_50200,
        },
        "chart_png": str(png),
        "disclaimer": "Research / education only. Not investment advice.",
    }
    out = ROOT / "spy_sma_backtest_expert_results.json"
    out.write_text(json.dumps(results, indent=2, default=str) + "\n")

    def fmt(x, s=""):
        if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
            return "n/a"
        return f"{x:.2f}{s}" if isinstance(x, float) else str(x)

    print("=" * 78)
    print(f"SPY SMA {BASE_FAST}/{BASE_SLOW} backtest-expert run  |  {ran_at}")
    print(f"Window {baseline.start} → {baseline.end}")
    print("=" * 78)
    for label, r in [
        ("SMA 10/20 realistic", baseline),
        ("SMA 10/20 stress   ", stress),
        ("SMA 20/50 realistic", sma_2050),
        ("SMA 50/200 realistic", sma_50200),
        ("Buy & hold         ", bh),
    ]:
        print(
            f"{label}  CAGR {fmt(r.cagr_pct,'%'):>8}  MDD {fmt(r.max_drawdown_pct,'%'):>9}  "
            f"Sharpe {fmt(r.sharpe):>6}  Total {fmt(r.total_return_pct,'%'):>9}  "
            f"Trades {r.num_trades}  WR {fmt(r.win_rate_pct,'%')}"
        )
    print("\nGrid (top 8 by CAGR):")
    for d in grid_rows[:8]:
        print(
            f"  {d['fast']}/{d['slow']:>3}  CAGR {d['cagr_pct']:>6}%  MDD {d['max_drawdown_pct']:>7}%  "
            f"Sharpe {d['sharpe']}  Trades {d['num_trades']}"
        )
    print(
        f"\nWalk-forward: mean IS CAGR {wf['mean_is_cagr_pct']}%  "
        f"mean OOS CAGR {wf['mean_oos_cagr_pct']}%  "
        f"OOS/IS {wf['oos_over_is_ratio']}  below_half={wf['oos_below_half_is']}"
    )
    print("  Combined OOS:", wf["combined_oos"])
    print("  Chosen params by window:")
    for d in wf["windows"]:
        print(
            f"    IS {d['is_start']}..{d['is_end']} -> {d['chosen']}  "
            f"OOS {d['oos_start']}..{d['oos_end']}  "
            f"OOS CAGR {d['oos']['cagr_pct']}%  BH {d['oos_buy_and_hold_cagr_pct']}%"
        )
    print("\nEvaluator:")
    for ev in (ev_base, ev_wf, ev_50200):
        print(f"  {ev.get('label')}: {ev.get('stdout') or ev.get('stderr') or ev.get('error')}")
        if ev.get("eval"):
            e = ev["eval"]
            print(f"    decision={e.get('decision')} score={e.get('quality_score')} flags={e.get('blocking_reasons')}")
    print(f"\nWrote {out}")
    print(f"Chart {png}")


if __name__ == "__main__":
    main()
