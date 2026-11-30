#!/usr/bin/env python3
"""Dividend-growth accumulation — FREE PROXY (not the FMP/FINVIZ screener).

The pack skill `dividend-growth-pullback-screener` requires FMP (12%+ dividend
CAGR, 1.5%+ yield, RSI <= 40). We cannot run that screener without a paid key.
This script is a *proxy* using yfinance dividend history + prices.

Sources used:
  skills/dividend-growth-pullback-screener/SKILL.md
    (RSI <= 40 entry, 12%+ div CAGR, 1.5%+ yield — applied to free data)
  skills/kanchi-dividend-sop/references/default-thresholds.md
    (max position at cost <= 8%, max sector <= 25%)
  skills/kanchi-dividend-sop/SKILL.md
    (split orders 40/30/30; sell/exit on dividend cut is a standard Kanchi
     pre-order blocker / safety rule — we liquidate on a detected cut)
  skills/drawdown-circuit-breaker (halts *new* entries only)

Proxy construction (labeled in outputs):
  * Fixed start-date list of widely cited Dividend-Aristocrat-style names
    that have yfinance history on 2003-01-02 (includes later cutters GE, T).
    WBA is unavailable (delisted). Delisted aristocrats are missing — bias
    reduced vs picking today's list, not eliminated.
  * 5-year dividend CAGR from yfinance split-adjusted dividend sums by
    calendar year. Cut = TTM regular dividends down >= 10% vs TTM 252 sessions ago.
  * RSI(14) on split-adjusted close (Wilder).
  * Prices are split-adjusted only (auto_adjust=False + split factor). Dividends
    are credited to cash and may be reinvested when the breaker is off.
    This is separate from the main OHLCV cache (which is auto-adjusted).
  * Comparison sleeves: VIG / SCHD / NOBL (and SPY, 60/40) also with the
    same monthly DCA and as lump-sum buy-and-hold.

Modes:
  lump: $100k at start, no contributions (CAGR comparable to other strategies).
  dca:  $0 start + $1,000 on the first session of each month (report XIRR + TWR).

Added rule (not in the skill, labeled): residual uninvested cash earns 0%.
No tight price stop — the skill is a long-term accumulator; we only sell on
a dividend cut. Circuit breaker still blocks new buys / new DCA deployments.
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (
    CASH0, FEE_REALISTIC, FEE_STRESS, SECTOR, CircuitBreaker, Trade,
    metrics_from_equity, calendar_cagr, max_drawdown, sharpe_252, calmar,
    xirr, now_kst, save_json, evaluate_skill, RESULTS, ROOT, SEOUL,
)

DIV_CACHE = ROOT / "data" / "div_raw.pkl"
START, END = "2003-01-02", "2026-11-27"
MID, OOS = "2015-12-31", "2016-01-04"
DCA_AMT = 1000.0
RSI_N = 14
RSI_MAX = 40.0
CAGR_MIN = 0.12
YIELD_MIN = 0.015
NAME_CAP = 0.08
SEC_CAP = 0.25
CUT_DROP = 0.10
TRANCHE = (0.40, 0.30, 0.30)
TRANCHE_GAP = 21  # sessions

# Aristocrat-style names intended to have been public dividend growers by 2003.
# Includes later cutters (GE, T) so the list is not only today's survivors.
ARISTOCRAT_STYLE = [
    "JNJ", "PG", "KO", "PEP", "MCD", "WMT", "ABT", "MMM", "CL", "EMR",
    "ITW", "GPC", "ADM", "KMB", "ED", "SYY", "TGT", "BDX", "XOM", "CVX",
    "MO", "T", "VZ", "GE", "HON", "CAT", "IBM", "LOW", "HD", "DUK",
    "SO", "NEE", "BA", "UNP", "EMR",
]
BENCH = ["SPY", "IEF", "VIG", "SCHD", "NOBL"]


def _tznaive(idx):
    idx = pd.to_datetime(idx)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert("America/New_York").tz_localize(None)
    return idx


def split_adjust(ohlc: pd.DataFrame, splits: pd.Series) -> pd.DataFrame:
    out = ohlc.copy()
    factor = pd.Series(1.0, index=out.index)
    if splits is not None and len(splits):
        for dt, r in splits.items():
            dt = pd.Timestamp(dt)
            if dt.tz is not None:
                dt = dt.tz_convert("America/New_York").tz_localize(None)
            r = float(r)
            if r <= 0:
                continue
            factor.loc[factor.index < dt] *= (1.0 / r)
    for c in ["Open", "High", "Low", "Close"]:
        if c in out.columns:
            out[c] = out[c].astype(float) * factor
    if "Volume" in out.columns:
        out["Volume"] = out["Volume"].astype(float) / factor.replace(0, np.nan)
    return out


def load_raw(tickers: list[str], force=False) -> dict:
    DIV_CACHE.parent.mkdir(parents=True, exist_ok=True)
    store = {}
    if DIV_CACHE.exists() and not force:
        store = pd.read_pickle(DIV_CACHE)
        if not isinstance(store, dict):
            store = {}
    missing = [t for t in tickers if t not in store or not store[t].get("ohlc") is not None
               or (isinstance(store.get(t), dict) and (store[t].get("ohlc") is None or store[t]["ohlc"].empty))]
    # simpler missing check
    missing = []
    for t in tickers:
        rec = store.get(t)
        if not rec or rec.get("ohlc") is None or rec["ohlc"].empty:
            missing.append(t)
    for t in missing:
        tk = yf.Ticker(t)
        hist = tk.history(start="1998-01-01", end="2026-11-29", auto_adjust=False, actions=True)
        if hist is None or hist.empty:
            store[t] = {"ohlc": pd.DataFrame(), "div": pd.Series(dtype=float), "splits": pd.Series(dtype=float)}
            print("empty", t)
            continue
        hist.index = _tznaive(hist.index)
        cols = {c: str(c).title() for c in hist.columns}
        hist = hist.rename(columns=cols)
        ohlc = hist[[c for c in ["Open", "High", "Low", "Close", "Volume"] if c in hist.columns]].copy()
        splits = hist["Stock Splits"] if "Stock Splits" in hist.columns else pd.Series(dtype=float)
        splits = splits[splits.fillna(0) > 0]
        divs = hist["Dividends"] if "Dividends" in hist.columns else pd.Series(dtype=float)
        divs = divs[divs.fillna(0) > 0]
        # yfinance Dividends column is typically already split-adjusted when requested
        # via history(); we still split-adjust OHLC only.
        ohlc = split_adjust(ohlc, splits)
        store[t] = {"ohlc": ohlc, "div": divs.astype(float), "splits": splits.astype(float)}
        print("loaded", t, "bars", len(ohlc), "divs", len(divs))
    pd.to_pickle(store, DIV_CACHE)
    return store


def rsi_wilder(close: pd.Series, n=RSI_N) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0)
    dn = (-d).clip(lower=0)
    au = up.ewm(alpha=1 / n, adjust=False).mean()
    ad = dn.ewm(alpha=1 / n, adjust=False).mean()
    rs = au / ad.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def ttm_div(div: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    if div is None or len(div) == 0:
        return pd.Series(0.0, index=idx)
    s = div.copy()
    s.index = _tznaive(s.index)
    s = s.groupby(s.index.normalize()).sum().sort_index()
    # daily step, rolling 365-day sum
    daily = s.reindex(idx, fill_value=0.0)
    # use time-based window
    return daily.rolling("365D").sum()


def yearly_div_cagr(div: pd.Series, asof: pd.Timestamp, years=5) -> float:
    if div is None or len(div) == 0:
        return float("nan")
    s = div.copy()
    s.index = _tznaive(s.index)
    s = s[s.index <= asof]
    if s.empty:
        return float("nan")
    annual = s.groupby(s.index.year).sum()
    y = asof.year - 1  # last complete calendar year
    if y not in annual.index or (y - years) not in annual.index:
        return float("nan")
    start = float(annual.loc[y - years])
    endv = float(annual.loc[y])
    if start <= 0 or endv <= 0:
        return float("nan")
    return (endv / start) ** (1 / years) - 1


def universe_ok(store) -> list[str]:
    asof = pd.Timestamp(START)
    out = []
    seen = set()
    for t in ARISTOCRAT_STYLE:
        if t in seen:
            continue
        seen.add(t)
        rec = store.get(t)
        if not rec or rec["ohlc"] is None or rec["ohlc"].empty:
            continue
        df = rec["ohlc"]
        if df.index[0] <= asof and len(df.loc[:asof]):
            out.append(t)
    return out


def dca_metrics(name, nav, contrib_dates, contrib_amt, fee, trades, notes, extra):
    """Unitized TWR NAV + XIRR. nav is portfolio market value including cash."""
    # Build unitized series: value / cum_contributed after each contribution
    # Better TWR: shares of a unit fund. Start units=0.
    # We'll compute a modified Dietz-free TWR by stripping flows:
    # r_t = (V_t - C_t) / V_{t-1} - 1 where C_t is contribution on t (before mark? after add).
    # Our sim adds contribution at open before trading, equity series is end-of-day value.
    # Approximate: contribution is in the EOD value the same day.
    eq = nav.dropna()
    flows = pd.Series(0.0, index=eq.index)
    for d in contrib_dates:
        if d in flows.index:
            flows.loc[d] += contrib_amt
    # If first day also has initial cash
    rets = []
    idx = []
    prev = None
    for dt, v in eq.items():
        c = float(flows.loc[dt]) if dt in flows.index else 0.0
        if prev is None:
            # if start from 0 and first contrib, no return yet
            if v - c > 1e-6 and c == 0:
                prev = v
                idx.append(dt)
                rets.append(0.0)
            else:
                prev = v
            continue
        denom = prev
        if denom <= 0:
            prev = v
            continue
        r = (v - c) / denom - 1.0
        rets.append(r)
        idx.append(dt)
        prev = v
    twr = pd.Series(rets, index=pd.DatetimeIndex(idx))
    unit = (1.0 + twr).cumprod() * 100_000.0
    if unit.empty:
        unit = pd.Series([100_000.0], index=eq.index[[0]])
    # XIRR cashflows: -contrib on each contrib date, + final value
    cfs = [(-contrib_amt, d) for d in contrib_dates if d <= eq.index[-1]]
    # wait sign as (date, amt)
    cashflows = [(d, -contrib_amt) for d in contrib_dates if d <= eq.index[-1]]
    cashflows.append((eq.index[-1], float(eq.iloc[-1])))
    xr = xirr(cashflows)
    m = metrics_from_equity(name, unit, fee, trades=trades, cash0=100_000.0, notes=notes, extra=extra)
    # overwrite CAGR with XIRR in extra; keep TWR cagr as cagr_pct
    m.extra = dict(m.extra or {})
    m.extra["xirr_pct"] = None if xr != xr else round(xr * 100, 2)
    m.extra["total_contributed"] = round(len([d for d in contrib_dates if d <= eq.index[-1]]) * contrib_amt, 2)
    m.extra["terminal_value"] = round(float(eq.iloc[-1]), 2)
    m.notes = (notes + f" TWR CAGR in cagr_pct; XIRR={m.extra['xirr_pct']}%.")
    return m, unit, eq


def simulate(store, tickers, fee, start, end, mode="lump", cash0=CASH0, use_cb=True,
             cagr_min=CAGR_MIN, name="DivGrowth proxy"):
    spy = store["SPY"]["ohlc"]
    idx = spy.loc[start:end].index
    frames = {t: store[t]["ohlc"] for t in tickers}
    divs = {t: store[t]["div"] for t in tickers}
    ttm = {t: ttm_div(divs[t], frames[t].index.union(idx).sort_values()) for t in tickers}
    rsi = {t: rsi_wilder(frames[t]["Close"]) for t in tickers}

    cash = cash0 if mode == "lump" else 0.0
    pos = {}  # t -> shares (at cost we track cost_basis dollars)
    cost = {}
    trades = []
    plans = []  # {t, remaining tranches list of fractions, planned_dollars, next_i}
    eq, dts, expos = [], [], []
    contrib_dates = []
    cb = CircuitBreaker()
    n_cb = 0
    pending_buys = []  # (t, dollars)
    pending_sells = []  # t
    last_month = None
    last_cut = {t: False for t in tickers}

    def equity_at(dt, field="Close"):
        tot = cash
        for t, sh in pos.items():
            df = frames[t]
            if dt in df.index:
                tot += sh * float(df.loc[dt, field])
            elif len(df.loc[:dt]):
                tot += sh * float(df.loc[:dt, field].iloc[-1])
        return tot

    def sec_val(sec, dt, field="Open"):
        s = 0.0
        for t, sh in pos.items():
            if SECTOR.get(t, "OTH") != sec:
                continue
            df = frames[t]
            if dt in df.index:
                s += sh * float(df.loc[dt, field])
            elif len(df.loc[:dt]):
                s += sh * float(df.loc[:dt, field].iloc[-1])
        return s

    def is_cut(t, dt):
        series = ttm[t]
        if dt not in series.index:
            return False
        now = float(series.loc[dt])
        past_idx = series.index[series.index <= dt - pd.Timedelta(days=365)]
        if len(past_idx) == 0:
            return False
        prev = float(series.loc[past_idx[-1]])
        if prev <= 0:
            return False
        return now <= prev * (1 - CUT_DROP)

    def qualifies(t, dt):
        if dt not in frames[t].index:
            return False
        cg = yearly_div_cagr(divs[t], dt, 5)
        if not np.isfinite(cg) or cg < cagr_min:
            return False
        close = float(frames[t].loc[dt, "Close"])
        tt = float(ttm[t].loc[dt]) if dt in ttm[t].index else 0.0
        if close <= 0 or tt / close < YIELD_MIN:
            return False
        r = rsi[t].loc[dt] if dt in rsi[t].index else np.nan
        if not np.isfinite(r) or r > RSI_MAX:
            return False
        return True

    for i, dt in enumerate(idx):
        # month contribution at open (DCA)
        if mode == "dca" and (last_month is None or dt.month != last_month or dt.year != last_year):
            cash += DCA_AMT
            contrib_dates.append(dt)
            last_month = dt.month
            last_year = dt.year

        # dividends credited at close we'll do later; sells/buys at open first
        for t in list(pending_sells):
            if t not in pos or dt not in frames[t].index:
                continue
            o = float(frames[t].loc[dt, "Open"])
            sh = pos[t]
            cash += sh * o * (1 - fee)
            trades.append(Trade(t, "", str(dt.date()), 0.0, o, 0.0, "div_cut", sh))
            del pos[t]
            cost.pop(t, None)
        pending_sells = []

        halted = False
        if use_cb and eq:
            halted, _ = cb.halted_new_entries(pd.Series(eq, index=dts), dts[-1])

        # execute pending tranche / signal buys
        if pending_buys and not halted:
            eqo = equity_at(dt, "Open")
            for t, dollars in pending_buys:
                if t not in frames or dt not in frames[t].index:
                    continue
                o = float(frames[t].loc[dt, "Open"])
                if o <= 0 or dollars <= 0:
                    continue
                # caps
                name_val = pos.get(t, 0) * o
                room_n = NAME_CAP * eqo - name_val
                room_s = SEC_CAP * eqo - sec_val(SECTOR.get(t, "OTH"), dt, "Open")
                spend = min(dollars, max(0, room_n), max(0, room_s), cash / (1 + fee))
                if spend < 50:
                    continue
                sh = spend / (o * (1 + fee))
                cash -= sh * o * (1 + fee)
                pos[t] = pos.get(t, 0.0) + sh
                cost[t] = cost.get(t, 0.0) + sh * o * (1 + fee)
                eqo = equity_at(dt, "Open")
        elif pending_buys and halted:
            n_cb += len(pending_buys)
        pending_buys = []

        # credit dividends today (ex-date approximation: cash on the dividend date in yfinance)
        for t, sh in list(pos.items()):
            dser = divs[t]
            if dser is None or len(dser) == 0:
                continue
            # match date
            if dt in dser.index:
                cash += sh * float(dser.loc[dt]) if np.isscalar(dser.loc[dt]) else sh * float(dser.loc[dt].sum())

        # mark close
        tot = equity_at(dt, "Close")
        eq.append(tot); dts.append(dt)
        expos.append(0 if tot <= 0 else max(0, (tot - cash) / tot))

        # cuts and new signals for next open
        for t in tickers:
            if t in pos and is_cut(t, dt) and not last_cut[t]:
                pending_sells.append(t)
                last_cut[t] = True
            if is_cut(t, dt) is False:
                last_cut[t] = False

        # start / continue tranche plans
        # advance plans
        still = []
        for plan in plans:
            if plan["next_i"] == i + 1 and plan["tranches"]:
                frac = plan["tranches"].pop(0)
                pending_buys.append((plan["t"], plan["dollars"] * frac))
                plan["next_i"] = i + 1 + TRANCHE_GAP
            if plan["tranches"]:
                still.append(plan)
        plans = still

        held = set(pos) | {p["t"] for p in plans} | {t for t, _ in pending_buys}
        for t in tickers:
            if t in held or t in pending_sells:
                continue
            if not qualifies(t, dt):
                continue
            # planned ticket: up to name cap of current equity
            ticket = NAME_CAP * tot
            plans.append({"t": t, "dollars": ticket, "tranches": list(TRANCHE), "next_i": i + 1})

    ser = pd.Series(eq, index=pd.DatetimeIndex(dts))
    expos_s = pd.Series(expos, index=ser.index)
    extra = {"num_parameters": 5, "n_cb_blocks": n_cb, "mode": mode,
             "cagr_min": cagr_min, "proxy": True, "universe_n": len(tickers)}
    notes = ("FREE PROXY (yfinance div + RSI<=40 + 5y div CAGR filter); "
             "8%/25% caps; 40/30/30 tranches; sell on TTM div cut >=10%; residual cash 0%.")
    if mode == "dca":
        m, unit, raw = dca_metrics(name, ser, contrib_dates, DCA_AMT, fee, trades, notes, extra)
        return m, unit, raw, trades, contrib_dates
    m = metrics_from_equity(name, ser, fee, trades=trades, cash0=cash0, exposure=expos_s,
                            notes=notes, extra=extra)
    return m, ser, ser, trades, contrib_dates


def bh_splitadj(store, ticker, fee, start, end, cash0=CASH0, name=None):
    df = store[ticker]["ohlc"].loc[start:end]
    if df.empty:
        raise RuntimeError(ticker)
    idx = df.index
    # buy first open, credit dividends, hold
    o0 = float(df["Open"].iloc[0])
    sh = (cash0 * (1 - 0) - 0) / (o0 * (1 + fee))
    cash = cash0 - sh * o0 * (1 + fee)
    div = store[ticker]["div"]
    vals = []
    for dt, row in df.iterrows():
        if div is not None and len(div) and dt in div.index:
            cash += sh * float(div.loc[dt] if np.isscalar(div.loc[dt]) else div.loc[dt].sum())
        vals.append(cash + sh * float(row["Close"]))
    ser = pd.Series(vals, index=idx)
    m = metrics_from_equity(name or f"B&H {ticker} (div credited)", ser, fee, cash0=cash0,
                            notes=f"Split-adjusted prices; dividends credited to cash. Entry fee {fee:.2%}.")
    return m, ser


def bh_6040_div(store, fee, start, end, cash0=CASH0):
    spy, ief = store["SPY"]["ohlc"], store["IEF"]["ohlc"]
    idx = spy.loc[start:end].index.intersection(ief.loc[start:end].index)
    cash = 0.0
    # initial at first open
    dt0 = idx[0]
    os, oi = float(spy.loc[dt0, "Open"]), float(ief.loc[dt0, "Open"])
    sh_s = (0.60 * cash0) / (os * (1 + fee))
    sh_i = (0.40 * cash0) / (oi * (1 + fee))
    cash = cash0 - sh_s * os * (1 + fee) - sh_i * oi * (1 + fee)
    ds, di = store["SPY"]["div"], store["IEF"]["div"]
    vals = []
    last_ym = None
    for dt in idx:
        if ds is not None and dt in ds.index:
            cash += sh_s * float(ds.loc[dt] if np.isscalar(ds.loc[dt]) else ds.loc[dt].sum())
        if di is not None and dt in di.index:
            cash += sh_i * float(di.loc[dt] if np.isscalar(di.loc[dt]) else di.loc[dt].sum())
        # monthly rebalance at open (after first)
        ym = (dt.year, dt.month)
        if last_ym is not None and ym != last_ym:
            os, oi = float(spy.loc[dt, "Open"]), float(ief.loc[dt, "Open"])
            tot = cash + sh_s * os + sh_i * oi
            # sell all, rebuy
            cash = sh_s * os * (1 - fee) + sh_i * oi * (1 - fee) + cash
            sh_s = (0.60 * tot) / (os * (1 + fee))
            sh_i = (0.40 * tot) / (oi * (1 + fee))
            cash = cash - sh_s * os * (1 + fee) - sh_i * oi * (1 + fee)
        last_ym = ym
        vals.append(cash + sh_s * float(spy.loc[dt, "Close"]) + sh_i * float(ief.loc[dt, "Close"]))
    ser = pd.Series(vals, index=idx)
    m = metrics_from_equity("60/40 SPY/IEF (div credited)", ser, fee, cash0=cash0,
                            notes="Monthly rebalance at open; dividends credited; split-adjusted prices.")
    return m, ser


def dca_into_ticker(store, ticker, fee, start, end, name=None):
    df = store[ticker]["ohlc"].loc[start:end]
    div = store[ticker]["div"]
    cash = 0.0
    sh = 0.0
    last_m = None
    contrib_dates = []
    vals = []
    for dt, row in df.iterrows():
        if last_m is None or dt.month != last_m[1] or dt.year != last_m[0]:
            cash += DCA_AMT
            contrib_dates.append(dt)
            o = float(row["Open"])
            buy = cash / (o * (1 + fee))
            if buy > 0 and o > 0:
                sh += buy
                cash -= buy * o * (1 + fee)
            last_m = (dt.year, dt.month)
        if div is not None and len(div) and dt in div.index:
            cash += sh * float(div.loc[dt] if np.isscalar(div.loc[dt]) else div.loc[dt].sum())
        vals.append(cash + sh * float(row["Close"]))
    ser = pd.Series(vals, index=df.index)
    notes = f"DCA ${DCA_AMT:.0f}/mo into {ticker}; div credited; FREE ETF comparison."
    m, unit, raw = dca_metrics(name or f"DCA {ticker}", ser, contrib_dates, DCA_AMT, fee, [], notes,
                               {"mode": "dca", "proxy": True, "ticker": ticker})
    return m, unit, raw


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    need = list(dict.fromkeys(ARISTOCRAT_STYLE + BENCH))
    print("downloading raw/div for", need)
    store = load_raw(need)
    tickers = universe_ok(store)
    print("universe", len(tickers), tickers)
    fee = FEE_REALISTIC
    rows = []
    equities = {}
    out = {"generated": now_kst(), "rules": {
        "label": "FREE PROXY — not FMP dividend-growth-pullback-screener",
        "sources": [
            "skills/dividend-growth-pullback-screener/SKILL.md",
            "skills/kanchi-dividend-sop/references/default-thresholds.md",
            "skills/kanchi-dividend-sop/SKILL.md",
        ],
        "universe_asof": START,
        "universe": tickers,
        "filters": {"rsi": RSI_MAX, "div_cagr_5y": CAGR_MIN, "yield_min": YIELD_MIN,
                    "name_cap": NAME_CAP, "sector_cap": SEC_CAP, "cut_drop": CUT_DROP},
        "survivorship_caveat": "Fixed 2003 list; yfinance has no delisted aristocrats (WBA missing).",
        "price_basis": "split-adjusted only; dividends credited to cash (not auto_adjust total-return prices).",
    }, "runs": []}

    def rec(m, eq, tag):
        ev = evaluate_skill(m)
        row = m.as_row(); row["tag"] = tag; row["skill_score"] = ev
        rows.append(row); equities[m.name] = eq
        out["runs"].append({"metrics": row, "evaluate": ev})

    for t in ["SPY"]:
        m, eq = bh_splitadj(store, t, fee, START, END)
        rec(m, eq, "bh_SPY")
    m, eq = bh_6040_div(store, fee, START, END)
    rec(m, eq, "bh_6040")
    for t in ["VIG", "SCHD", "NOBL"]:
        df = store[t]["ohlc"]
        st = max(pd.Timestamp(START), df.index[0] + pd.Timedelta(days=1))
        # first full session
        st = str(df.loc[st:].index[0].date()) if len(df.loc[st:]) else None
        if not st:
            continue
        m, eq = bh_splitadj(store, t, fee, st, END, name=f"B&H {t} (div credited, from inception window)")
        rec(m, eq, f"bh_{t}")

    # Official proxy lump
    m, eq, raw, trades, _ = simulate(store, tickers, fee, START, END, mode="lump",
                                     name="DivGrowth proxy lump official")
    rec(m, eq, "div_lump")
    pd.DataFrame([t.__dict__ for t in trades]).to_csv(RESULTS / "div_lump_trades.csv", index=False)

    m_is, eq_is, _, _, _ = simulate(store, tickers, fee, START, MID, mode="lump",
                                    name="DivGrowth proxy lump IS")
    rec(m_is, eq_is, "div_lump_is")
    m_oos, eq_oos, _, _, _ = simulate(store, tickers, fee, OOS, END, mode="lump",
                                      name="DivGrowth proxy lump OOS")
    rec(m_oos, eq_oos, "div_lump_oos")
    m2, eq2, _, _, _ = simulate(store, tickers, FEE_STRESS, START, END, mode="lump",
                                name="DivGrowth proxy lump 2x costs")
    rec(m2, eq2, "div_lump_stress")

    # Relaxed CAGR > 0 variant (labeled)
    mR, eqR, _, _, _ = simulate(store, tickers, fee, START, END, mode="lump", cagr_min=0.0,
                                name="DivGrowth proxy lump relaxed CAGR>0 (labeled variant)")
    rec(mR, eqR, "div_lump_relaxed")

    # DCA official
    m, unit, raw, trades, cdates = simulate(store, tickers, fee, START, END, mode="dca", cash0=0.0,
                                            name="DivGrowth proxy DCA official")
    rec(m, unit, "div_dca")
    raw.to_csv(RESULTS / "div_dca_raw_value.csv")
    pd.DataFrame([t.__dict__ for t in trades]).to_csv(RESULTS / "div_dca_trades.csv", index=False)
    m2, unit2, _, _, _ = simulate(store, tickers, FEE_STRESS, START, END, mode="dca", cash0=0.0,
                                  name="DivGrowth proxy DCA 2x costs")
    rec(m2, unit2, "div_dca_stress")

    for t in ["SPY", "VIG", "SCHD", "NOBL"]:
        df = store[t]["ohlc"]
        st = START if t == "SPY" else str(df.index[df.index >= pd.Timestamp(START)][0].date())
        try:
            md, un, _ = dca_into_ticker(store, t, fee, st, END)
            rec(md, un, f"dca_{t}")
        except Exception as e:
            print("dca fail", t, e)

    pd.DataFrame(equities).to_csv(RESULTS / "div_equities.csv")
    pd.DataFrame(rows).to_csv(RESULTS / "div_metrics.csv", index=False)
    save_json(RESULTS / "div_results.json", out)
    cols = ["name", "start", "cagr_pct", "max_drawdown_pct", "sharpe", "num_trades"]
    print(pd.DataFrame(rows)[cols].to_string(index=False))
    print("wrote div_results.json")


if __name__ == "__main__":
    main()
