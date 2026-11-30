import yfinance as yf, pandas as pd
from pathlib import Path
HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
LARGE="AAPL MSFT NVDA AMZN GOOGL META AVGO TSLA BRK-B JPM LLY V UNH XOM MA JNJ PG HD COST ABBV MRK CVX PEP KO ADBE CRM WMT BAC NFLX AMD ORCL TMO CSCO MCD ABT DIS INTC QCOM TXN HON CAT GS IBM AMGN NKE BA SBUX LOW UNP DE".split()
MID="AMKR MU LRCX KLAC AMAT ON DECK POOL TER SWKS URI FAST ODFL WSM NVR MLM CMI PH ETN ROK".split()
ETF="SPY QQQ IWM XLK XLF XLE XLV XLI XLY XLP XLU SMH GLD TLT".split()
ALL=sorted(set(LARGE+MID+ETF+["VOO"]))
df=yf.download(ALL,start="2008-06-01",auto_adjust=True,progress=False,group_by="column")
for f in ["Open","High","Low","Close","Volume"]: df[f].to_pickle(DATA / f"{f}.pkl")
pd.Series({"LARGE":LARGE,"MID":MID,"ETF":ETF}).to_json(DATA / "universe.json")
print(df["Close"].notna().sum().sort_values().head(10)); print(df.index[0],df.index[-1],len(ALL))
