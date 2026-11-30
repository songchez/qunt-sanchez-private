"""Today's scan (informational, no orders) for the 2 recommended scanners, using the final rule set (3xATR stop, 50% at 2R)."""
import json; from engine import *
from pathlib import Path
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
out={"as_of":str(C.index[-1].date())}
for s,p in [("BO",{"n":50}),("TP",{"ma":50})]:
    sg=signals(s,p); rows=[]
    for n in sg.columns[sg.iloc[-5:].any()]:
        fired=sg[n].iloc[-5:]; d=fired[fired].index[-1]
        c=float(C[n].iloc[-1]); a=float(IND["atr20"][n].iloc[-1]); st=c-3*a
        rows.append(dict(sym=n,signal_date=str(d.date()),fresh=bool(sg[n].iloc[-1]),close=round(c,2),stop=round(st,2),stop_pct=round(st/c-1,3),
             tp_2R=round(c+6*a,2),tp_pct=round(6*a/c,3),mom6m=round(float(IND["mom126"][n].iloc[-1]),3),sma50=round(float(IND["sma50"][n].iloc[-1]),2)))
    out[s]=sorted(rows,key=lambda r:-r["mom6m"])
    # near-miss for BO: within 3% of 50-day high, uptrend, contraction
    if s=="BO":
        hh=IND["hh50"].iloc[-1]; cc=C.iloc[-1]; up=cc>IND["sma200"].iloc[-1]; contr=(IND["atr10"]/IND["atr50"]).iloc[-1]<0.85
        near=((cc/hh-1)>-0.03)&up&contr
        out["BO_watch"]=[dict(sym=n,close=round(float(cc[n]),2),hh50=round(float(hh[n]),2),gap=round(float(cc[n]/hh[n]-1),3)) for n in near[near].index]
out["regime"]=dict(spy_vs_200=round(float(C["SPY"].iloc[-1]/IND["sma200"]["SPY"].iloc[-1]-1),4),pct_above_200=round(float((C.iloc[-1]>IND["sma200"].iloc[-1]).mean()),3))
json.dump(out,open(RESULTS / "scan_today_final.json","w"),indent=1); print(json.dumps(out,indent=1))
