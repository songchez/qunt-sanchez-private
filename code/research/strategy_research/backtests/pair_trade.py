#!/usr/bin/env python3
"""Cointegration pair-trade backtest.

Rule sources:
  skills/pair-trade-screener/references/trade_rules_and_reporting.md

Implementation notes:
  - Cointegration, OLS beta, spread mean/std, and half-life are estimated on
    the in-sample window only and frozen for the following OOS window
    (user requirement: cointegration chosen in-sample only).
  - Walk-forward: 3-year IS, 1-year OOS, rolling (aligned with backtest-expert).
  - Conservative entry |z|>=2, exit z cross 0, stop |z|>3 or -5% spread P&L,
    90 calendar-day time stop.
  - Sizing: 15% gross per pair (midpoint of 10-20%), share-hedged n_A = gross /
    (P_A + beta*P_B), n_B = beta*n_A. Max 4 pairs (our universe). Circuit
    breaker blocks new entries only.
  - Fills at next open. Residual cash earns BIL after inception, else 0%.
"""
from __future__ import annotations

import warnings
warnings.filterwarnings("ignore")

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller
from statsmodels.regression.linear_model import OLS
from statsmodels.tools import add_constant

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (
    CASH0, FEE_REALISTIC, FEE_STRESS, CircuitBreaker, Trade,
    download_ohlcv, load_ticker, metrics_from_equity, buy_and_hold, sixty_forty,
    now_kst, save_json, evaluate_skill, RESULTS,
)

PAIRS = [("KO", "PEP"), ("XOM", "CVX"), ("V", "MA"), ("HD", "LOW")]
GROSS_FRAC = 0.15
Z_ENTRY = 2.0
Z_STOP = 3.0
Z_PARTIAL = 1.0  # not used in baseline (full exit at 0)
HL_MAX = 60.0
P_MAX = 0.05
TIME_STOP_DAYS = 90
SPREAD_LOSS = -0.05
IS_YEARS = 3
OOS_YEARS = 1


def ols_beta(a: np.ndarray, b: np.ndarray):
    # Price_A = alpha + beta * Price_B
    x = add_constant(b)
    res = OLS(a, x, missing="drop").fit()
    alpha, beta = float(res.params[0]), float(res.params[1])
    resid = a - (alpha + beta * b)
    return alpha, beta, resid, res


def half_life(resid: np.ndarray) -> float:
    r = resid[np.isfinite(resid)]
    if len(r) < 20:
        return 1e9
    y = r[1:]
    x = r[:-1]
    x = add_constant(x)
    try:
        res = OLS(y, x, missing="drop").fit()
        phi = float(res.params[1])
    except Exception:
        return 1e9
    if phi <= 0 or phi >= 1:
        return 1e9
    return float(-np.log(2) / np.log(phi))


def is_cointegrated(a: pd.Series, b: pd.Series) -> dict | None:
    df = pd.concat([a, b], axis=1).dropna()
    if len(df) < 60:
        return None
    av, bv = df.iloc[:, 0].to_numpy(float), df.iloc[:, 1].to_numpy(float)
    try:
        alpha, beta, resid, _ = ols_beta(av, bv)
        p = float(adfuller(resid, maxlag=1, regression="c", autolag=None)[1])
    except Exception:
        return None
    hl = half_life(resid)
    if p < P_MAX and 0 < hl < HL_MAX and np.isfinite(beta) and abs(beta) > 1e-6:
        mu, sd = float(np.mean(resid)), float(np.std(resid, ddof=1))
        if sd <= 1e-12:
            return None
        return {"alpha": alpha, "beta": beta, "p": p, "half_life": hl, "mu": mu, "sd": sd, "n": int(len(df))}
    return None


