"""How often each scanner fires (per week) + what today's scan (last close) would select. Informational only."""
import json, pandas as pd, numpy as np
from engine import *
from pathlib import Path
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
P={"TP":{"ma":20},"BO":{"n":50},"MOM":{},"MR":{"th":10},"DON":{}}
stats={}; today={}
last=C.index[-1]
for s,p in P.items():
    sg=signals(s,p).loc["2010":]
    wk=sg.resample("W").max().sum(axis=1)   # distinct names firing per week
    stats[s]=dict(avg_names_per_week=float(wk.mean()),median=float(wk.median()),pct_weeks_zero=float((wk==0).mean()),
                  avg_names_per_week_2022=float(wk.loc["2022"].mean()))
    # today: names firing in the last 5 sessions, ranked by 6m momentum
    rec=sg.iloc[-5:].any()
    names=[x for x in rec[rec].index]
    rows=[]
    for n in names:
        c=float(C[n].iloc[-1]); a=float(IND["atr20"][n].iloc[-1])
        fired=sg[n].iloc[-5:]; d=fired[fired].index[-1].date().isoformat()
        rows.append(dict(sym=n,signal_date=d,close=round(c,2),atr20=round(a,2),stop_2atr=round(c-2*a,2),stop_pct=round(2*a/c,4),
                         tp_2R=round(c+4*a,2),mom6m=round(float(IND["mom126"][n].iloc[-1]),3),
                         dist_52wh=round(c/float(IND["hi252"][n].iloc[-1])-1,3)))
    today[s]=sorted(rows,key=lambda r:-r["mom6m"])[:8]
spy=C["SPY"]; regime=dict(spy=float(spy.iloc[-1]),spy_sma200=float(IND["sma200"]["SPY"].iloc[-1]),
    pct_universe_above_200=float((C.iloc[-1]>IND["sma200"].iloc[-1]).mean()))
json.dump(dict(as_of=str(last.date()),stats=stats,today=today,regime=regime),open(RESULTS / "scan_today.json","w"),indent=1)
print(json.dumps(stats,indent=1)); print(regime)
for s,r in today.items(): print(s,[(x["sym"],x["signal_date"],x["close"],x["stop_2atr"]) for x in r])
