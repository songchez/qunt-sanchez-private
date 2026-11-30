#!/usr/bin/env python3
"""Shared data, costs, metrics, circuit breaker, and benchmarks.

Cost convention matches the SPY SMA backtest in code/research/spy/:
  realistic 0.14% per side (0.10% commission + 0.04% slippage),
  stress 0.28% per side (2x), as requested by backtest-expert.
Fills are the next session open unless a rule says otherwise.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

SEOUL = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parents[1]  # strategy_research/
QUANT = ROOT.parent
CACHE = ROOT / "data" / "ohlcv.pkl"
RESULTS = ROOT / "results"
CHARTS = ROOT / "charts"
CASH0 = 100_000.0
FEE_REALISTIC = 0.0014
FEE_STRESS = 0.0028
DATA_START = "1998-01-01"

# Circuit breaker defaults from
# skills/drawdown-circuit-breaker/references/circuit_breaker_framework.md
CB_DAILY = 0.02
CB_WEEKLY = 0.05
CB_MONTHLY = 0.08


def now_kst() -> str:
    return datetime.now(SEOUL).strftime("%Y-%m-%d %H:%M KST (Asia/Seoul)")


def calendar_cagr(final: float, start: float, first, last) -> float:
    days = (pd.Timestamp(last) - pd.Timestamp(first)).days
    years = days / 365.25
    if years <= 0 or start <= 0 or final <= 0:
        return float("nan")
    return (final / start) ** (1 / years) - 1


def max_drawdown(equity: pd.Series) -> float:
    if equity is None or equity.empty:
        return float("nan")
    peak = equity.cummax()
    dd = equity / peak - 1.0
    return float(dd.min())


def sharpe_252(equity: pd.Series) -> float:
    rets = equity.pct_change().dropna()
    if rets.empty or float(rets.std(ddof=1) or 0) == 0:
        return float("nan")
    return float(np.sqrt(252) * rets.mean() / rets.std(ddof=1))


def calmar(cagr: float, mdd: float) -> float:
    # mdd is negative
    if mdd is None or not math.isfinite(mdd) or mdd >= 0 or not math.isfinite(cagr):
        return float("nan")
    return float(cagr / abs(mdd))


TICKERS = {
    "bench": ["SPY", "QQQ", "IWM", "TQQQ", "IEF", "BIL", "AGG"],
    "sectors": ["XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU"],
    "pairs": ["KO", "PEP", "XOM", "CVX", "V", "MA", "HD", "LOW"],
    "div_etf": ["VIG", "SCHD", "NOBL", "VYM"],
    # Fixed start-date-oriented US large-cap list (public by ~2005 except as noted).
    # Includes later underperformers (GE, INTC, T, WBA) to reduce, not eliminate,
    # survivorship bias. Delisted names are not available on free yfinance.
    "stocks": [
        "AAPL", "MSFT", "INTC", "CSCO", "IBM", "ORCL", "QCOM", "TXN", "ADBE", "AMZN",
        "JPM", "BAC", "C", "WFC", "AXP", "GS", "MS",
        "JNJ", "PFE", "MRK", "ABT", "AMGN", "UNH", "LLY", "BMY",
        "KO", "PEP", "PG", "WMT", "HD", "MCD", "NKE", "SBUX", "TGT", "COST", "DIS", "LOW",
        "XOM", "CVX", "COP", "SLB",
        "CAT", "GE", "MMM", "HON", "UPS", "BA", "UNP",
        "T", "VZ",
        "NEE", "DUK", "SO",
        "CL", "EMR", "ITW", "BDX", "GPC", "ADM", "MO", "KMB", "SYY", "ED",
        "WBA", "F", "GM",
        "GOOG",
    ],
}

# Sector map for 30% / 25% caps (GICS-like, frozen).
SECTOR = {
    "AAPL": "XLK", "MSFT": "XLK", "INTC": "XLK", "CSCO": "XLK", "IBM": "XLK",
    "ORCL": "XLK", "QCOM": "XLK", "TXN": "XLK", "ADBE": "XLK", "AMZN": "XLY",
    "GOOG": "XLK",
    "JPM": "XLF", "BAC": "XLF", "C": "XLF", "WFC": "XLF", "AXP": "XLF",
    "GS": "XLF", "MS": "XLF",
    "JNJ": "XLV", "PFE": "XLV", "MRK": "XLV", "ABT": "XLV", "AMGN": "XLV",
    "UNH": "XLV", "LLY": "XLV", "BMY": "XLV", "BDX": "XLV",
    "KO": "XLP", "PEP": "XLP", "PG": "XLP", "WMT": "XLP", "MCD": "XLY",
    "NKE": "XLY", "SBUX": "XLY", "TGT": "XLY", "COST": "XLY", "DIS": "XLY",
    "HD": "XLY", "LOW": "XLY", "CL": "XLP", "KMB": "XLP", "MO": "XLP",
    "ADM": "XLP", "SYY": "XLP",
    "XOM": "XLE", "CVX": "XLE", "COP": "XLE", "SLB": "XLE",
    "CAT": "XLI", "GE": "XLI", "MMM": "XLI", "HON": "XLI", "UPS": "XLI",
    "BA": "XLI", "UNP": "XLI", "EMR": "XLI", "ITW": "XLI", "GPC": "XLI", "F": "XLY",
    "GM": "XLY",
    "T": "XLC", "VZ": "XLC",
    "NEE": "XLU", "DUK": "XLU", "SO": "XLU", "ED": "XLU",
    "WBA": "XLS",  # staples/healthcare mix; treat as XLP
}

# WBA as staples
SECTOR["WBA"] = "XLP"


def all_tickers() -> list[str]:
    seen = []
    for group in TICKERS.values():
        for t in group:
            if t not in seen:
                seen.append(t)
    return seen


def _normalize_yf(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    if isinstance(df.columns, pd.MultiIndex):
        # yfinance multi-ticker or single with 2 levels
        try:
            if ticker in df.columns.get_level_values(0):
                df = df[ticker]
            elif ticker in df.columns.get_level_values(-1):
                df = df.xs(ticker, axis=1, level=-1)
            else:
                df.columns = df.columns.get_level_values(0)
        except Exception:
            df.columns = df.columns.get_level_values(0)
    df = df.rename(columns={c: str(c).title() for c in df.columns})
    cols = [c for c in ["Open", "High", "Low", "Close", "Volume"] if c in df.columns]
    if len(cols) < 5:
        return pd.DataFrame()
    df = df[cols].dropna(how="any")
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        df.index = df.index.tz_convert("America/New_York").tz_localize(None)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df["Ticker"] = ticker
    return df


def download_ohlcv(tickers: list[str] | None = None, start: str = DATA_START,
                   force: bool = False) -> dict[str, pd.DataFrame]:
    tickers = tickers or all_tickers()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    store: dict[str, pd.DataFrame] = {}
    if CACHE.exists() and not force:
        store = pd.read_pickle(CACHE)
        if not isinstance(store, dict):
            store = {}
    missing = [t for t in tickers if t not in store or store[t] is None or store[t].empty]
    if missing:
        # batch download
        raw = yf.download(
            missing,
            start=start,
            auto_adjust=True,
            progress=False,
            threads=True,
            group_by="ticker",
        )
        if len(missing) == 1:
            store[missing[0]] = _normalize_yf(raw, missing[0])
        else:
            for t in missing:
                try:
                    if isinstance(raw.columns, pd.MultiIndex) and t in raw.columns.get_level_values(0):
                        piece = raw[t]
                    else:
                        piece = raw
                    store[t] = _normalize_yf(piece, t)
                except Exception:
                    # fallback single
                    one = yf.download(t, start=start, auto_adjust=True, progress=False, threads=False)
                    store[t] = _normalize_yf(one, t)
        # retry empties one-by-one
        for t in missing:
            if t not in store or store[t].empty:
                one = yf.download(t, start=start, auto_adjust=True, progress=False, threads=False)
                store[t] = _normalize_yf(one, t)
        pd.to_pickle(store, CACHE)
    return {t: store[t] for t in tickers if t in store and store[t] is not None and not store[t].empty}


def load_ticker(store: dict[str, pd.DataFrame], ticker: str) -> pd.DataFrame:
    df = store[ticker][["Open", "High", "Low", "Close", "Volume"]].copy()
    return df


def aligned_closes(store: dict[str, pd.DataFrame], tickers: list[str]) -> pd.DataFrame:
    frames = []
    for t in tickers:
        if t in store and not store[t].empty:
            s = store[t]["Close"].rename(t)
            frames.append(s)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, axis=1).sort_index()


def aligned_ohlc(store: dict[str, pd.DataFrame], ticker: str, index: pd.DatetimeIndex) -> pd.DataFrame:
    df = load_ticker(store, ticker).reindex(index)
    return df


@dataclass
class Trade:
    ticker: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    ret_pct: float
    reason: str = ""
    size: float = 0.0


@dataclass
class Metrics:
    name: str
    start: str
    end: str
    fee: float
    equity_final: float
    total_return_pct: float
    cagr_pct: float
    max_drawdown_pct: float
    sharpe: float
    calmar: float
    num_trades: int
    win_rate_pct: float | None
    avg_win_pct: float | None
    avg_loss_pct: float | None
    exposure_pct: float | None
    cash0: float = CASH0
    notes: str = ""
    extra: dict = field(default_factory=dict)

    def as_row(self) -> dict:
        d = {
            "name": self.name,
            "start": self.start,
            "end": self.end,
            "fee": self.fee,
            "equity_final": round(self.equity_final, 2),
            "total_return_pct": round(self.total_return_pct, 2),
            "cagr_pct": None if not math.isfinite(self.cagr_pct) else round(self.cagr_pct, 2),
            "max_drawdown_pct": None if not math.isfinite(self.max_drawdown_pct) else round(self.max_drawdown_pct, 2),
            "sharpe": None if not math.isfinite(self.sharpe) else round(self.sharpe, 2),
            "calmar": None if not math.isfinite(self.calmar) else round(self.calmar, 2),
            "num_trades": self.num_trades,
            "win_rate_pct": None if self.win_rate_pct is None or not math.isfinite(self.win_rate_pct) else round(self.win_rate_pct, 2),
            "avg_win_pct": None if self.avg_win_pct is None or not math.isfinite(self.avg_win_pct) else round(self.avg_win_pct, 2),
            "avg_loss_pct": None if self.avg_loss_pct is None or not math.isfinite(self.avg_loss_pct) else round(self.avg_loss_pct, 2),
            "exposure_pct": None if self.exposure_pct is None or not math.isfinite(self.exposure_pct) else round(self.exposure_pct, 2),
            "notes": self.notes,
        }
        if self.extra:
            d.update(self.extra)
        return d


def metrics_from_equity(
    name: str,
    equity: pd.Series,
    fee: float,
    trades: list[Trade] | None = None,
    cash0: float = CASH0,
    exposure: pd.Series | None = None,
    notes: str = "",
    extra: dict | None = None,
) -> Metrics:
    equity = equity.dropna()
    if equity.empty:
        raise ValueError(f"empty equity for {name}")
    start, end = equity.index[0], equity.index[-1]
    final = float(equity.iloc[-1])
    cagr = calendar_cagr(final, cash0, start, end)
    mdd = max_drawdown(equity)
    sh = sharpe_252(equity)
    trades = trades or []
    wins = [t.ret_pct for t in trades if t.ret_pct > 0]
    losses = [t.ret_pct for t in trades if t.ret_pct <= 0]
    n = len(trades)
    win_rate = (100.0 * len(wins) / n) if n else None
    avg_win = (float(np.mean(wins)) if wins else None)
    # evaluator expects average loss as a positive number
    avg_loss = (float(abs(np.mean(losses))) if losses else None)
    exp = None
    if exposure is not None and not exposure.empty:
        exp = float(exposure.reindex(equity.index).fillna(0).mean() * 100)
    return Metrics(
        name=name,
        start=str(pd.Timestamp(start).date()),
        end=str(pd.Timestamp(end).date()),
        fee=fee,
        equity_final=final,
        total_return_pct=(final / cash0 - 1) * 100,
        cagr_pct=cagr * 100 if math.isfinite(cagr) else float("nan"),
        max_drawdown_pct=mdd * 100 if math.isfinite(mdd) else float("nan"),
        sharpe=sh,
        calmar=calmar(cagr, mdd),
        num_trades=n,
        win_rate_pct=win_rate,
        avg_win_pct=avg_win,
        avg_loss_pct=avg_loss,
        exposure_pct=exp,
        cash0=cash0,
        notes=notes,
        extra=extra or {},
    )


def buy_and_hold(
    store: dict[str, pd.DataFrame],
    ticker: str,
    fee: float,
    start: str,
    end: str,
    cash0: float = CASH0,
    name: str | None = None,
) -> tuple[Metrics, pd.Series]:
    df = load_ticker(store, ticker)
    idx = df.loc[start:end].index
    if len(idx) < 2:
        raise RuntimeError(f"no data for {ticker} {start} {end}")
    # buy at first open, sell mark at last close (still charge entry fee)
    o0 = float(df.loc[idx[0], "Open"])
    shares = (cash0 * (1 - fee)) / o0
    eq = shares * df.loc[idx, "Close"]
    eq.iloc[0] = cash0  # mark start before open fill: use cash0 then immediately invested
    # more accurate: first day close already invested after paying fee at open
    eq = shares * df.loc[idx, "Close"]
    trades = [Trade(ticker, str(idx[0].date()), str(idx[-1].date()), o0, float(df.loc[idx[-1], "Close"]),
                    (float(df.loc[idx[-1], "Close"]) / o0 * (1 - fee) - 1) * 100, "buy_and_hold_mark")]
    # apply exit fee only if we were realizing; for a living B&H comparison we do NOT charge an exit fee on the terminal mark
    # so adjust last ret conceptually; trade list is informational (1 open position).
    m = metrics_from_equity(name or f"B&H {ticker}", eq, fee, trades=[], cash0=cash0,
                            exposure=pd.Series(1.0, index=eq.index),
                            notes=f"Long {ticker} from first open, entry fee {fee:.2%} included, no terminal exit fee.")
    return m, eq


def sixty_forty(
    store: dict[str, pd.DataFrame],
    fee: float,
    start: str,
    end: str,
    cash0: float = CASH0,
    equity_t="SPY",
    bond_t="IEF",
) -> tuple[Metrics, pd.Series]:
    """Monthly rebalanced 60/40. Allocates/rebalances at the first session open of each month."""
    e = load_ticker(store, equity_t)
    b = load_ticker(store, bond_t)
    idx = e.index.intersection(b.index)
    idx = idx[(idx >= pd.Timestamp(start)) & (idx <= pd.Timestamp(end))]
    if len(idx) < 30:
        raise RuntimeError("60/40 history too short")
    month = pd.Series(idx.month + idx.year * 12, index=idx)
    rebal_signal = month.shift(1) != month
    rebal_signal.iloc[0] = True

    cash, sh_e, sh_b = cash0, 0.0, 0.0
    eq = np.zeros(len(idx))
    allocate_today = True
    n_rebal = 0
    for i, dt in enumerate(idx):
        pe, pb = float(e.loc[dt, "Open"]), float(b.loc[dt, "Open"])
        ce, cb = float(e.loc[dt, "Close"]), float(b.loc[dt, "Close"])
        if allocate_today:
            total = cash + sh_e * pe + sh_b * pb
            if sh_e == 0 and sh_b == 0:
                total2 = total * (1 - fee)
                sh_e = (0.60 * total2) / pe
                sh_b = (0.40 * total2) / pb
                cash = 0.0
            else:
                te, tb = 0.60 * total, 0.40 * total
                de = te - sh_e * pe
                db = tb - sh_b * pb
                fee_paid = (abs(de) + abs(db)) * fee
                total2 = total - fee_paid
                sh_e = (0.60 * total2) / pe
                sh_b = (0.40 * total2) / pb
                cash = 0.0
            n_rebal += 1
            allocate_today = False
        eq[i] = cash + sh_e * ce + sh_b * cb
        if i + 1 < len(idx) and bool(rebal_signal.iloc[i + 1]):
            allocate_today = True
    ser = pd.Series(eq, index=idx)
    m = metrics_from_equity(
        "60/40 SPY/IEF monthly",
        ser, fee, trades=[], cash0=cash0,
        exposure=pd.Series(0.60, index=ser.index),
        notes=f"60% {equity_t} / 40% {bond_t}, rebalance first session of each month at open, {n_rebal} rebalances.",
        extra={"rebalances": n_rebal},
    )
    return m, ser



class CircuitBreaker:
    """MTM proxy of drawdown-circuit-breaker defaults.

    Source: skills/drawdown-circuit-breaker/references/circuit_breaker_framework.md
    Applied on mark-to-market equity returns (not a closed-trade ledger), because
    these strategies often stay invested. Halts *new entries / exposure increases*
    only; reductions are always allowed.
    """

    def __init__(self, daily=CB_DAILY, weekly=CB_WEEKLY, monthly=CB_MONTHLY):
        self.daily = daily
        self.weekly = weekly
        self.monthly = monthly

    def halted_new_entries(self, equity: pd.Series, dt) -> tuple[bool, str]:
        """Call with equity up through the previous close (causal)."""
        if equity is None or len(equity) < 2:
            return False, ""
        eq = equity[equity.index <= pd.Timestamp(dt)]
        if len(eq) < 2:
            return False, ""
        last = eq.index[-1]
        # daily: previous session return
        r = float(eq.iloc[-1] / eq.iloc[-2] - 1)
        reasons = []
        if r <= -self.daily:
            reasons.append(f"daily {r:.2%}")
        # week-to-date: Monday of last date through last
        week_start = last - pd.Timedelta(days=int(last.weekday()))
        week = eq[eq.index >= week_start]
        if len(week) >= 2:
            wr = float(week.iloc[-1] / week.iloc[0] - 1)
            # WTD from Monday start value: use first value on/after Monday
            if wr <= -self.weekly:
                reasons.append(f"weekly {wr:.2%}")
        month_start = pd.Timestamp(last.year, last.month, 1)
        month = eq[eq.index >= month_start]
        if len(month) >= 2:
            mr = float(month.iloc[-1] / month.iloc[0] - 1)
            if mr <= -self.monthly:
                reasons.append(f"monthly {mr:.2%}")
        if reasons:
            return True, "+".join(reasons)
        return False, ""


def first_valid_intersection(store: dict[str, pd.DataFrame], tickers: list[str],
                             start: str | None = None, end: str | None = None) -> pd.DatetimeIndex:
    idx = None
    for t in tickers:
        if t not in store or store[t].empty:
            raise RuntimeError(f"missing {t}")
        ix = store[t].index
        idx = ix if idx is None else idx.intersection(ix)
    idx = idx.sort_values()
    if start:
        idx = idx[idx >= pd.Timestamp(start)]
    if end:
        idx = idx[idx <= pd.Timestamp(end)]
    return idx


def xirr(cashflows: list[tuple[pd.Timestamp, float]]) -> float:
    """Annualized IRR from dated cashflows (negative = outflow)."""
    if len(cashflows) < 2:
        return float("nan")
    t0 = cashflows[0][0]
    times = np.array([(t - t0).days / 365.25 for t, _ in cashflows], dtype=float)
    amts = np.array([a for _, a in cashflows], dtype=float)
    # Newton
    r = 0.1
    for _ in range(100):
        d = 1.0 + r
        if d <= 0:
            r = 0.01
            continue
        npv = float(np.sum(amts / d ** times))
        dnpv = float(np.sum(-times * amts / d ** (times + 1)))
        if abs(dnpv) < 1e-12:
            break
        r2 = r - npv / dnpv
        if abs(r2 - r) < 1e-8:
            r = r2
            break
        r = r2
    if r <= -0.99:
        return float("nan")
    return float(r)


def twr_from_unitized(nav: pd.Series) -> pd.Series:
    """Already unitized NAV series (contributions don't change NAV)."""
    return nav


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str, ensure_ascii=False) + "\n")


