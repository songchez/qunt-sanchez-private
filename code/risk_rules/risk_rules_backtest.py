"""Backtest core/satellite risk-management rules (modes A–D).

Reads weights from holdings.local.json (gitignored) or --holdings.
Does not place orders. Current-position exit flags are written only to
current_exit_flags.csv, which is gitignored.
"""
from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

HERE = Path(__file__).resolve().parent
OUT = HERE / "reports"
RF = 0.0


def load_holdings(path: Path) -> dict[str, float]:
    snap = json.loads(path.read_text())
    items = snap["items"]
    w = {i["symbol"]: float(i["weight"]) for i in items}
    if not w:
        raise SystemExit(f"no items in {path}")
    return w, snap


def atr_series(high, low, close, n=14):
    pc = close.shift()
    tr = pd.concat([high - low, (high - pc).abs(), (low - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def metrics(eq):
    r = eq.pct_change().dropna()
    yrs = len(r) / 252
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1
    vol = r.std() * np.sqrt(252)
    sh = (r.mean() * 252 - RF) / vol if vol > 0 else np.nan
    dd = (eq / eq.cummax() - 1).min()
    yr = eq.resample("YE").last()
    yr = pd.concat([eq.iloc[:1], yr]).pct_change().dropna()
    return dict(
        CAGR=cagr, MaxDD=dd, Vol=vol, Sharpe=sh,
        WorstYear=yr.min(), WorstYearLabel=int(yr.idxmin().year),
    )


def build_windows(close, names, long_start="2011-01-03", min_recent=252):
    """Split names by history length. Does not hard-code a personal book."""
    long, recent = [], []
    start = pd.Timestamp(long_start)
    for n in names:
        s = close[n].dropna()
        if s.empty:
            continue
        if s.index[0] <= start:
            long.append(n)
        if len(s) >= min_recent:
            recent.append(n)
    windows = {}
    if long:
        windows["long_2011_2026"] = (long, long_start, None)
    if recent:
        windows["recent"] = (recent, str(max(close[n].dropna().index[0] for n in recent).date()), None)
    return windows


def run(C, H, L, ATR, MA, W0, names, start, end, mode, stop=None, ma=200, core="SPY",
        cost=0.001, cb=False, core_w=0.65, cap=0.20):
    """A buy&hold | B per-name stops | C core-satellite | D = C + circuit breaker."""
    idx = C.loc[start:end].index
    px = C.loc[idx]
    w = pd.Series({n: W0[n] for n in names})
    w = w / w.sum()
    if mode == "A":
        tgt = w.copy()
        sat = 1.0
    else:
        sat = 1.0 if mode == "B" else 1 - core_w
        tgt = (w * sat).clip(upper=cap)
    excess = sat - tgt.sum()
    assets = list(names) + ["SPY", "QQQ", "CASH"]
    v = pd.Series(0.0, index=assets)
    for n in names:
        v[n] = tgt[n]
    v["SPY"] += excess
    if mode in ("C", "D"):
        v[core] += core_w
    v *= (1 - cost)
    ret = px[[a for a in assets if a != "CASH"]].pct_change().fillna(0)
    ret["CASH"] = 0.0
    instock = {n: True for n in names}
    peak = {n: px[n].iloc[0] for n in names}
    trades = stops = reentries = 0
    eqs, exposure = [], []
    cbstate = 0
    eqpeak = 1.0
    cb_days = 0
    month = idx[0].month
    for k, d in enumerate(idx):
        if k > 0:
            v = v * (1 + ret.loc[d, assets])
        eq = v.sum()
        eqpeak = max(eqpeak, eq)
        dd = eq / eqpeak - 1
        if cb:
            if dd <= -0.15:
                cbstate = 2
            elif dd <= -0.10:
                cbstate = max(cbstate, 1)
            if cbstate == 2 and dd > -0.10:
                cbstate = 1
            if cbstate >= 1 and dd > -0.05:
                cbstate = 0
            cb_days += cbstate > 0
        if mode != "A":
            for n in names:
                p = px.at[d, n]
                if instock[n]:
                    peak[n] = max(peak[n], p)
                    lvl = peak[n] - 3 * ATR[n].get(d, np.nan) if stop == "atr3" else peak[n] * (1 - stop)
                    if p < lvl:
                        amt = v[n]
                        v[n] = 0
                        v["SPY"] += amt * (1 - 2 * cost)
                        instock[n] = False
                        trades += 2
                        stops += 1
                else:
                    m = MA[ma].at[d, n]
                    if (not np.isnan(m)) and p > m and cbstate == 0:
                        instock[n] = True
                        peak[n] = p
                        reentries += 1
                        want = min(v["SPY"], tgt[n] * eq * (0.5 if cbstate == 2 else 1))
                        v["SPY"] -= want
                        v[n] += want * (1 - 2 * cost)
                        trades += 2
            if d.month != month:
                month = d.month
                sf = 0.5 if cbstate == 2 else 1.0
                new = pd.Series(0.0, index=assets)
                for n in names:
                    if instock[n]:
                        new[n] = tgt[n] * sf * eq
                    else:
                        new["SPY"] += tgt[n] * sf * eq
                new["SPY"] += excess * sf * eq
                if mode in ("C", "D"):
                    new[core] += core_w * eq
                new["CASH"] += eq - new.sum()
                if cbstate >= 1:
                    for n in names:
                        if new[n] > v[n]:
                            new["CASH"] += new[n] - v[n]
                            new[n] = v[n]
                turn = (new - v).abs().sum() / 2
                if turn > 1e-4 * eq:
                    trades += int(((new - v).abs() > 1e-4 * eq).sum())
                v = new
                v["CASH"] -= turn * 2 * cost
        eqs.append(v.sum())
        exposure.append(sum(instock.values()) / len(names))
    eqs = pd.Series(eqs, index=idx)
    m = metrics(eqs)
    m.update(
        trades=trades, stop_exits=stops, reentries=reentries,
        time_in_stocks=float(np.mean(exposure)) if mode != "A" else 1.0,
        cb_active_days_pct=cb_days / len(idx),
    )
    return eqs, m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdings", default="", help="holdings JSON (default: holdings.local.json, else holdings.example.json)")
    args = ap.parse_args()
    path = Path(args.holdings) if args.holdings else (
        HERE / "holdings.local.json" if (HERE / "holdings.local.json").exists() else HERE / "holdings.example.json"
    )
    W0, snap = load_holdings(path)
    print("using", path)
    ALL = list(W0) + ["SPY", "QQQ"]
    raw = yf.download(ALL, period="max", auto_adjust=True, progress=False)
    C, H, L = raw["Close"], raw["High"], raw["Low"]
    ATR = {t: atr_series(H[t], L[t], C[t]) for t in W0}
    MA = {n: C.rolling(n).mean() for n in (50, 200)}

    WIN = build_windows(C, list(W0))
    STOPS = [0.15, 0.20, 0.25, "atr3"]
    MAS = [50, 200]
    rows, curves = [], {}
    OUT.mkdir(exist_ok=True)
    for wn, (names, s, e) in WIN.items():
        eqA, mA = run(C, H, L, ATR, MA, W0, names, s, e, "A")
        rows.append(dict(window=wn, strategy="A_buyhold", stop="-", ma="-", core="-", cost=0.001, **mA))
        curves[(wn, "A")] = eqA
        for cost in [0.001, 0.002, 0.003]:
            for st, ma in itertools.product(STOPS, MAS):
                for mode, core, cb in [
                    ("B", "-", False), ("C", "SPY", False), ("C", "QQQ", False),
                    ("D", "SPY", True), ("D", "QQQ", True),
                ]:
                    if cost != 0.001 and not (st == 0.20 and ma == 200):
                        continue
                    eq, m = run(
                        C, H, L, ATR, MA, W0, names, s, e, mode,
                        stop=st, ma=ma, core=core if core != "-" else "SPY", cost=cost, cb=cb,
                    )
                    rows.append(dict(window=wn, strategy=f"{mode}", stop=str(st), ma=ma, core=core, cost=cost, **m))
                    if cost == 0.001 and st == 0.20 and ma == 200 and core in ("-", "SPY"):
                        curves[(wn, mode)] = eq
        for b in ["SPY", "QQQ"]:
            eq = C[b].loc[s:e]
            eq = eq / eq.iloc[0]
            m = metrics(eq)
            m.update(trades=1, stop_exits=0, reentries=0, time_in_stocks=1.0, cb_active_days_pct=0)
            rows.append(dict(window=wn, strategy=f"bench_{b}", stop="-", ma="-", core="-", cost=0, **m))

    df = pd.DataFrame(rows)
    df.to_csv(OUT / "risk_rules_results.csv", index=False)

    wf = []
    if "long_2011_2026" in WIN:
        names = WIN["long_2011_2026"][0]
        for mode, core, cb in [("B", "SPY", False), ("C", "SPY", False), ("C", "QQQ", False), ("D", "SPY", True)]:
            best = None
            for st, ma in itertools.product(STOPS, MAS):
                _, m = run(C, H, L, ATR, MA, W0, names, "2011-01-03", "2018-12-31", mode, stop=st, ma=ma, core=core, cb=cb)
                if best is None or m["Sharpe"] > best[2]["Sharpe"]:
                    best = (st, ma, m)
            _, mo = run(C, H, L, ATR, MA, W0, names, "2019-01-02", None, mode, stop=best[0], ma=best[1], core=core, cb=cb)
            _, mA = run(C, H, L, ATR, MA, W0, names, "2019-01-02", None, "A")
            wf.append(dict(
                mode=mode, core=core, best_stop=str(best[0]), best_ma=best[1],
                IS_Sharpe=best[2]["Sharpe"], OOS_Sharpe=mo["Sharpe"],
                OOS_CAGR=mo["CAGR"], OOS_MaxDD=mo["MaxDD"],
                OOS_A_Sharpe=mA["Sharpe"], OOS_A_CAGR=mA["CAGR"], OOS_A_MaxDD=mA["MaxDD"],
            ))
        pd.DataFrame(wf).to_csv(OUT / "walkforward.csv", index=False)

    # Exit flags for the current snapshot — local only (gitignored).
    flags = []
    items = {i["symbol"]: i for i in snap["items"]}
    for t, it in items.items():
        if t not in C.columns:
            continue
        c = C[t].dropna()
        n = len(c)
        last = it.get("last_price") or (float(c.iloc[-1]) if n else None)
        if last is None or n == 0:
            continue
        hi = c.iloc[-252:].max() if n else last
        a = ATR[t].dropna() if t in ATR else pd.Series(dtype=float)
        row = dict(
            symbol=t, name=it.get("name", t), weight=it.get("weight"),
            days_history=n, last=last, high_252d=float(hi),
            dd_from_high=float(last / hi - 1), pl_vs_cost=it.get("pl_rate"),
        )
        for s in (0.15, 0.20, 0.25):
            row[f"stop_{int(s * 100)}"] = float(hi * (1 - s))
            row[f"hit_{int(s * 100)}"] = bool(last < hi * (1 - s))
        row["stop_atr3"] = float(hi - 3 * a.iloc[-1]) if len(a) else None
        row["hit_atr3"] = bool(last < row["stop_atr3"]) if row["stop_atr3"] else None
        for k in (50, 200):
            m = c.rolling(k).mean().iloc[-1] if n >= k else np.nan
            row[f"ma{k}"] = None if np.isnan(m) else float(m)
            row[f"above_ma{k}"] = None if np.isnan(m) else bool(last > m)
        row["over_20pct_cap"] = float(it.get("weight") or 0) > 0.20
        flags.append(row)
    pd.DataFrame(flags).to_csv(OUT / "current_exit_flags.csv", index=False)

    # Published JSON omits live flags and ticker lists.
    json.dump(
        dict(
            note="Aggregated metrics only; live holdings and ticker windows omitted.",
            cost_default=0.001,
            results=df.to_dict("records"),
            walkforward=wf,
        ),
        open(OUT / "risk_rules_results.json", "w"),
        ensure_ascii=False, indent=1, default=str,
    )

    if curves:
        fig, axs = plt.subplots(2, max(len(WIN), 1), figsize=(15, 9), sharex="col")
        if max(len(WIN), 1) == 1:
            axs = np.array(axs).reshape(2, 1)
        for j, wn in enumerate(WIN):
            for key, lab in [
                ("A", "A buy & hold"),
                ("B", "B per-name stop 20%/200MA"),
                ("C", "C 65% SPY + satellite"),
                ("D", "D C + account breaker"),
            ]:
                if (wn, key) in curves:
                    eq = curves[(wn, key)]
                    axs[0, j].plot(eq, label=lab)
                    axs[1, j].plot(eq / eq.cummax() - 1, label=lab)
            start = WIN[wn][1]
            sp = C["SPY"].loc[start:]
            axs[0, j].plot(sp / sp.iloc[0], "k--", lw=0.8, label="SPY")
            axs[0, j].set_title(wn)
            axs[0, j].set_yscale("log")
            axs[0, j].legend(fontsize=8)
            axs[1, j].set_title("drawdown")
        plt.tight_layout()
        plt.savefig(OUT / "risk_rules_equity_drawdown.png", dpi=110)
    print("done")


if __name__ == "__main__":
    main()
