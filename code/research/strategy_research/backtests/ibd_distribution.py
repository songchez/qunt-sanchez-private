#!/usr/bin/env python3
"""IBD distribution-day exposure policy backtest.

Rule sources (do not invent):
  skills/ibd-distribution-day-monitor/references/ibd_distribution_methodology.md
  skills/ibd-distribution-day-monitor/references/tqqq_exposure_policy.md
  skills/drawdown-circuit-breaker/references/circuit_breaker_framework.md

Assumptions (labeled, not in the skill):
  - Residual sleeve is BIL when the date is on/after BIL inception (2007-05-30),
    otherwise 0% cash.
  - base_trailing_stop_pct = 12%. The skill requires a user base and then
    applies min(base, policy cap). 12% is a stated assumption so the policy
    caps bind at CAUTION+ for TQQQ and at HIGH/SEVERE for QQQ.
  - Signals at the close; fills at the next open (no look-ahead).
  - Early-close volume reference substitution is not implemented (no exchange
    calendar in this run); volume is compared to the prior session.
  - MA filter for SEVERE uses close < 21-EMA AND close < 50-SMA, matching the
    flag name market_below_21ema_or_50ma. The skill text also says "when both
    MAs are below the latest close" (the opposite); we follow the flag name
    and note the conflict.
  - Circuit breaker uses mark-to-market equity returns as a proxy for realized
    P&L and only blocks exposure *increases*.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (
    CASH0, FEE_REALISTIC, FEE_STRESS, CircuitBreaker, Trade, Metrics,
    download_ohlcv, load_ticker, metrics_from_equity, buy_and_hold, sixty_forty,
    now_kst, save_json, evaluate_skill, RESULTS,
)

# Official defaults
DECLINE = -0.002
EXPIRE = 25
INVALIDATION = 0.05
BASE_TRAIL = 0.12  # assumption

# QQQ/SPY/IWM policy (tqqq_exposure_policy.md "QQQ" table)
QQQ_EXPOSURE = {"NORMAL": 1.00, "CAUTION": 1.00, "HIGH": 0.75, "SEVERE": 0.50}
QQQ_TRAIL_CAP = {"NORMAL": None, "CAUTION": 0.08, "HIGH": 0.06, "SEVERE": 0.05}

# TQQQ policy
TQQQ_EXPOSURE = {"NORMAL": 1.00, "CAUTION": 0.75, "HIGH": 0.50, "SEVERE": 0.25}
TQQQ_TRAIL_CAP = {"NORMAL": None, "CAUTION": 0.07, "HIGH": 0.05, "SEVERE": 0.03}


def ema(s: pd.Series, span: int) -> pd.Series:
    return s.ewm(span=span, adjust=False, min_periods=span).mean()


def classify_risk(d5, d15, d25, below_mas: bool) -> str:
    # ibd_distribution_methodology.md cluster table
    if d25 >= 6 or d15 >= 4 or (below_mas and d25 >= 5):
        return "SEVERE"
    if d25 >= 5 or d15 >= 3 or d5 >= 2:
        return "HIGH"
    if d25 >= 3:
        return "CAUTION"
    return "NORMAL"


def dd_series(df: pd.DataFrame, decline=DECLINE, expire=EXPIRE, inv=INVALIDATION) -> pd.DataFrame:
    close = df["Close"].to_numpy(float)
    high = df["High"].to_numpy(float)
    vol = df["Volume"].to_numpy(float)
    n = len(df)
    ret = np.full(n, np.nan)
    ret[1:] = close[1:] / close[:-1] - 1.0
    is_dd = (ret <= decline) & (np.concatenate([[False], vol[1:] > vol[:-1]]))
    d5 = np.zeros(n, int)
    d15 = np.zeros(n, int)
    d25 = np.zeros(n, int)
    active = []  # list of (idx, close)
    for i in range(n):
        # invalidate / expire existing using today's high (after the DD day)
        still = []
        for j, c0 in active:
            age = i - j
            if age > expire:
                continue
            if i > j and high[i] >= c0 * (1.0 + inv):
                continue
            still.append((j, c0))
        active = still
        if i >= 1 and bool(is_dd[i]):
            active.append((i, close[i]))
        a5 = a15 = a25 = 0
        for j, _ in active:
            age = i - j
            if 0 <= age <= 5:
                a5 += 1
            if 0 <= age <= 15:
                a15 += 1
            if 0 <= age <= expire:
                a25 += 1
        d5[i], d15[i], d25[i] = a5, a15, a25
    out = pd.DataFrame({"d5": d5, "d15": d15, "d25": d25, "is_dd": is_dd}, index=df.index)
    out["ema21"] = ema(df["Close"], 21)
    out["sma50"] = df["Close"].rolling(50, min_periods=50).mean()
    out["below_mas"] = (df["Close"] < out["ema21"]) & (df["Close"] < out["sma50"])
    out["risk"] = [
        classify_risk(int(out.d5.iloc[i]), int(out.d15.iloc[i]), int(out.d25.iloc[i]),
                      bool(out.below_mas.iloc[i]) if pd.notna(out.ema21.iloc[i]) and pd.notna(out.sma50.iloc[i]) else False)
        if i >= 50 else "NORMAL"
        for i in range(n)
    ]
    return out


def simulate_policy(
    asset: pd.DataFrame,
    cash: pd.DataFrame | None,
    risk: pd.Series,
    exposure_map: dict,
    trail_cap: dict,
    fee: float,
    start: str,
    end: str,
    cash0: float = CASH0,
    use_cb: bool = True,
    base_trail: float = BASE_TRAIL,
    name: str = "ibd",
) -> tuple[Metrics, pd.Series, pd.DataFrame]:
    idx = asset.index.intersection(risk.index)
    idx = idx[(idx >= pd.Timestamp(start)) & (idx <= pd.Timestamp(end))]
    # Do not require BIL on every date: before BIL inception the residual sleeve is 0% cash.
    # need prior bar for first fill
    asset = asset.loc[:idx[-1]]
    risk = risk.reindex(asset.index).ffill()

    # target equity weight decided at close, executed next open
    target = risk.map(exposure_map).astype(float)
    cap = risk.map(lambda r: trail_cap.get(r))
    trail = cap.map(lambda c: base_trail if c is None else min(base_trail, c))

    # Restrict to test window but keep one warmup day before start for signal
    pre = asset.index[asset.index < idx[0]]
    run_idx = asset.index[(asset.index >= (pre[-1] if len(pre) else idx[0])) & (asset.index <= idx[-1])]

    cash_amt = cash0
    sh_a = 0.0
    sh_c = 0.0
    peak = None
    stopped = False
    pending_w = None
    eq = []
    eq_dates = []
    exp = []
    trades: list[Trade] = []
    entry_px = None
    entry_dt = None
    entry_sh = 0.0
    n_inc = n_dec = n_stop = n_cb_block = 0
    cb = CircuitBreaker()
    eq_so_far = []
    eq_so_far_dates = []

    for i, dt in enumerate(run_idx):
        if dt < idx[0]:
            # warmup: only set pending from today's close
            pending_w = float(target.loc[dt])
            peak = float(asset.loc[dt, "Close"])
            continue
        oa = float(asset.loc[dt, "Open"])
        ca = float(asset.loc[dt, "Close"])
        ha = float(asset.loc[dt, "High"])
        la = float(asset.loc[dt, "Low"])
        if cash is not None and dt in cash.index:
            oc = float(cash.loc[dt, "Open"])
            cc = float(cash.loc[dt, "Close"])
            has_cash = oc > 0 and np.isfinite(oc)
        else:
            oc, cc, has_cash = 1.0, 1.0, False

        # execute pending target at open
        if pending_w is not None:
            total = cash_amt + sh_a * oa + (sh_c * oc if has_cash else 0.0)
            # circuit breaker: block increases only
            halted = False
            reason = ""
            if use_cb and eq_so_far:
                halted, reason = cb.halted_new_entries(pd.Series(eq_so_far, index=eq_so_far_dates), eq_so_far_dates[-1])
            w = pending_w
            if stopped:
                w = 0.0
            cur_w_approx = (sh_a * oa / total) if total > 0 else 0.0
            if halted and w > cur_w_approx + 1e-6:
                w = cur_w_approx
                n_cb_block += 1
            te = w * total
            de = te - sh_a * oa
            if abs(de) > 1.0:
                fee_paid = abs(de) * fee
                if has_cash:
                    # remainder after trade and fee goes to cash sleeve
                    rest = total - fee_paid - te
                    if sh_a == 0 and de > 0:
                        n_inc += 1
                        entry_px = oa
                        entry_dt = dt
                        peak = oa
                        stopped = False
                    elif de < 0:
                        n_dec += 1
                    sh_a = te / oa
                    if rest > 0 and oc > 0:
                        sh_c = rest / oc
                        cash_amt = 0.0
                    else:
                        sh_c = 0.0
                        cash_amt = max(rest, 0.0)
                else:
                    rest = total - fee_paid - te
                    if sh_a == 0 and de > 0:
                        n_inc += 1
                        entry_px = oa
                        entry_dt = dt
                        peak = oa
                        stopped = False
                    elif de < 0:
                        n_dec += 1
                    sh_a = te / oa
                    sh_c = 0.0
                    cash_amt = max(rest, 0.0)
                if sh_a <= 1e-12 and entry_px is not None:
                    # closed
                    ret = (oa / entry_px - 1) * 100
                    trades.append(Trade(asset.attrs.get("ticker", "asset") if False else "asset",
                                        str(pd.Timestamp(entry_dt).date()), str(dt.date()),
                                        float(entry_px), oa, ret, "rebalance_exit", sh_a))
                    entry_px = None
            pending_w = None

        # mark
        mv_c = (sh_c * cc if has_cash else 0.0)
        total_c = cash_amt + sh_a * ca + mv_c
        eq.append(total_c)
        eq_dates.append(dt)
        exp.append(0.0 if total_c <= 0 else (sh_a * ca) / total_c)
        eq_so_far.append(total_c)
        eq_so_far_dates.append(dt)

        # update trailing peak and stop (on close)
        if sh_a > 0:
            if peak is None:
                peak = ca
            peak = max(peak, ca)
            tstop = peak * (1.0 - float(trail.loc[dt]))
            if ca <= tstop:
                # flatten next open
                pending_w = 0.0
                stopped = True
                n_stop += 1
            else:
                pending_w = float(target.loc[dt])
        else:
            peak = None
            # re-entry only if not stopped, or if risk returned to NORMAL
            if stopped and str(risk.loc[dt]) != "NORMAL":
                pending_w = 0.0
            else:
                if str(risk.loc[dt]) == "NORMAL":
                    stopped = False
                pending_w = 0.0 if stopped else float(target.loc[dt])

    ser = pd.Series(eq, index=pd.DatetimeIndex(eq_dates))
    expos = pd.Series(exp, index=ser.index)
    extra = {
        "n_increases": n_inc,
        "n_decreases": n_dec,
        "n_trail_stops": n_stop,
        "n_cb_blocks": n_cb_block,
        "num_parameters": 4,
        "base_trailing_stop_pct": base_trail * 100,
    }
    # count exposure changes as trades for sample-size rule
    # also include trail stops
    # Build synthetic trades from exposure changes already partially in trades
    m = metrics_from_equity(
        name, ser, fee, trades=trades, cash0=cash0, exposure=expos,
        notes=f"base_trail={base_trail:.0%} (assumption); CB={'on' if use_cb else 'off'}; stops={n_stop}; cb_blocks={n_cb_block}",
        extra=extra,
    )
    # Override num_trades to count exposure-change events + stops (closer to 'decisions')
    # Keep both: closed round-trips in trades, and policy actions
    m.num_trades = max(m.num_trades, n_inc + n_stop)
    m.extra["policy_actions"] = n_inc + n_dec + n_stop
    log = pd.DataFrame({"equity": ser, "equity_exposure": expos, "risk": risk.reindex(ser.index)})
    return m, ser, log


def run_one(store, ticker, fee, start, end, use_tqqq=False, use_cb=True,
            decline=DECLINE, expire=EXPIRE, name=None):
    asset = load_ticker(store, ticker)
    bil = load_ticker(store, "BIL") if "BIL" in store else None
    stats = dd_series(asset, decline=decline, expire=expire)
    exp_map = TQQQ_EXPOSURE if use_tqqq else QQQ_EXPOSURE
    caps = TQQQ_TRAIL_CAP if use_tqqq else QQQ_TRAIL_CAP
    label = name or f"IBD-DD {ticker}" + (" (3x leverage policy)" if use_tqqq else "")
    return simulate_policy(asset, bil, stats["risk"], exp_map, caps, fee, start, end,
                           use_cb=use_cb, name=label)


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    store = download_ohlcv()
    rows = []
    equities = {}
    fee = FEE_REALISTIC
    # Common window: IWM from 2000-05, 50-day warmup, BIL from 2007 optional
    # Use 2003-01-01 for QQQ/SPY (after 50d), IWM same if available.
    start, end = "2003-01-02", "2026-11-27"
    mid = "2015-12-31"
    oos_start = "2016-01-01"

    out = {"generated": now_kst(), "rules": {
        "sources": [
            "skills/ibd-distribution-day-monitor/references/ibd_distribution_methodology.md",
            "skills/ibd-distribution-day-monitor/references/tqqq_exposure_policy.md",
        ],
        "assumptions": [
            "base_trailing_stop_pct=12%",
            "cash sleeve=BIL after 2007-05-30 else 0% cash",
            "SEVERE MA filter = close below both 21EMA and 50SMA (flag name)",
            "fills at next open",
            "circuit breaker MTM proxy; blocks exposure increases only",
        ],
        "fee_realistic": fee,
        "fee_stress": FEE_STRESS,
    }, "runs": []}

    def record(m: Metrics, eq: pd.Series, tag: str):
        ev = evaluate_skill(m)
        row = m.as_row()
        row["tag"] = tag
        row["skill_score"] = ev
        rows.append(row)
        equities[m.name] = eq
        out["runs"].append({"metrics": row, "evaluate": ev})
        return m

    # Benchmarks on QQQ window
    for t in ["SPY", "QQQ", "IWM"]:
        m, eq = buy_and_hold(store, t, fee, start, end)
        record(m, eq, f"bh_{t}")
    m, eq = sixty_forty(store, fee, start, end)
    record(m, eq, "bh_6040")

    # Official policy
    for t in ["QQQ", "SPY", "IWM"]:
        m, eq, log = run_one(store, t, fee, start, end, use_tqqq=False)
        record(m, eq, f"ibd_{t}")
        log.to_csv(RESULTS / f"ibd_{t}_log.csv")
        # IS / OOS official
        m_is, eq_is, _ = run_one(store, t, fee, start, mid, use_tqqq=False, name=f"IBD-DD {t} IS")
        record(m_is, eq_is, f"ibd_{t}_is")
        m_oos, eq_oos, _ = run_one(store, t, fee, oos_start, end, use_tqqq=False, name=f"IBD-DD {t} OOS")
        record(m_oos, eq_oos, f"ibd_{t}_oos")
        # 2x costs
        m2, eq2, _ = run_one(store, t, FEE_STRESS, start, end, use_tqqq=False, name=f"IBD-DD {t} 2x costs")
        record(m2, eq2, f"ibd_{t}_stress")

    # TQQQ — separate, flagged 3x
    t_start = "2010-04-15"  # after 50d warmup from 2010-02-11
    m, eq = buy_and_hold(store, "TQQQ", fee, t_start, end)
    record(m, eq, "bh_TQQQ")
    m, eq, log = run_one(store, "TQQQ", fee, t_start, end, use_tqqq=True,
                         name="IBD-DD TQQQ (3x leverage policy)")
    record(m, eq, "ibd_TQQQ")
    log.to_csv(RESULTS / f"ibd_TQQQ_log.csv")
    m2, eq2, _ = run_one(store, "TQQQ", FEE_STRESS, t_start, end, use_tqqq=True,
                         name="IBD-DD TQQQ (3x) 2x costs")
    record(m2, eq2, "ibd_TQQQ_stress")
    m_oos, eq_oos, _ = run_one(store, "TQQQ", fee, oos_start, end, use_tqqq=True,
                               name="IBD-DD TQQQ (3x) OOS")
    record(m_oos, eq_oos, "ibd_TQQQ_oos")

    # Robustness grid on QQQ full sample (CAGR/MDD only)
    grid = []
    for dec in (-0.0015, -0.002, -0.0025):
        for exp in (20, 25, 30):
            m, eq, _ = run_one(store, "QQQ", fee, start, end, decline=dec, expire=exp,
                               name=f"grid QQQ dec={abs(dec)*100:.2f}% exp={exp}")
            grid.append(m.as_row())
    out["robustness_grid_qqq"] = grid

    # Save equity curves
    eqdf = pd.DataFrame({k: v for k, v in equities.items()})
    eqdf.to_csv(RESULTS / "ibd_equities.csv")
    pd.DataFrame(rows).to_csv(RESULTS / "ibd_metrics.csv", index=False)
    save_json(RESULTS / "ibd_results.json", out)
    print(pd.DataFrame(rows)[["name", "start", "cagr_pct", "max_drawdown_pct", "sharpe", "num_trades"]].to_string(index=False))
    print("wrote", RESULTS / "ibd_results.json")


if __name__ == "__main__":
    main()
