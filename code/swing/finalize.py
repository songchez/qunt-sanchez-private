import json, subprocess, os, sys, pandas as pd, numpy as np
from pathlib import Path
from engine import *
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
PICK={"BO":dict(strat="BO",p={"n":50},stop="atr3",tp="P2T",risk=0.01),
      "TP":dict(strat="TP",p={"ma":50},stop="atr3",tp="P2T",risk=0.01)}
out={"picks":{k:{**v,"p":v["p"]} for k,v in PICK.items()}}
def R(k,**kw):
    a=dict(PICK[k]); a.update(kw); s=a.pop("strat"); p=a.pop("p"); return run(s,p,**a)
curves={}; res={}
for k in PICK:
    E,T,x=R(k); curves[k]=E; T.to_csv(RESULTS / f"trades_{k}.csv",index=False)
    res[k]={"full":metrics(E,T,x)}
    for per,(a,b) in {"train":("2010-01-01","2018-12-31"),"test":("2019-01-01",None)}.items():
        e,t,xx=R(k,start=a,end=b); res[k][per]=metrics(e,t,xx)
    res[k]["cost"]={m:metrics(*R(k,mult=m)[:2]) for m in (2,3)}
    res[k]["no_breaker"]=metrics(*R(k,breaker=False)[:2])
    res[k]["maxpos"]={mp:metrics(*R(k,maxpos=mp)[:2]) for mp in (5,12)}
    res[k]["risk05"]=metrics(*R(k,risk=0.005)[:2])
    # entries per week
    res[k]["entries_per_week"]=len(T)/(len(E)/5)
# 50/50 blend of BO and TP sleeves (monthly rebalance)
def blend(a,b,w=0.5):
    ra,rb=a.pct_change().fillna(0),b.pct_change().fillna(0); va,vb=w,1-w; o=[]; mo=a.index[0].month
    for d in a.index:
        va*=1+ra[d]; vb*=1+rb[d]
        if d.month!=mo: mo=d.month; t=va+vb; va,vb=w*t,(1-w)*t
        o.append(va+vb)
    return pd.Series(o,index=a.index)
curves["MIX"]=blend(curves["BO"],curves["TP"])
res["MIX"]={"full":metrics(curves["MIX"])}
spy=SPY.loc[curves["BO"].index]; curves["SPY"]=spy/spy.iloc[0]*10000
res["SPY"]={"full":metrics(curves["SPY"])}
for k in ["BO","TP","MIX"]:
    for w in (0.85,0.80,0.90):
        cb=combo(curves[k],core_w=w); res[k][f"combo{int(w*100)}"]=metrics(cb); curves[f"combo_{k}_{int(w*100)}"]=cb
res["SPY"]["core_only"]=res["SPY"]["full"]
# yearly returns
yr={}
for k in ["BO","TP","MIX","SPY","combo_MIX_85"]:
    e=curves[k]; y=e.resample("YE").last(); y=pd.concat([e.iloc[:1],y]).pct_change().dropna(); yr[k]={str(d.year):round(float(v),4) for d,v in y.items()}
out["results"]=res; out["yearly"]=yr
# monthly curves for page
mc=pd.DataFrame({k:curves[k] for k in ["BO","TP","MIX","SPY","combo_MIX_85"]}).resample("ME").last()
mc=mc/mc.iloc[0]; mc.to_csv(RESULTS / "curves_monthly.csv")
dd=pd.DataFrame({k:curves[k]/curves[k].cummax()-1 for k in ["MIX","SPY","combo_MIX_85"]}).resample("ME").min(); dd.to_csv(RESULTS / "dd_monthly.csv")
# Optional quality scorer. Set EVALUATE_BACKTEST to the evaluate_backtest.py path
# if you keep a local copy of that helper; otherwise this step is skipped.
sc={}
eval_script=os.environ.get("EVALUATE_BACKTEST")
for k in ["BO","TP"]:
    m=res[k]["full"]
    if not eval_script or not Path(eval_script).exists():
        sc[k]="skipped (set EVALUATE_BACKTEST to evaluate_backtest.py to run the scorer)"
        continue
    cmd=[sys.executable,eval_script,"--total-trades",str(m["trades"]),"--win-rate",str(round(m["win"]*100,1)),
         "--avg-win-pct",str(round(m["avg_win"]*100,2)),"--avg-loss-pct",str(round(-m["avg_loss"]*100,2)),"--max-drawdown-pct",str(round(-m["MaxDD"]*100,1)),
         "--years-tested","16","--num-parameters","5","--slippage-tested","--max-acceptable-drawdown-pct","25","--output-dir",str(RESULTS / f"scorer_{k}")]
    r=subprocess.run(cmd,capture_output=True,text=True); sc[k]=r.stdout[-1500:]+r.stderr[-500:]
out["scorer_stdout"]=sc
json.dump(out,open(RESULTS / "final_results.json","w"),indent=1,default=lambda o: float(o) if isinstance(o,(np.floating,np.integer)) else str(o))
def f(m): return {k:(round(v,3) if isinstance(v,(float,np.floating)) else v) for k,v in m.items()}
for k in res:
    for kk,v in res[k].items():
        if isinstance(v,dict) and "CAGR" in v: print(k,kk,f(v))
        elif isinstance(v,dict):
            for a,b in v.items(): print(k,kk,a,f(b))
        else: print(k,kk,v)
print(json.dumps(yr,indent=0)[:3000]); print(sc)