def walk_windows(idx: pd.DatetimeIndex, is_years=IS_YEARS, oos_years=OOS_YEARS):
    start, end = idx[0], idx[-1]
    t = start
    out = []
    while True:
        is_end = t + pd.DateOffset(years=is_years) - pd.Timedelta(days=1)
        oos_s = is_end + pd.Timedelta(days=1)
        oos_e = t + pd.DateOffset(years=is_years + oos_years) - pd.Timedelta(days=1)
        if oos_s > end:
            break
        if oos_e > end:
            oos_e = end
        is_ix = idx[(idx >= t) & (idx <= is_end)]
        oos_ix = idx[(idx >= oos_s) & (idx <= oos_e)]
        if len(is_ix) >= 200 and len(oos_ix) >= 20:
            out.append((is_ix, oos_ix))
        t = t + pd.DateOffset(years=oos_years)
        if t > end:
            break
    return out


def simulate(store, fee, start, end, cash0=CASH0, z_entry=Z_ENTRY, z_stop=Z_STOP,
             gross_frac=GROSS_FRAC, name="Pair trade WF"):
    # Build per-pair price frames
    pair_data = {}
    for a, b in PAIRS:
        da, db = load_ticker(store, a), load_ticker(store, b)
        ix = da.index.intersection(db.index)
        ix = ix[(ix >= pd.Timestamp(start)) & (ix <= pd.Timestamp(end))]
        if len(ix) < 300:
            continue
        pair_data[(a, b)] = (da.loc[ix], db.loc[ix], ix)

    # union index
    all_idx = None
    for _, _, ix in pair_data.values():
        all_idx = ix if all_idx is None else all_idx.union(ix)
    all_idx = all_idx.sort_values()
    windows = walk_windows(all_idx)
    # Map each OOS date to frozen params for each pair
    params = {p: {} for p in pair_data}  # date -> dict or None
    window_log = []
    for is_ix, oos_ix in windows:
        row = {"is_start": str(is_ix[0].date()), "is_end": str(is_ix[-1].date()),
               "oos_start": str(oos_ix[0].date()), "oos_end": str(oos_ix[-1].date()), "pairs": {}}
        for p, (da, db, ix) in pair_data.items():
            a_is = da["Close"].reindex(is_ix).dropna()
            b_is = db["Close"].reindex(is_ix).dropna()
            common = a_is.index.intersection(b_is.index)
            est = is_cointegrated(a_is.loc[common], b_is.loc[common])
            row["pairs"][f"{p[0]}/{p[1]}"] = None if est is None else {k: (round(v, 4) if isinstance(v, float) else v) for k, v in est.items()}
            for dt in oos_ix:
                params[p][dt] = est
        window_log.append(row)

    bil = load_ticker(store, "BIL") if "BIL" in store else None
    cash_amt = cash0
    # positions: pair -> dict
    pos = {}
    trades: list[Trade] = []
    eq_vals, eq_dates, expos = [], [], []
    cb = CircuitBreaker()
    n_cb = 0

    def mark_total(dt):
        tot = cash_amt
        for p, pr in pos.items():
            da, db, _ = pair_data[p]
            if dt not in da.index or dt not in db.index:
                # stale: use last
                pa = float(da["Close"].loc[:dt].iloc[-1]) if len(da.loc[:dt]) else 0
                pb = float(db["Close"].loc[:dt].iloc[-1]) if len(db.loc[:dt]) else 0
            else:
                pa = float(da.loc[dt, "Close"])
                pb = float(db.loc[dt, "Close"])
            tot += pr["n_a"] * pa + pr["n_b"] * pb
        return tot

    # We iterate day by day on all_idx, but only trade when we have params (OOS)
    # Before first OOS, sit in cash/BIL
    pending_actions = []  # executed at open

    for i, dt in enumerate(all_idx):
        # execute pending at today's open
        total_open = cash_amt
        opens = {}
        for p, pr in list(pos.items()):
            da, db, _ = pair_data[p]
            if dt not in da.index:
                continue
            oa, ob = float(da.loc[dt, "Open"]), float(db.loc[dt, "Open"])
            opens[p] = (oa, ob)
            total_open += pr["n_a"] * oa + pr["n_b"] * ob
        # cash that is not in pairs — already in cash_amt (0% or we'll not use BIL intra-pair to keep simpler:
        # residual is cash 0% to avoid BIL intersection issues; note in results)

        # process exits first then entries from yesterday's close decisions
        if pending_actions:
            halted, _ = cb.halted_new_entries(pd.Series(eq_vals, index=eq_dates), eq_dates[-1]) if eq_vals else (False, "")
            new_pending = []
            for act in pending_actions:
                typ, p, side, est = act
                da, db, _ = pair_data[p]
                if dt not in da.index:
                    new_pending.append(act)
                    continue
                oa, ob = float(da.loc[dt, "Open"]), float(db.loc[dt, "Open"])
                if typ == "exit" and p in pos:
                    pr = pos[p]
                    pnl_gross = pr["n_a"] * oa + pr["n_b"] * ob
                    # fees on both legs notional
                    fee_paid = (abs(pr["n_a"]) * oa + abs(pr["n_b"]) * ob) * fee
                    cash_amt += pnl_gross - fee_paid
                    # P&L vs entry *net* mark (near-zero for a hedge); scale by gross notional
                    # Previous formula used (net_exit / gross) - 1 and marked every trade ~-100%.
                    entry_val = pr["entry_val"]
                    entry_fee = pr.get("entry_fee", 0.0)
                    pnl = (pnl_gross - pr.get("entry_spread_val", 0.0) - fee_paid - entry_fee)
                    ret = pnl / abs(entry_val) if entry_val else 0
                    trades.append(Trade(f"{p[0]}/{p[1]}", pr["entry_dt"], str(dt.date()),
                                        float(pr.get("z_entry") or 0), 0.0, ret * 100, side,
                                        pr["gross"]))
                    del pos[p]
                elif typ == "entry" and p not in pos:
                    if halted:
                        n_cb += 1
                        continue
                    if len(pos) >= 4:
                        continue
                    gross = gross_frac * (cash_amt + sum(
                        pos[q]["n_a"] * (float(pair_data[q][0].loc[dt, "Open"]) if dt in pair_data[q][0].index else 0)
                        + pos[q]["n_b"] * (float(pair_data[q][1].loc[dt, "Open"]) if dt in pair_data[q][1].index else 0)
                        for q in pos
                    ))
                    # recompute total
                    tot = cash_amt
                    for q, pr in pos.items():
                        if dt in pair_data[q][0].index:
                            tot += pr["n_a"] * float(pair_data[q][0].loc[dt, "Open"]) + pr["n_b"] * float(pair_data[q][1].loc[dt, "Open"])
                    gross = gross_frac * tot
                    beta = est["beta"]
                    denom = oa + abs(beta) * ob
                    if denom <= 0:
                        continue
                    n_a = gross / denom
                    n_b = beta * n_a
                    if side == "long_spread":
                        # buy A short B: n_a >0, n_b should be short so if beta>0, n_b_pos is negative
                        n_b = -abs(n_b)
                        n_a = abs(n_a)
                    else:
                        # short A long B
                        n_a = -abs(n_a)
                        n_b = abs(n_b)
                    notion = abs(n_a) * oa + abs(n_b) * ob
                    fee_paid = notion * fee
                    if cash_amt < notion + fee_paid:
                        # scale down to available cash
                        scale = cash_amt / (notion + fee_paid + 1e-9)
                        if scale <= 0.05:
                            continue
                        n_a *= scale
                        n_b *= scale
                        notion *= scale
                        fee_paid = notion * fee
                    cash_amt -= (n_a * oa + n_b * ob) + fee_paid
                    # after opening, cash change is - (n_a*oa + n_b*ob) - fee
                    # For a dollar-ish hedge n_a*oa + n_b*ob may be near 0 (long+short), cash mainly pays fee and margin...
                    # In a cash backtest without short proceeds, this is a limitation.
                    # We model short proceeds as cash credit (n_b negative increases cash), so net cash out is |long|-|short|+fee
                    # That's already n_a*oa + n_b*ob if signs are opposite.
                    entry_val = abs(n_a) * oa + abs(n_b) * ob  # gross
                    pos[p] = {
                        "n_a": n_a, "n_b": n_b, "beta": beta, "side": side, "est": est,
                        "entry_dt": str(dt.date()), "entry_idx": i, "entry_val": entry_val,
                        "gross": entry_val, "entry_spread_val": n_a * oa + n_b * ob,
                        "entry_fee": fee_paid,
                        "z_entry": None, "entry_open_a": oa, "entry_open_b": ob,
                    }
            pending_actions = new_pending

        # mark to close
        tot = cash_amt
        gross_exp = 0.0
        for p, pr in pos.items():
            da, db, _ = pair_data[p]
            if dt not in da.index:
                continue
            pa, pb = float(da.loc[dt, "Close"]), float(db.loc[dt, "Close"])
            tot += pr["n_a"] * pa + pr["n_b"] * pb
            gross_exp += abs(pr["n_a"]) * pa + abs(pr["n_b"]) * pb
        eq_vals.append(tot)
        eq_dates.append(dt)
        expos.append(0.0 if tot <= 0 else gross_exp / tot)

        # decide actions for next open using close z
        # exits
        to_exit = []
        for p, pr in list(pos.items()):
            da, db, _ = pair_data[p]
            if dt not in da.index:
                continue
            pa, pb = float(da.loc[dt, "Close"]), float(db.loc[dt, "Close"])
            est = pr["est"]
            spread = pa - (est["alpha"] + est["beta"] * pb)
            z = (spread - est["mu"]) / est["sd"]
            if pr["z_entry"] is None:
                pr["z_entry"] = z
            # P&L on net spread position vs entry
            now_net = pr["n_a"] * pa + pr["n_b"] * pb
            pnl_pct = (now_net - pr["entry_spread_val"]) / pr["gross"] if pr["gross"] else 0
            age = (dt - pd.Timestamp(pr["entry_dt"])).days
            reason = None
            if abs(z) > z_stop:
                reason = "z_stop"
            elif pnl_pct <= SPREAD_LOSS:
                reason = "spread_loss"
            elif age >= TIME_STOP_DAYS:
                reason = "time_stop"
            else:
                # mean reversion: z crosses 0
                z0 = pr["z_entry"]
                if z0 is not None and ((z0 < 0 and z >= 0) or (z0 > 0 and z <= 0)):
                    reason = "z_mean"
            if reason:
                pending_actions.append(("exit", p, reason, est))

        # entries: only if this date is in an OOS window with frozen params
        for p, (da, db, ix) in pair_data.items():
            if p in pos or any(a[1] == p and a[0] == "entry" for a in pending_actions):
                continue
            if any(a[1] == p and a[0] == "exit" for a in pending_actions):
                continue
            est = params[p].get(dt)
            if not est:
                continue
            if dt not in da.index:
                continue
            pa, pb = float(da.loc[dt, "Close"]), float(db.loc[dt, "Close"])
            spread = pa - (est["alpha"] + est["beta"] * pb)
            z = (spread - est["mu"]) / est["sd"]
            if z <= -z_entry:
                pending_actions.append(("entry", p, "long_spread", est))
            elif z >= z_entry:
                pending_actions.append(("entry", p, "short_spread", est))

    ser = pd.Series(eq_vals, index=pd.DatetimeIndex(eq_dates))
    expos_s = pd.Series(expos, index=ser.index)
    extra = {"num_parameters": 5, "n_cb_blocks": n_cb, "windows": len(windows),
             "gross_frac": gross_frac, "z_entry": z_entry, "z_stop": z_stop}
    m = metrics_from_equity(name, ser, fee, trades=trades, cash0=cash0, exposure=expos_s,
                            notes="WF 3y IS / 1y OOS; residual cash 0%; short proceeds credited in cash.",
                            extra=extra)
    return m, ser, trades, window_log


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    store = download_ohlcv()
    fee = FEE_REALISTIC
    # Common start: KO/PEP, XOM/CVX, HD/LOW from 2003; V/MA from 2008-03
    start, end = "2003-01-02", "2026-11-27"
    rows = []
    out = {"generated": now_kst(), "rules": {
        "sources": ["skills/pair-trade-screener/references/trade_rules_and_reporting.md"],
        "pairs": ["KO/PEP", "XOM/CVX", "V/MA (from 2008-03)", "HD/LOW"],
        "assumptions": [
            "3y/1y walk-forward; coint/beta/mean/std frozen from IS",
            "15% gross per pair",
            "residual cash 0% (no BIL) to keep pair dates long",
            "next-open fills; CB blocks new entries only",
        ],
    }, "runs": []}

    def rec(m, eq, tag):
        ev = evaluate_skill(m)
        row = m.as_row(); row["tag"] = tag; row["skill_score"] = ev
        rows.append(row); out["runs"].append({"metrics": row, "evaluate": ev})
        return ev

    equities = {}
    for t in ["SPY", "QQQ"]:
        m, eq = buy_and_hold(store, t, fee, start, end)
        rec(m, eq, f"bh_{t}")
        equities[m.name] = eq
    bh60, eq60 = sixty_forty(store, fee, start, end)
    rec(bh60, eq60, "bh_6040")
    equities[bh60.name] = eq60
    m, eq, trades, wlog = simulate(store, fee, start, end, name="Pair trade WF official")
    rec(m, eq, "pairs_official")
    equities[m.name] = eq
    pd.DataFrame([t.__dict__ for t in trades]).to_csv(RESULTS / "pair_trades.csv", index=False)
    save_json(RESULTS / "pair_windows.json", wlog)

    m2, eq2, trades2, _ = simulate(store, FEE_STRESS, start, end, name="Pair trade WF 2x costs")
    rec(m2, eq2, "pairs_stress")

    # Robustness: z 1.5 vs 2.0, gross 0.10 vs 0.15 vs 0.20
    grid = []
    for z in (1.5, 2.0, 2.5):
        for g in (0.10, 0.15, 0.20):
            mg, eg, tg, _ = simulate(store, fee, start, end, z_entry=z, gross_frac=g,
                                     name=f"grid z={z} gross={g:.0%}")
            grid.append({**mg.as_row(), "n_trades": mg.num_trades})
    out["robustness_grid"] = grid

    # IS/OOS: official WF equity split
    mid = "2015-12-31"
    # Also a single late-start window for V/MA inclusive already handled
    # Report OOS-only by slicing equity (not a separate sim)
    if not eq.empty:
        oos = eq.loc["2016-01-01":]
        if len(oos) > 5:
            # rebase
            oos_e = CASH0 * (oos / oos.iloc[0])
            mo = metrics_from_equity("Pair trade WF equity sliced 2016+ (illustrative)", oos_e, fee,
                                     trades=[t for t in trades if t.entry_time >= "2016-01-01"],
                                     notes="Sliced from stitched WF equity; not an independent sim.")
            rec(mo, oos_e, "pairs_oos_slice")

    pd.DataFrame({k: v for k, v in equities.items()}).to_csv(RESULTS / "pair_equities.csv")
    pd.DataFrame(rows).to_csv(RESULTS / "pair_metrics.csv", index=False)
    save_json(RESULTS / "pair_results.json", out)
    print(pd.DataFrame(rows)[["name", "start", "cagr_pct", "max_drawdown_pct", "sharpe", "num_trades"]].to_string(index=False))
    print("wrote pair_results.json")


if __name__ == "__main__":
    main()
