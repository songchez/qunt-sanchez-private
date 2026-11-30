#!/usr/bin/env python3
"""Minervini VCP + breakout-planner portfolio backtest on a fixed start-date stock list.

Rule sources:
  skills/vcp-screener/references/vcp_methodology.md  (trend template, contractions, volume, stop)
  skills/breakout-trade-planner/SKILL.md
  skills/breakout-trade-planner/references/minervini_entry_rules.md

Planner numbers (used when docs differ):
  risk 0.5%/trade, max position 10%, max sector 30%, heat 6%,
  stop = last contraction low * 0.99, max chase 2%, target 2R,
  skip if risk from entry to stop > 8%.

RS proxy (labeled): 252-day return percentile *within this fixed list* >= 70,
not official IBD RS.

Survivorship: the universe is tickers in common.py TICKERS["stocks"] that have
a yfinance bar on 2005-01-03 (fixed as-of the start). Names delisted later are
NOT in yfinance, so the bias is reduced vs picking today's winners only
(we include GE, INTC, T, F, etc.) but not eliminated.

Fills: next open if open <= pivot*1.02, else skip. Stop/target: if the day's
open gaps through the level, fill the open; otherwise fill the level.
Circuit breaker blocks new entries. Residual cash 0% (no BIL) so names stay aligned.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (
    CASH0, FEE_REALISTIC, FEE_STRESS, SECTOR, TICKERS, CircuitBreaker, Trade,
    download_ohlcv, load_ticker, metrics_from_equity, buy_and_hold, sixty_forty,
    now_kst, save_json, evaluate_skill, RESULTS,
)

UNIVERSE_ASOF = "2005-01-03"
TEST_START = "2007-01-03"  # after 200d + 325d pattern lookback
TEST_END = "2026-11-27"
SWING_L = 5
RISK_PCT = 0.005
MAX_POS = 0.10
MAX_SEC = 0.30
MAX_HEAT = 0.06
STOP_BUF = 0.01
MAX_CHASE = 0.02
MAX_RISK_TO_STOP = 0.08
VOL_MULT = 1.5
T1_MIN, T1_MAX = 0.08, 0.35
TIGHT = 0.75
MIN_CONTR = 2
DUR_MIN, DUR_MAX = 15, 325


def universe(store) -> list[str]:
    asof = pd.Timestamp(UNIVERSE_ASOF)
    out = []
    for t in TICKERS["stocks"]:
        if t not in store or store[t] is None or store[t].empty:
            continue
        if store[t].index[0] <= asof and asof in store[t].index or (store[t].index[0] <= asof <= store[t].index[-1] and len(store[t].loc[:asof]) > 0):
            # must have a bar on/before asof and be present that day
            if len(store[t].loc[:asof]) and store[t].loc[:asof].index[-1] >= asof - pd.Timedelta(days=7):
                out.append(t)
    return out


def ret252(close: pd.DataFrame) -> pd.DataFrame:
    return close / close.shift(252) - 1.0


def rs_percentile(r: pd.DataFrame) -> pd.DataFrame:
    # percentile rank row-wise, ignore nan
    return r.rank(axis=1, pct=True, method="average") * 100


def swings(high: np.ndarray, low: np.ndarray, L=SWING_L):
    """Return lists of (idx, price, 'H'|'L') confirmed at confirm_idx = i+L.
    A point k is a swing high if high[k] == max(high[k-L:k+L+1]) and k>=L.
    Confirmation date is k+L (uses data through k+L only).
    """
    n = len(high)
    pts = []  # (confirm_idx, k, price, typ)
    for k in range(L, n - L):
        w_hi = high[k - L:k + L + 1]
        w_lo = low[k - L:k + L + 1]
        if high[k] >= np.max(w_hi) and high[k] > high[k - 1]:
            pts.append((k + L, k, float(high[k]), "H"))
        if low[k] <= np.min(w_lo) and low[k] < low[k - 1]:
            pts.append((k + L, k, float(low[k]), "L"))
    pts.sort()
    return pts


def find_vcp(sw_upto, pivot_i, close_len):
    """Given swings confirmed up to today, try to form a VCP ending at the last H."""
    # swings as (k, price, typ) already confirmed
    if len(sw_upto) < 4:
        return None
    # take the last stretch of alternating swings ending with H
    seq = sw_upto[-12:]
    # walk from the end: last should be H (pivot)
    if seq[-1][2] != "H":
        return None
    # collect HLHL... ending at last H
    pattern = [seq[-1]]
    typ = "H"
    for s in reversed(seq[:-1]):
        if s[2] == typ:
            continue
        pattern.append(s)
        typ = s[2]
    pattern.reverse()
    # need start at H, then L H L ... H
    if pattern[0][2] != "H":
        pattern = pattern[1:]
    if len(pattern) < 5:  # H L H L H  = 2 contractions
        return None
    # trim to H L H L ... H
    if pattern[-1][2] != "H":
        return None
    highs = [p for p in pattern if p[2] == "H"]
    lows = [p for p in pattern if p[2] == "L"]
    if len(highs) < 3 or len(lows) < 2:
        # 2 contractions need 3 highs? T1 from H1-L1, T2 from H2-L2, pivot is H3 or H2?
        # skill: pivot is the high of the last contraction. Last contraction is last H-L then pivot = that H? 
        # "The pivot is the high of the last contraction." After L_last, pivot = H of that contraction = the high before L_last? 
        # Usually pivot = the high of the last contraction (the resistance at the top of the tightest base) = last swing high after last low? 
        # Diagram: last contraction low L3 then rally to P (pivot). P may be forming. Classic: pivot = high of last contraction (the most recent swing high that started the last pullback, i.e. H_last before L_last), buy when price takes out that high.
        # So pattern ends with L, pivot = previous H. Let me allow ending with L and pivot = last H before it.
        pass
    # Re-interpret: end with L (last contraction low), pivot = last H before that L
    if pattern[-1][2] == "H":
        # pivot is this H, last contraction is previous L under previous H? messy
        # Use: contractions are pairs (H_i, L_i), pivot = last H after last complete (H,L) or the last H
        pairs = []
        i = 0
        while i + 1 < len(pattern):
            if pattern[i][2] == "H" and pattern[i + 1][2] == "L":
                pairs.append((pattern[i], pattern[i + 1]))
                i += 2
            else:
                i += 1
        if len(pairs) < MIN_CONTR:
            return None
        # If pattern ends with H after last L, that H is a new high (not yet a contraction). Pivot for breakout is last H (the one before last L? or a new H?)
        # Standard VCP buy: take out the high of the last contraction = H of last pair, which is the high before last L... actually the "high of the last contraction" is the resistance, often the most recent swing high (start of last pullback).
        lastH, lastL = pairs[-1]
        pivot = lastH[1]  # price
        pivot_k = lastH[0]
        stop = lastL[1] * (1 - STOP_BUF)
        stop_k = lastL[0]
    else:
        pairs = []
        i = 0
        while i + 1 < len(pattern):
            if pattern[i][2] == "H" and pattern[i + 1][2] == "L":
                pairs.append((pattern[i], pattern[i + 1]))
                i += 2
            else:
                i += 1
        if len(pairs) < MIN_CONTR:
            return None
        lastH, lastL = pairs[-1]
        pivot = lastH[1]
        pivot_k = lastH[0]
        stop = lastL[1] * (1 - STOP_BUF)
        stop_k = lastL[0]

    depths = []
    for H, L in pairs:
        if H[1] <= 0:
            return None
        depths.append((H[1] - L[1]) / H[1])
    if depths[0] < T1_MIN or depths[0] > T1_MAX:
        return None
    for i in range(1, len(depths)):
        if depths[i] > depths[i - 1] * TIGHT + 1e-12:
            return None
    dur = pivot_k - pairs[0][0][0]
    if dur < DUR_MIN or dur > DUR_MAX:
        return None
    if stop >= pivot or stop <= 0:
        return None
    risk = (pivot - stop) / pivot
    if risk > MAX_RISK_TO_STOP or risk <= 0:
        return None
    return {"pivot": pivot, "stop": stop, "pivot_k": pivot_k, "stop_k": stop_k,
            "n_contr": len(pairs), "t1": depths[0], "dur": dur}


def trend_ok(row, rs) -> bool:
    # 7 criteria, need 6
    c = 0
    if row["c"] > row["s150"] and row["c"] > row["s200"]:
        c += 1
    if row["s150"] > row["s200"]:
        c += 1
    if row["s200"] > row["s200_lag22"]:
        c += 1
    if row["c"] > row["s50"]:
        c += 1
    if row["c"] >= 1.25 * row["low52"]:
        c += 1
    if row["c"] >= 0.75 * row["high52"]:
        c += 1
    if rs >= 70:
        c += 1
    return c >= 6


def precompute_signals(store, tickers, start, end):
    closes = {}
    frames = {}
    for t in tickers:
        df = load_ticker(store, t)
        frames[t] = df
        closes[t] = df["Close"]
    close_df = pd.concat(closes, axis=1).sort_index()
    rs = rs_percentile(ret252(close_df))
    signals = []  # (date, ticker, pivot, stop, close)
    for t in tickers:
        df = frames[t]
        c = df["Close"]
        feat = pd.DataFrame({
            "c": c,
            "s50": c.rolling(50).mean(),
            "s150": c.rolling(150).mean(),
            "s200": c.rolling(200).mean(),
        }, index=df.index)
        feat["s200_lag22"] = feat["s200"].shift(22)
        feat["high52"] = df["High"].rolling(252).max()
        feat["low52"] = df["Low"].rolling(252).min()
        feat["vol50"] = df["Volume"].rolling(50).mean()
        high = df["High"].to_numpy(float)
        low = df["Low"].to_numpy(float)
        vol = df["Volume"].to_numpy(float)
        pts = swings(high, low)
        # group swings by confirm idx
        by_conf = {}
        for conf, k, px, typ in pts:
            by_conf.setdefault(conf, []).append((k, px, typ))
        confirmed = []
        index = df.index
        # iterate days
        start_i = int(np.searchsorted(index.values, np.datetime64(pd.Timestamp(start))))
        end_i = int(np.searchsorted(index.values, np.datetime64(pd.Timestamp(end)), side="right")) - 1
        start_i = max(start_i, 260)
        last_signal_k = -999
        for i in range(start_i, min(end_i + 1, len(index))):
            dt = index[i]
            if i in by_conf:
                confirmed.extend(by_conf[i])
                confirmed.sort(key=lambda x: x[0])
            row = feat.iloc[i]
            if row.isna().any():
                continue
            rsv = rs[t].loc[dt] if dt in rs.index and t in rs.columns else np.nan
            if not np.isfinite(rsv):
                continue
            if not trend_ok(row, rsv):
                continue
            vcp = find_vcp(confirmed, i, len(index))
            if not vcp:
                continue
            # breakout today
            px = float(c.iloc[i])
            v50 = float(feat["vol50"].iloc[i])
            if not (px > vcp["pivot"] and px <= vcp["pivot"] * (1 + MAX_CHASE)):
                continue
            if not (vol[i] >= VOL_MULT * v50 and v50 > 0):
                continue
            # cooldown: don't re-signal same pivot every day
            if i - last_signal_k < 5:
                continue
            last_signal_k = i
            signals.append({"date": dt, "ticker": t, "pivot": vcp["pivot"], "stop": vcp["stop"],
                            "close": px, "n_contr": vcp["n_contr"], "t1": vcp["t1"]})
    return pd.DataFrame(signals)


def simulate(store, tickers, signals, fee, start, end, cash0=CASH0, use_cb=True, name="VCP planner"):
    # calendar = union of stock days, use SPY calendar
    spy = load_ticker(store, "SPY")
    idx = spy.loc[start:end].index
    sigs = {d: g.to_dict("records") for d, g in signals.set_index(signals["date"].dt.normalize() if False else "date").groupby("date")} if len(signals) else {}
    # rebuild
    sig_map = {}
    if len(signals):
        for rec in signals.to_dict("records"):
            sig_map.setdefault(pd.Timestamp(rec["date"]), []).append(rec)

    cash = cash0
    pos = {}  # t -> {shares, entry, stop, target, sector, entry_dt, risk_dollars}
    trades = []
    pending_buys = []  # recs
    pending_exits = []  # ticker, reason
    eq, dts, expos = [], [], []
    cb = CircuitBreaker()
    n_cb = 0
    frames = {t: load_ticker(store, t) for t in tickers}

    def mtm(dt, use="Close"):
        tot = cash
        for t, p in pos.items():
            df = frames[t]
            if dt in df.index:
                tot += p["shares"] * float(df.loc[dt, use])
            else:
                last = df.loc[:dt]
                if len(last):
                    tot += p["shares"] * float(last[use].iloc[-1] if use in last.columns else last["Close"].iloc[-1])
        return tot

    for i, dt in enumerate(idx):
        # exits at open / stop / target
        for t in list(pending_exits):
            if t not in pos:
                continue
            df = frames[t]
            if dt not in df.index:
                continue
            o = float(df.loc[dt, "Open"])
            p = pos[t]
            # fill already decided; price from yesterday decision uses today's open if gap, else level
            reason = p.get("exit_reason", "exit")
            level = p["stop"] if reason == "stop" else p["target"]
            fill = o if (reason == "stop" and o <= level) or (reason == "target" and o >= level) else level
            proceeds = p["shares"] * fill * (1 - fee)
            cash += proceeds
            ret = (fill * (1 - fee) / p["entry"] - 1) * 100
            trades.append(Trade(t, p["entry_dt"], str(dt.date()), p["entry"], fill, ret, reason, p["shares"]))
            del pos[t]
        pending_exits = []

        # entries at open
        halted = False
        if use_cb and eq:
            halted, _ = cb.halted_new_entries(pd.Series(eq, index=dts), dts[-1])
        if pending_buys and not halted:
            equity_open = mtm(dt, "Open")
            # heat / caps from current pos
            def heat():
                return sum(p["risk_dollars"] for p in pos.values()) / equity_open if equity_open else 1
            def sec_val(sec):
                s = 0.0
                for t, p in pos.items():
                    if p["sector"] == sec and dt in frames[t].index:
                        s += p["shares"] * float(frames[t].loc[dt, "Open"])
                return s
            for rec in pending_buys:
                t = rec["ticker"]
                if t in pos or dt not in frames[t].index:
                    continue
                o = float(frames[t].loc[dt, "Open"])
                pivot, stop = rec["pivot"], rec["stop"]
                if o > pivot * (1 + MAX_CHASE) or o <= stop:
                    continue
                risk_ps = o - stop
                if risk_ps / o > MAX_RISK_TO_STOP or risk_ps <= 0:
                    continue
                shares = (RISK_PCT * equity_open) / risk_ps
                # caps
                if shares * o > MAX_POS * equity_open:
                    shares = (MAX_POS * equity_open) / o
                sec = SECTOR.get(t, "OTH")
                room = MAX_SEC * equity_open - sec_val(sec)
                if room <= 0:
                    continue
                if shares * o > room:
                    shares = room / o
                risk_d = shares * risk_ps
                if heat() + risk_d / equity_open > MAX_HEAT:
                    leftover = MAX_HEAT * equity_open - heat() * equity_open
                    if leftover <= 0:
                        continue
                    shares = leftover / risk_ps
                    risk_d = shares * risk_ps
                cost = shares * o * (1 + fee)
                if shares < 1 or cost > cash:
                    if cash < o * (1 + fee):
                        continue
                    shares = min(shares, cash / (o * (1 + fee)))
                    if shares < 1:
                        continue
                    cost = shares * o * (1 + fee)
                    risk_d = shares * (o - stop)
                cash -= cost
                pos[t] = {"shares": shares, "entry": o * (1 + fee) / 1, "entry_raw": o,
                          "stop": stop, "target": o + 2 * (o - stop),
                          "sector": sec, "entry_dt": str(dt.date()), "risk_dollars": risk_d}
                equity_open = mtm(dt, "Open")
        elif pending_buys and halted:
            n_cb += len(pending_buys)
        pending_buys = []

        # mark close + signals + intraday stop/target
        tot = cash
        for t, p in list(pos.items()):
            df = frames[t]
            if dt not in df.index:
                last = df.loc[:dt]
                tot += p["shares"] * float(last["Close"].iloc[-1]) if len(last) else 0
                continue
            lo, hi, cl = float(df.loc[dt, "Low"]), float(df.loc[dt, "High"]), float(df.loc[dt, "Close"])
            if lo <= p["stop"]:
                p["exit_reason"] = "stop"
                pending_exits.append(t)
                # mark at stop approx for today's equity
                tot += p["shares"] * min(float(df.loc[dt, "Open"]), p["stop"])
            elif hi >= p["target"]:
                p["exit_reason"] = "target"
                pending_exits.append(t)
                tot += p["shares"] * max(float(df.loc[dt, "Open"]), p["target"])
            else:
                tot += p["shares"] * cl
        eq.append(tot); dts.append(dt)
        expos.append(0 if tot <= 0 else (tot - cash) / tot)

        # new signals today -> pending buy tomorrow
        recs = sig_map.get(pd.Timestamp(dt), [])
        for rec in recs:
            if rec["ticker"] not in pos and rec["ticker"] not in pending_exits:
                pending_buys.append(rec)

    ser = pd.Series(eq, index=pd.DatetimeIndex(dts))
    expos_s = pd.Series(expos, index=ser.index)
    extra = {"num_parameters": 8, "n_cb_blocks": n_cb, "n_signals": int(len(signals)),
             "universe_n": len(tickers), "universe_asof": UNIVERSE_ASOF}
    m = metrics_from_equity(name, ser, fee, trades=trades, cash0=cash0, exposure=expos_s,
                            notes="Fixed 2005-01-03 universe; RS=in-universe 252d percentile; residual cash 0%.",
                            extra=extra)
    return m, ser, trades


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    store = download_ohlcv()
    tickers = universe(store)
    print("universe", len(tickers), tickers)
    fee = FEE_REALISTIC
    start, end = TEST_START, TEST_END
    mid, oos = "2015-12-31", "2016-01-01"
    print("precompute signals...")
    sigs = precompute_signals(store, tickers, start, end)
    sigs.to_csv(RESULTS / "vcp_signals.csv", index=False)
    print("signals", len(sigs))

    rows = []; equities = {}
    out = {"generated": now_kst(), "rules": {
        "sources": [
            "skills/vcp-screener/references/vcp_methodology.md",
            "skills/breakout-trade-planner/SKILL.md",
            "skills/breakout-trade-planner/references/minervini_entry_rules.md",
        ],
        "universe_asof": UNIVERSE_ASOF,
        "universe": tickers,
        "survivorship_caveat": "yfinance has no delisted members of the 2005 list; bias reduced but not gone.",
        "rs_proxy": "252d return percentile within this list >= 70",
    }, "runs": []}

    def rec(m, eq, tag):
        ev = evaluate_skill(m)
        row = m.as_row(); row["tag"] = tag; row["skill_score"] = ev
        rows.append(row); equities[m.name] = eq
        out["runs"].append({"metrics": row, "evaluate": ev})

    for t in ["SPY", "QQQ"]:
        m, eq = buy_and_hold(store, t, fee, start, end)
        rec(m, eq, f"bh_{t}")
    m, eq = sixty_forty(store, fee, start, end)
    rec(m, eq, "bh_6040")
    # equal-weight buy-hold of universe (survivorship-biased EW)
    # skip if too heavy; mention in notes

    m, eq, trades = simulate(store, tickers, sigs, fee, start, end, name="VCP+planner official")
    rec(m, eq, "vcp")
    pd.DataFrame([t.__dict__ for t in trades]).to_csv(RESULTS / "vcp_trades.csv", index=False)

    # IS/OOS by slicing signals
    sig_is = sigs[sigs["date"] <= mid] if len(sigs) else sigs
    sig_oos = sigs[sigs["date"] >= oos] if len(sigs) else sigs
    m_is, eq_is, _ = simulate(store, tickers, sig_is, fee, start, mid, name="VCP+planner IS")
    rec(m_is, eq_is, "vcp_is")
    m_oos, eq_oos, _ = simulate(store, tickers, sig_oos, fee, oos, end, name="VCP+planner OOS")
    rec(m_oos, eq_oos, "vcp_oos")
    m2, eq2, _ = simulate(store, tickers, sigs, FEE_STRESS, start, end, name="VCP+planner 2x costs")
    rec(m2, eq2, "vcp_stress")

    pd.DataFrame(equities).to_csv(RESULTS / "vcp_equities.csv")
    pd.DataFrame(rows).to_csv(RESULTS / "vcp_metrics.csv", index=False)
    save_json(RESULTS / "vcp_results.json", out)
    print(pd.DataFrame(rows)[["name", "start", "cagr_pct", "max_drawdown_pct", "sharpe", "num_trades"]].to_string(index=False))
    print("wrote vcp_results.json")


if __name__ == "__main__":
    main()