def evaluate_skill(metrics: Metrics) -> dict:
    """Call backtest-expert evaluate_backtest.evaluate if possible."""
    import sys, os
    ev_file = os.environ.get("EVALUATE_BACKTEST")
    ev = Path(ev_file).resolve().parent if ev_file else Path()
    if ev_file and ev.exists() and str(ev) not in sys.path:
        sys.path.insert(0, str(ev))
    try:
        import evaluate_backtest as eb
        years = (pd.Timestamp(metrics.end) - pd.Timestamp(metrics.start)).days / 365.25
        # evaluate() wants win_rate on a 0-100 scale and has no sharpe argument
        if not metrics.num_trades:
            return {"decision": "NOT_EVALUABLE", "reason": "no_trades"}
        wr = float(metrics.win_rate_pct or 0)
        avg_w = float(metrics.avg_win_pct or 0)
        avg_l = float(metrics.avg_loss_pct or 0)
        mdd = abs(metrics.max_drawdown_pct) if metrics.max_drawdown_pct == metrics.max_drawdown_pct else 0
        result = eb.evaluate(
            total_trades=int(metrics.num_trades),
            win_rate=wr,
            avg_win_pct=avg_w,
            avg_loss_pct=avg_l,
            max_drawdown_pct=float(mdd),
            years_tested=float(years),
            num_parameters=int((metrics.extra or {}).get("num_parameters", 2)),
            slippage_tested=True,
        )
        return result if isinstance(result, dict) else {"raw": str(result)}
    except Exception as e:
        return {"error": str(e)}
