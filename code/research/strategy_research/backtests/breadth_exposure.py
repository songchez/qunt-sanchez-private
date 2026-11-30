#!/usr/bin/env python3
"""Breadth exposure-band backtest (FREE PROXY, not the TraderMonty 6-component score).

Skill source for the *exposure bands*:
  skills/market-breadth-analyzer/references/breadth_analysis_methodology.md
    80-100 Strong -> 90-100% equity
    60-79  Healthy -> 75-90%
    40-59  Neutral -> 60-75%
    20-39  Weakening -> 40-60%
    0-19   Critical -> 25-40%
  We map the proxy score to the MIDPOINT of each band:
    95 / 82.5 / 67.5 / 50 / 32.5 percent equity.

Proxy (added, labeled):
  Score = 100 * (0.5 * % of 9 sector SPDRs above their 200-day SMA
                 + 0.5 * % of 9 sector SPDRs above their 50-day SMA).
  Sector SPDRs: XLK XLF XLV XLY XLP XLE XLI XLB XLU (history from 1998-12).
  This is NOT the pack's official 6-component TraderMonty CSV score.

Added stop/drawdown rule (NOT in the skill — stated as added):
  If the equity sleeve (SPY) closes 12% below its trailing peak since the
  last time exposure was strictly above 25%, cut target equity exposure to
  25% (the band floor) until SPY closes back above its 50-day SMA.
  Residual sleeve is BIL after 2007-05-30, else 0% cash.

Signals at close, fills next open. Circuit breaker blocks exposure increases.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (
    CASH0, FEE_REALISTIC, FEE_STRESS, CircuitBreaker, TICKERS,
    download_ohlcv, load_ticker, metrics_from_equity, buy_and_hold, sixty_forty,
    now_kst, save_json, evaluate_skill, RESULTS,
)

SECTORS = TICKERS["sectors"]
BANDS = [  # (lo, hi, mid_exposure)
    (80, 100.0001, 0.95),
    (60, 80, 0.825),
    (40, 60, 0.675),
    (20, 40, 0.50),
    (0, 20, 0.325),
]
ADDED_TRAIL = 0.12


def score_and_target(store, start, end) -> pd.DataFrame:
    frames = {t: load_ticker(store, t) for t in SECTORS}
    idx = None
    for t, df in frames.items():
        idx = df.index if idx is None else idx.intersection(df.index)
    idx = idx[(idx >= pd.Timestamp("1998-12-22")) & (idx <= pd.Timestamp(end))]
    above200 = []
    above50 = []
    for t, df in frames.items():
        c = df["Close"].reindex(idx)
        a200 = (c > c.rolling(200, min_periods=200).mean()).astype(float)
        a50 = (c > c.rolling(50, min_periods=50).mean()).astype(float)
        above200.append(a200)
        above50.append(a50)
    p200 = pd.concat(above200, axis=1).mean(axis=1)
    p50 = pd.concat(above50, axis=1).mean(axis=1)
    score = 100 * (0.5 * p200 + 0.5 * p50)
    tgt = pd.Series(index=score.index, dtype=float)
    for lo, hi, mid in BANDS:
        m = (score >= lo) & (score < hi)
        tgt[m] = mid
    out = pd.DataFrame({"score": score, "pct_above_200": p200, "pct_above_50": p50, "target": tgt}, index=idx)
    return out.loc[start:end]


def simulate(store, fee, start, end, cash0=CASH0, use_cb=True, use_added_stop=True,
             band_mids=None, added_trail=ADDED_TRAIL, name="Breadth proxy"):
    meta = score_and_target(store, "1999-01-01", end)
    spy = load_ticker(store, "SPY")
    bil = load_ticker(store, "BIL") if "BIL" in store else None
    idx = meta.index.intersection(spy.index)
    idx = idx[(idx >= pd.Timestamp(start)) & (idx <= pd.Timestamp(end))]
    meta = meta.reindex(idx)
    # drop warmup NaNs
    idx = idx[meta["target"].notna()]
    meta = meta.loc[idx]
    spy = spy.loc[:idx[-1]]

    cash_amt = cash0
    sh_e = 0.0
    sh_c = 0.0
    pending = None
    stopped = False
    peak = None
    eq, dts, expos, scores = [], [], [], []
    n_inc = n_dec = n_stop = n_cb = 0
    cb = CircuitBreaker()
    mids = band_mids or {b[0]: b[2] for b in BANDS}

    for i, dt in enumerate(idx):
        oe = float(spy.loc[dt, "Open"])
        ce = float(spy.loc[dt, "Close"])
        has_cash = bil is not None and dt in bil.index
        oc = float(bil.loc[dt, "Open"]) if has_cash else 1.0
        cc = float(bil.loc[dt, "Close"]) if has_cash else 1.0

        tgt = float(meta.loc[dt, "target"])
        # added stop check uses prior close peak; applied to pending after mark
        if pending is not None:
            total = cash_amt + sh_e * oe + (sh_c * oc if has_cash else 0.0)
            halted = False
            if use_cb and eq:
                halted, _ = cb.halted_new_entries(pd.Series(eq, index=dts), dts[-1])
            w = 0.0 if stopped else pending
            cur = (sh_e * oe / total) if total > 0 else 0
            if halted and w > cur + 1e-9:
                w = cur
                n_cb += 1
            te = w * total
            de = te - sh_e * oe
            if abs(de) > 1.0:
                fee_paid = abs(de) * fee
                rest = total - fee_paid - te
                if de > 0 and sh_e == 0:
                    n_inc += 1
                elif de > 0:
                    n_inc += 1
                else:
                    n_dec += 1
                sh_e = te / oe if oe else 0
                if has_cash and rest > 0:
                    sh_c = rest / oc
                    cash_amt = 0.0
                else:
                    sh_c = 0.0
                    cash_amt = max(rest, 0.0)
            pending = None

        tot = cash_amt + sh_e * ce + (sh_c * cc if has_cash else 0.0)
        eq.append(tot); dts.append(dt)
        expos.append(0 if tot <= 0 else sh_e * ce / tot)
        scores.append(float(meta.loc[dt, "score"]) if pd.notna(meta.loc[dt, "score"]) else np.nan)

        if sh_e > 0:
            peak = ce if peak is None else max(peak, ce)
        if use_added_stop and peak is not None and sh_e > 0 and ce <= peak * (1 - added_trail):
            stopped = True
            n_stop += 1
            pending = 0.25  # floor of Critical band
        else:
            sma50 = spy["Close"].rolling(50, min_periods=50).mean()
            if stopped and pd.notna(sma50.loc[dt]) and ce > float(sma50.loc[dt]):
                stopped = False
                peak = ce
            pending = 0.25 if stopped else tgt

    ser = pd.Series(eq, index=pd.DatetimeIndex(dts))
    expos_s = pd.Series(expos, index=ser.index)
    extra = {"n_increases": n_inc, "n_decreases": n_dec, "n_added_stops": n_stop,
             "n_cb_blocks": n_cb, "num_parameters": 3, "added_trail_pct": added_trail * 100}
    m = metrics_from_equity(name, ser, fee, trades=[], cash0=cash0, exposure=expos_s,
                            notes="FREE PROXY of 9 sector ETFs; added 12% SPY-sleeve trail to 25% until >50SMA. Midpoints of skill bands.",
                            extra=extra)
    m.num_trades = n_inc + n_stop
    m.extra["policy_actions"] = n_inc + n_dec + n_stop
    log = pd.DataFrame({"equity": ser, "exposure": expos_s, "score": pd.Series(scores, index=ser.index)})
    return m, ser, log


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    store = download_ohlcv()
    fee = FEE_REALISTIC
    # 200d warmup from 1998-12-22 -> start ~1999-10, use 2000-01-03; 60/40 needs IEF 2002-07
    # Primary window from 2003-01-02 to share 60/40 + long history
    start, end = "2003-01-02", "2026-11-27"
    mid, oos = "2015-12-31", "2016-01-01"
    rows = []
    equities = {}
    out = {"generated": now_kst(), "rules": {
        "sources": ["skills/market-breadth-analyzer/references/breadth_analysis_methodology.md"],
        "proxy": "0.5 * pct(sector ETFs > SMA200) + 0.5 * pct(> SMA50), 9 SPDRs",
        "added_rule": "12% trailing peak on SPY sleeve cuts exposure to 25% until SPY close > 50-SMA",
        "band_midpoints": [0.95, 0.825, 0.675, 0.50, 0.325],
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

    m, eq, log = simulate(store, fee, start, end, name="Breadth proxy official+added stop")
    rec(m, eq, "breadth")
    log.to_csv(RESULTS / "breadth_log.csv")

    m_is, eq_is, _ = simulate(store, fee, start, mid, name="Breadth proxy IS")
    rec(m_is, eq_is, "breadth_is")
    m_oos, eq_oos, _ = simulate(store, fee, oos, end, name="Breadth proxy OOS")
    rec(m_oos, eq_oos, "breadth_oos")
    m2, eq2, _ = simulate(store, FEE_STRESS, start, end, name="Breadth proxy 2x costs")
    rec(m2, eq2, "breadth_stress")
    # no added stop (skill bands only)
    m_ns, eq_ns, _ = simulate(store, fee, start, end, use_added_stop=False, name="Breadth proxy bands only (no added stop)")
    rec(m_ns, eq_ns, "breadth_nostop")

    grid = []
    for trail in (0.08, 0.12, 0.16):
        mg, eg, _ = simulate(store, fee, start, end, added_trail=trail, name=f"grid trail={trail:.0%}")
        grid.append(mg.as_row())
    out["robustness_grid"] = grid

    pd.DataFrame(equities).to_csv(RESULTS / "breadth_equities.csv")
    pd.DataFrame(rows).to_csv(RESULTS / "breadth_metrics.csv", index=False)
    save_json(RESULTS / "breadth_results.json", out)
    print(pd.DataFrame(rows)[["name", "start", "cagr_pct", "max_drawdown_pct", "sharpe", "num_trades"]].to_string(index=False))
    print("wrote breadth_results.json")


if __name__ == "__main__":
    main()
