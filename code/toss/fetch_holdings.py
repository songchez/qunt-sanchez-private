"""Read-only holdings fetch. Writes holdings_raw.json (gitignored)."""
import datetime
import json
import os

import requests
from credentials import token, BASE

h = {"Authorization": "Bearer " + token()}
a = requests.get(BASE + "/api/v1/accounts", headers=h, timeout=20)
print("accounts", a.status_code)
a.raise_for_status()
seq = os.environ.get("TOSS_ACCOUNT_SEQ") or a.json()["result"][0]["accountSeq"]
hh = dict(h)
hh["X-Tossinvest-Account"] = str(seq)
g = requests.get(BASE + "/api/v1/holdings", headers=hh, timeout=20)
print("holdings", g.status_code)
g.raise_for_status()
# accountSeq is written only to a gitignored local file
json.dump(
    {"fetched_at": datetime.datetime.now().isoformat(), "accountSeq": seq, "raw": g.json()},
    open("holdings_raw.json", "w"),
    ensure_ascii=False,
    indent=1,
)
print("wrote holdings_raw.json (gitignored)")
