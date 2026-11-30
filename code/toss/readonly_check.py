"""Connectivity check for Toss Open API. Prints status codes, not account payloads."""
import requests
from credentials import load_toss_credentials, BASE

cid, secret = load_toss_credentials()
r = requests.post(
    BASE + "/oauth2/token",
    data={
        "grant_type": "client_credentials",
        "client_id": cid,
        "client_secret": secret,
    },
    timeout=20,
)
print("token status", r.status_code)
if r.status_code != 200:
    raise SystemExit("token request failed")
tok = r.json()["access_token"]
h = {"Authorization": "Bearer " + tok}
a = requests.get(BASE + "/api/v1/accounts", headers=h, timeout=20)
print("accounts status", a.status_code)
data = a.json()
result = (data or {}).get("result") or []
print("accounts count", len(result))
if not result:
    raise SystemExit("no accounts returned")
hh = dict(h)
hh["X-Tossinvest-Account"] = str(result[0]["accountSeq"])
g = requests.get(BASE + "/api/v1/holdings", headers=hh, timeout=20)
print("holdings status", g.status_code)
payload = g.json() if g.headers.get("content-type", "").startswith("application/json") else {}
items = (payload or {}).get("result")
if isinstance(items, list):
    print("holdings n", len(items))
elif isinstance(items, dict):
    print("holdings keys", list(items.keys())[:8])
else:
    print("holdings body omitted")
