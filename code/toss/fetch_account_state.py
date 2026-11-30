"""Read-only: holdings, buying power, commissions, calendar, optional prices.

GET only. Writes account_state.json (gitignored).
Symbols are not hard-coded: pass --symbols AAPL,MSFT or set TOSS_SYMBOLS.
"""
import argparse
import datetime
import json
import os

import requests
from credentials import token, BASE

ap = argparse.ArgumentParser()
ap.add_argument("--symbols", default=os.environ.get("TOSS_SYMBOLS", ""), help="comma-separated tickers for prices / sellable qty")
args = ap.parse_args()
symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

h = {"Authorization": "Bearer " + token()}
seq = os.environ.get("TOSS_ACCOUNT_SEQ")
if not seq:
    accounts = requests.get(BASE + "/api/v1/accounts", headers=h, timeout=20)
    accounts.raise_for_status()
    seq = str(accounts.json()["result"][0]["accountSeq"])
ha = {**h, "X-Tossinvest-Account": str(seq)}
out = {"fetched_at": datetime.datetime.now().astimezone().isoformat()}


def get(name, path, hdr, **params):
    g = requests.get(BASE + path, headers=hdr, params=params, timeout=20)
    print(name, g.status_code)
    out[name] = g.json() if g.headers.get("content-type", "").startswith("application/json") else g.text[:300]


get("holdings", "/api/v1/holdings", ha)
get("buying_power_usd", "/api/v1/buying-power", ha, currency="USD")
get("buying_power_krw", "/api/v1/buying-power", ha, currency="KRW")
get("commissions", "/api/v1/commissions", ha)
get("calendar_us", "/api/v1/market-calendar/US", h)
get("fx", "/api/v1/exchange-rate", h)
if symbols:
    get("prices", "/api/v1/prices", h, symbols=",".join(symbols))
    for s in symbols:
        get(f"sellable_{s}", "/api/v1/sellable-quantity", ha, symbol=s)

json.dump(out, open("account_state.json", "w"), ensure_ascii=False, indent=1)
print("wrote account_state.json (gitignored)")
