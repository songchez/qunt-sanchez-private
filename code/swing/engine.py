"""Swing-trading sleeve backtest engine (daily bars, next-open entries, intraday stops/targets).
Read-only research. No broker calls. Paths are relative to this file (code/swing/)."""
import json
from pathlib import Path
import numpy as np, pandas as pd
HERE = Path(__file__).resolve().parent
D = HERE / "data"
O,H,L,C,V=[pd.read_pickle(D / (f+".pkl")) for f in ["Open","High","Low","Close","Volume"]]
U=json.load(open(D / "universe.json"))
SYMS=[s for s in U["LARGE"]+U["MID"]+U["ETF"]]
O,H,L,C,V=[x[SYMS] for x in (O,H,L,C,V)]
def rsi(c,n):
    d=c.diff(); up=d.clip(lower=0).ewm(alpha=1/n,adjust=False).mean(); dn=(-d.clip(upper=0)).ewm(alpha=1/n,adjust=False).mean()
    return 100-100/(1+up/dn)
pc=C.shift(); TR=np.maximum(H-L,np.maximum((H-pc).abs(),(L-pc).abs()))
IND=dict(sma5=C.rolling(5).mean(),sma20=C.rolling(20).mean(),sma50=C.rolling(50).mean(),sma200=C.rolling(200).mean(),
 atr20=TR.rolling(20).mean(),atr10=TR.rolling(10).mean(),atr50=TR.rolling(50).mean(),rsi2=rsi(C,2),
 hh20=H.rolling(20).max().shift(1),hh50=H.rolling(50).max().shift(1),hh55=H.rolling(55).max().shift(1),ll10=L.rolling(10).min().shift(1),
 vol50=V.rolling(50).mean(),mom126=C/C.shift(126)-1,hi252=H.rolling(252).max())
SPY=C["SPY"]

def signals(strat,p):
    I=IND; up=(C>I["sma200"])
    if strat=="TP":  # trend pullback to MA, then reversal day
        ma=I[f"sma{p.get('ma',20)}"]
        touched=(L<=ma*1.01).rolling(3).max().astype(bool)
        return up&(I["sma50"]>I["sma200"])&touched&(C>H.shift(1))&(C>ma)
    if strat=="BO":  # VCP-style: breakout above N-day high after volatility contraction, volume confirm
        n=p.get("n",50); hh=I[f"hh{n}"]
        contr=(I["atr10"]/I["atr50"]).shift(1)<p.get("contr",0.85)
        return up&(C>hh)&(C.shift(1)<=hh.shift(1))&contr&(V>1.3*I["vol50"])
    if strat=="MOM":  # 52w-high momentum, entries only at month turn
        me=pd.Series(C.index.month,index=C.index); last=(me!=me.shift(-1))
        s=up&(C>=0.95*I["hi252"])&(I["mom126"]>0)
        return s.mul(last,axis=0).astype(bool)
    if strat=="MR":  # RSI(2) oversold in uptrend
        return up&(I["rsi2"]<p.get("th",10))
    if strat=="DON":  # turtle 20-day breakout with trend filter
        return up&(C>I["hh20"])&(C.shift(1)<=I["hh20"].shift(1))
    raise ValueError

