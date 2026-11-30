import time; from engine import *
for s,p in [("TP",{"ma":20}),("BO",{"n":50}),("MOM",{}),("MR",{"th":10}),("DON",{})]:
    t=time.time(); E,T,x=run(s,p); m=metrics(E,T,x)
    print(s, {k:round(v,3) if isinstance(v,float) else v for k,v in m.items()}, f"{time.time()-t:.1f}s")
