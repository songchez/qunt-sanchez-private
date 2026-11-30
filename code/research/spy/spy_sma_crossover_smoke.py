#!/usr/bin/env python3
"""Smoke test: SMA 50/200 long-only crossover on SPY vs buy-and-hold.

Uses free Yahoo Finance data via yfinance. Runs the same idea in both
backtesting.py and vectorbt so we can confirm they install and execute.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf
from backtesting import Backtest, Strategy
from backtesting.lib import crossover
from backtesting.test import SMA

SEOUL = ZoneInfo("Asia/Seoul")
OUT_DIR = Path(__file__).resolve().parent
TICKER = "SPY"
START = "2015-01-01"
FAST = 50
SLOW = 200
CASH = 100_000.0
COMMISSION = 0.001  # 0.10% per side


def load_spy() -> pd.DataFrame:
    raw = yf.download(
        TICKER,
        start=START,
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    if raw is None or raw.empty:
        raise RuntimeError("yfinance returned no SPY data")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw = raw.rename(columns={c: str(c).title() for c in raw.columns})
    needed = ["Open", "High", "Low", "Close", "Volume"]
    missing = [c for c in needed if c not in raw.columns]
    if missing:
        raise RuntimeError(f"Missing columns {missing}; got {list(raw.columns)}")
    data = raw[needed].dropna().copy()
    data.index = pd.to_datetime(data.index)
    if data.index.tz is not None:
        data.index = data.index.tz_convert("America/New_York").tz_localize(None)
    return data


def calendar_cagr(final_equity: float, start_cash: float, first, last) -> float:
    years = (pd.Timestamp(last) - pd.Timestamp(first)).days / 365.25
    if years <= 0 or start_cash <= 0 or final_equity <= 0:
        return float("nan")
    return (final_equity / start_cash) ** (1 / years) - 1


def to_py(val):
    if val is None or (isinstance(val, float) and (np.isnan(val) or np.isinf(val))):
        return None
    if hasattr(val, "item"):
        try:
            val = val.item()
        except Exception:
            pass
    if isinstance(val, (np.floating,)):
        val = float(val)
    if isinstance(val, (np.integer,)):
        val = int(val)
    if isinstance(val, float) and (np.isnan(val) or np.isinf(val)):
        return None
    return val


class SmaCrossLongOnly(Strategy):
    n1 = FAST
    n2 = SLOW

    def init(self):
        self.sma_fast = self.I(SMA, self.data.Close, self.n1)
        self.sma_slow = self.I(SMA, self.data.Close, self.n2)

    def next(self):
        if crossover(self.sma_fast, self.sma_slow):
            if not self.position:
                self.buy()
        elif crossover(self.sma_slow, self.sma_fast):
            if self.position:
                self.position.close()


class BuyAndHold(Strategy):
    def init(self):
        pass

    def next(self):
        if not self.position:
            self.buy()


def run_backtesting_py(data: pd.DataFrame) -> dict:
    common = dict(
        data=data,
        cash=CASH,
        commission=COMMISSION,
        exclusive_orders=True,
        trade_on_close=True,
        finalize_trades=True,
    )

    def pack(stats) -> dict:
        final_eq = to_py(stats.get("Equity Final [$]"))
        first, last = stats.get("Start"), stats.get("End")
        trades = stats.get("_trades")
        n_trades = to_py(stats.get("# Trades"))
        first_trade = None
        last_trade = None
        if trades is not None and len(trades):
            if "EntryTime" in trades.columns:
                first_trade = str(pd.Timestamp(trades["EntryTime"].iloc[0]).date())
            if "ExitTime" in trades.columns:
                last_trade = str(pd.Timestamp(trades["ExitTime"].iloc[-1]).date())
        return {
            "cagr_calendar_pct": to_py(calendar_cagr(final_eq, CASH, first, last) * 100),
            "cagr_engine_pct": to_py(stats.get("CAGR [%]")),
            "ann_return_engine_pct": to_py(stats.get("Return (Ann.) [%]")),
            "max_drawdown_pct": to_py(stats.get("Max. Drawdown [%]")),
            "sharpe": to_py(stats.get("Sharpe Ratio")),
            "total_return_pct": to_py(stats.get("Return [%]")),
            "num_trades": n_trades,
            "win_rate_pct": to_py(stats.get("Win Rate [%]")),
            "exposure_pct": to_py(stats.get("Exposure Time [%]")),
            "equity_final": final_eq,
            "first_trade": first_trade,
            "last_trade_exit": last_trade,
        }

    stats_strat = Backtest(strategy=SmaCrossLongOnly, **common).run()
    stats_bh = Backtest(strategy=BuyAndHold, **common).run()
    return {
        "engine": "backtesting.py",
        "version": __import__("backtesting").__version__,
        "strategy": pack(stats_strat),
        "buy_and_hold": pack(stats_bh),
        "engine_builtin_buy_hold_return_pct": to_py(stats_strat.get("Buy & Hold Return [%]")),
    }


def run_vectorbt(data: pd.DataFrame) -> dict:
    import vectorbt as vbt

    close = data["Close"]
    fast = vbt.MA.run(close, FAST)
    slow = vbt.MA.run(close, SLOW)
    entries = fast.ma_crossed_above(slow)
    exits = fast.ma_crossed_below(slow)

    # year_freq=252 aligns annualization with equity trading days
    pf = vbt.Portfolio.from_signals(
        close,
        entries=entries,
        exits=exits,
        init_cash=CASH,
        fees=COMMISSION,
        freq="1D",
    )
    bh = vbt.Portfolio.from_holding(close, init_cash=CASH, fees=COMMISSION, freq="1D")

    def pack(portfolio) -> dict:
        final_eq = to_py(float(portfolio.final_value()))
        first, last = close.index[0], close.index[-1]
        try:
            n_trades = int(portfolio.trades.count())
        except Exception:
            n_trades = int(len(portfolio.trades.records))
        first_trade = last_trade = None
        try:
            rec = portfolio.trades.records_readable
            if rec is not None and len(rec):
                for col in rec.columns:
                    cl = col.lower()
                    if first_trade is None and "entry" in cl and "time" in cl or cl.endswith("entry timestamp"):
                        first_trade = str(pd.Timestamp(rec[col].iloc[0]).date())
                    if "exit" in cl and "time" in cl:
                        last_trade = str(pd.Timestamp(rec[col].iloc[-1]).date())
                if first_trade is None:
                    first_trade = str(rec.iloc[0].to_dict())
        except Exception as exc:
            first_trade = f"unreadable: {exc}"
        return {
            "cagr_calendar_pct": to_py(calendar_cagr(final_eq, CASH, first, last) * 100),
            "cagr_engine_pct": to_py(portfolio.annualized_return(year_freq="252 days") * 100),
            "max_drawdown_pct": to_py(portfolio.max_drawdown() * 100),
            "sharpe": to_py(portfolio.sharpe_ratio(year_freq="252 days")),
            "total_return_pct": to_py(portfolio.total_return() * 100),
            "num_trades": n_trades,
            "equity_final": final_eq,
            "first_trade": first_trade,
            "last_trade_exit": last_trade,
        }

    return {
        "engine": "vectorbt",
        "version": vbt.__version__,
        "strategy": pack(pf),
        "buy_and_hold": pack(bh),
    }


def fmt(x, digits=2, suffix=""):
    if x is None:
        return "n/a"
    if isinstance(x, str):
        return x
    if isinstance(x, float) and (np.isnan(x) or np.isinf(x)):
        return "n/a"
    return f"{x:.{digits}f}{suffix}"


def main() -> None:
    ran_at = datetime.now(SEOUL)
    data = load_spy()
    first, last = data.index[0], data.index[-1]
    years = (last - first).days / 365.25

    results = {
        "ran_at_kst": ran_at.strftime("%Y-%m-%d %H:%M KST (Asia/Seoul)"),
        "ticker": TICKER,
        "strategy": f"SMA {FAST}/{SLOW} long-only crossover (cash when death cross)",
        "start_requested": START,
        "first_bar": str(first.date()),
        "last_bar": str(last.date()),
        "bars": int(len(data)),
        "years": round(years, 3),
        "cash": CASH,
        "commission_per_side": COMMISSION,
        "data_source": "yfinance (Yahoo Finance, auto_adjust=True)",
        "notes": (
            "Long-only: buy on 50-day SMA crossing above 200-day SMA; "
            "exit to cash on the opposite cross. Not investment advice. "
            "Costs are a simple 0.10% commission; no slippage model. "
            "cagr_calendar_pct is (final/start_cash)^(365.25/days)-1 so both engines are comparable. "
            "vectorbt engine CAGR/Sharpe use year_freq=252 trading days. "
            "backtesting.py Max. Drawdown and vectorbt max_drawdown are negative percentages."
        ),
    }

    errors = {}
    try:
        results["backtesting_py"] = run_backtesting_py(data)
    except Exception as exc:
        errors["backtesting_py"] = repr(exc)
    try:
        results["vectorbt"] = run_vectorbt(data)
    except Exception as exc:
        errors["vectorbt"] = repr(exc)
    if errors:
        results["errors"] = errors

    out_json = OUT_DIR / "spy_sma_crossover_results.json"
    out_json.write_text(json.dumps(results, indent=2, default=str) + "\n")

    print("=" * 78)
    print(f"SPY SMA {FAST}/{SLOW} long-only smoke test")
    print(f"Ran: {results['ran_at_kst']}")
    print(f"Data: {results['first_bar']} → {results['last_bar']}  ({results['bars']} bars, {results['years']} years)")
    print(f"Commission: {COMMISSION:.3%} per side | Start cash: ${CASH:,.0f}")
    print("=" * 78)
    for key in ("backtesting_py", "vectorbt"):
        block = results.get(key)
        if not block:
            print(f"\n{key}: FAILED — {errors.get(key)}")
            continue
        print(f"\n{block['engine']} {block['version']}")
        for label in ("strategy", "buy_and_hold"):
            m = block[label]
            print(
                f"  {label:14}  calCAGR {fmt(m.get('cagr_calendar_pct'), 2, '%'):>8}  "
                f"engCAGR {fmt(m.get('cagr_engine_pct'), 2, '%'):>8}  "
                f"MaxDD {fmt(m.get('max_drawdown_pct'), 2, '%'):>9}  "
                f"Sharpe {fmt(m.get('sharpe'), 2):>6}  "
                f"Total {fmt(m.get('total_return_pct'), 2, '%'):>9}  "
                f"Trades {m.get('num_trades')}  "
                f"eq ${fmt(m.get('equity_final'), 0)}"
            )
            if m.get("first_trade"):
                print(f"                 first trade {m.get('first_trade')}  last exit {m.get('last_trade_exit')}")
    print(f"\nWrote {out_json}")


if __name__ == "__main__":
    main()
