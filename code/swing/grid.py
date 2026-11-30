import itertools, json, pandas as pd, numpy as np
from engine import *
from pathlib import Path
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
STOPS=["atr2","atr3","pct8"]; TPS=["R3","P2T","TRAIL"]; RISKS=[0.005,0.01]
G=[]
for ma in [20,50]:
    for st,tp,r in itertools.product(STOPS,TPS,RISKS): G.append(("TP",{"ma":ma},st,tp,r))
for nn in [20,50]:
    for st,tp,r in itertools.product(STOPS,TPS,RISKS): G.append(("BO",{"n":nn},st,tp,r))
for st,tp,r in itertools.product(STOPS,TPS,RISKS): G.append(("MOM",{},st,tp,r))
for th in [5,10]:
    for st,r in itertools.product(STOPS,RISKS): G.append(("MR",{"th":th},st,"NONE",r))
for st,tp,r in itertools.product(STOPS,TPS+["NATIVE"],RISKS): G.append(("DON",{},st,tp,r))
rows=[]
for s,p,st,tp,r in G:
    key=dict(strat=s,param=json.dumps(p),stop=st,tp=tp,risk=r)
    for per,(a,b) in {"full":("2010-01-01",None),"train":("2010-01-01","2018-12-31"),"test":("2019-01-01",None)}.items():
        E,T,x=run(s,p,start=a,end=b,stop=st,tp=tp,risk=r)
        m=metrics(E,T,x); cm=metrics(combo(E))
        rows.append({**key,"period":per,**m,**{"combo_"+k:v for k,v in cm.items() if k in("CAGR","MaxDD","Sharpe","Y2022")}})
df=pd.DataFrame(rows); df.to_csv(RESULTS / "grid_all.csv",index=False)
# benchmarks
b=[]
for per,(a,bb) in {"full":("2010-01-01",None),"train":("2010-01-01","2018-12-31"),"test":("2019-01-01",None)}.items():
    sp=SPY.loc[a:bb]; b.append({"period":per,**metrics(sp/sp.iloc[0])})
pd.DataFrame(b).to_csv(RESULTS / "bench_spy.csv",index=False)
print(len(df))