def run(strat,p,start="2010-01-01",end=None,cost=0.001,slip=0.0005,mult=1.0,init=10000.0,breaker=True,
        risk=0.01,maxpos=8,maxw=0.25,stop="atr2",tp="P2T",tstop=None):
    cost*=mult; slip*=mult
    sig=signals(strat,p).loc[start:end]; idx=sig.index
    o,h,l,c=[x.loc[start:end].values for x in (O,H,L,C)]
    atr=IND["atr20"].loc[start:end].values; mom=IND["mom126"].loc[start:end].fillna(-9).values
    sma5=IND["sma5"].loc[start:end].values; sma50=IND["sma50"].loc[start:end].values; ll10=IND["ll10"].loc[start:end].values
    S=sig.values; n,m=S.shape
    if tstop is None: tstop={"TP":40,"BO":60,"MOM":120,"MR":10,"DON":80}[strat]
    cash=init; pos={}; trades=[]; eq=np.zeros(n); expo=np.zeros(n); pend=[]; peak=init; state=0; ncb=0; halt_until=0
    for i in range(n):
        # 1) exits on today's bar
        for j in list(pos):
            P=pos[j]; oj,hj,lj=o[i,j],h[i,j],l[i,j]
            if np.isnan(oj): continue
            P["bars"]+=1; px=None
            if P.get("exit_next"): px=oj
            elif oj<=P["stop"]: px=oj
            elif lj<=P["stop"]: px=P["stop"]
            if px is None and tp=="R3":
                tg=P["entry"]+3*P["R"]
                if oj>=tg: px=oj
                elif hj>=tg: px=tg
            if px is None and tp=="P2T" and not P["half"]:
                tg=P["entry"]+2*P["R"]
                if hj>=tg:
                    q=P["qty"]/2; fill=max(oj,tg)*(1-slip); cash+=q*fill*(1-cost); P["pnl"]+=q*(fill*(1-cost)-P["cost_basis"]); P["qty"]-=q; P["half"]=True
                    P["stop"]=max(P["stop"],P["entry"])
            if px is not None:
                fill=px*(1-slip); cash+=P["qty"]*fill*(1-cost); P["pnl"]+=P["qty"]*(fill*(1-cost)-P["cost_basis"])
                trades.append(dict(sym=SYMS[j],entry_date=P["d0"],exit_date=idx[i],bars=P["bars"],pnl=P["pnl"],ret=P["pnl"]/(P["qty0"]*P["cost_basis"]),R=P["pnl"]/P["risk_usd"]))
                del pos[j]; continue
            P["hh"]=max(P["hh"],hj)
            if tp=="TRAIL" or (tp=="P2T" and P["half"]):
                if not np.isnan(atr[i,j]): P["stop"]=max(P["stop"],P["hh"]-3*atr[i,j])
        # 2) entries at today's open from yesterday's signals
        eq_prev=eq[i-1] if i else init
        rf=0.5 if state==1 else 1.0
        for j,a in pend:
            if j in pos or len(pos)>=maxpos or state==2: continue
            oj=o[i,j]
            if np.isnan(oj) or np.isnan(a) or a<=0: continue
            ent=oj*(1+slip)
            dist=a*float(stop[3:]) if stop.startswith("atr") else ent*float(stop[3:])/100
            sp=ent-dist
            qty=min(risk*rf*eq_prev/dist, maxw*eq_prev/ent, cash/(ent*(1+cost)))
            if qty*ent<0.01*eq_prev: continue
            cb=ent*(1+cost); cash-=qty*cb
            pos[j]=dict(entry=ent,cost_basis=cb,stop=sp,R=dist,qty=qty,qty0=qty,risk_usd=qty*dist,hh=h[i,j],half=False,pnl=0.0,bars=0,d0=idx[i])
        pend=[]
        # 3) mark to market
        mv=sum(P["qty"]*(c[i,j] if not np.isnan(c[i,j]) else P["entry"]) for j,P in pos.items())
        eq[i]=cash+mv; expo[i]=mv/eq[i]
        peak=max(peak,eq[i]); dd=eq[i]/peak-1
        if breaker:
            if state==2:
                if i>=halt_until: state=1; peak=eq[i]   # cooldown over: reset baseline, resume at half risk
            elif dd<=-0.15: state=2; halt_until=i+20
            elif dd<=-0.10: state=1
            elif state==1 and dd>-0.05: state=0
            ncb+=state>0
        # 4) close-based exit signals for tomorrow
        for j,P in pos.items():
            if np.isnan(c[i,j]): continue
            if strat=="MR" and c[i,j]>sma5[i,j]: P["exit_next"]=True
            if strat=="DON" and tp=="NATIVE" and c[i,j]<ll10[i,j]: P["exit_next"]=True
            if P["bars"]>=tstop and (strat=="MR" or c[i,j]<P["entry"]+P["R"]): P["exit_next"]=True
        # 5) new entry candidates
        if i<n-1:
            cand=np.where(S[i])[0]
            cand=[j for j in cand if j not in pos]
            cand.sort(key=lambda j:-mom[i,j])
            pend=[(j,atr[i,j]) for j in cand[:max(0,maxpos-len(pos))]]
    E=pd.Series(eq,index=idx); T=pd.DataFrame(trades)
    return E,T,dict(exposure=float(expo.mean()),cb_days=ncb/n)

def metrics(E,T=None,extra=None):
    r=E.pct_change().dropna(); yrs=len(r)/252
    out=dict(CAGR=(E.iloc[-1]/E.iloc[0])**(1/yrs)-1,MaxDD=float((E/E.cummax()-1).min()),Vol=r.std()*np.sqrt(252),
             Sharpe=r.mean()/r.std()*np.sqrt(252) if r.std()>0 else 0)
    yr=E.resample("YE").last(); yr=pd.concat([E.iloc[:1],yr]).pct_change().dropna()
    out["Y2022"]=float(yr[yr.index.year==2022].iloc[0]) if (yr.index.year==2022).any() else np.nan
    out["WorstYear"]=float(yr.min())
    if T is not None and len(T):
        w=T[T.pnl>0]; lo=T[T.pnl<=0]
        streak=mx=0
        for x in T.sort_values("exit_date").pnl:
            streak=streak+1 if x<=0 else 0; mx=max(mx,streak)
        out.update(trades=len(T),trades_yr=len(T)/yrs,win=len(w)/len(T),avg_win=w.ret.mean() if len(w) else 0,avg_loss=lo.ret.mean() if len(lo) else 0,
            PF=w.pnl.sum()/-lo.pnl.sum() if lo.pnl.sum()<0 else np.inf,expR=T.R.mean(),maxconsloss=mx,avg_bars=T.bars.mean())
    else: out.update(trades=0)
    if extra: out.update(extra)
    return out

def combo(E,core_w=0.85,start=None):
    """85% core SPY(VOO proxy, total return) + 15% sleeve, monthly rebalance."""
    sp=SPY.loc[E.index]; rs=E.pct_change().fillna(0); rc=sp.pct_change().fillna(0)
    v_c,v_s=core_w,1-core_w; out=[]; mo=E.index[0].month
    for d in E.index:
        v_c*=1+rc[d]; v_s*=1+rs[d]
        if d.month!=mo: mo=d.month; t=v_c+v_s; v_c,v_s=core_w*t,(1-core_w)*t
        out.append(v_c+v_s)
    return pd.Series(out,index=E.index)
