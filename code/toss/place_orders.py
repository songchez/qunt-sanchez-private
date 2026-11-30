#!/usr/bin/env python3
"""Submit a Toss order plan ONE AT A TIME. Default = dry run (GETs only, no POST).

Usage:
    python place_orders.py orders.example.json              # dry run
    python place_orders.py orders.example.json --confirm    # REAL ORDERS (only after explicit user approval)

Safety: per-order USD caps, sellable-qty check, session-hours check,
sells must be FILLED before a dependent buy, buy amount taken from live
buying power, unique clientOrderId reused on network retry.

Credentials come from the environment (see credentials.py). Never commit
filled order plans — they may contain account_seq and live quantities.
"""
import argparse
import datetime
import json
import math
import time
import uuid

import requests
from credentials import token as issue_token, BASE

TERMINAL = {
    "FILLED", "CANCELED", "REJECTED", "REPLACED",
    "CANCEL_REJECTED", "REPLACE_REJECTED",
}


def main():
    import os

    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--allow-outside-regular", action="store_true", help="skip regular-session check (whole-share orders only)")
    a = ap.parse_args()
    plan = json.load(open(a.plan))
    fee = float(plan.get("commission_rate_us", 0.001))
    seq = plan.get("account_seq") or os.environ.get("TOSS_ACCOUNT_SEQ")
    if not seq or str(seq).startswith("SET_"):
        raise SystemExit("Set account_seq in the plan file or TOSS_ACCOUNT_SEQ in the environment.")
    tok = issue_token()
    h = {"Authorization": "Bearer " + tok}
    ha = {**h, "X-Tossinvest-Account": str(seq), "Content-Type": "application/json"}
    G = lambda p, hdr=ha, **q: requests.get(BASE + p, headers=hdr, params=q, timeout=20)
    mode = "LIVE" if a.confirm else "DRY-RUN"
    print(f"=== {mode} === plan {a.plan} ({len(plan['orders'])} orders)")
    cal = G("/api/v1/market-calendar/US", h).json()["result"]["today"]["regularMarket"]
    now = datetime.datetime.now().astimezone()
    in_reg = in_frac = False
    if cal:
        st = datetime.datetime.fromisoformat(cal["startTime"])
        en = datetime.datetime.fromisoformat(cal["endTime"])
        in_reg = st <= now < en
        in_frac = st <= now < en - datetime.timedelta(hours=1)
        print(
            f"US regular session (KST): {st:%m-%d %H:%M} ~ {en:%m-%d %H:%M}; "
            f"amount/fractional orders until {(en - datetime.timedelta(hours=1)):%H:%M}. "
            f"now {now:%m-%d %H:%M} in_regular={in_reg}"
        )
    log = {"mode": mode, "started": now.isoformat(), "results": []}
    status = {}
    for o in plan["orders"]:
        oid = o["id"]
        body = {"symbol": o["symbol"], "side": o["side"], "orderType": o["orderType"]}
        if o.get("timeInForce"):
            body["timeInForce"] = o["timeInForce"]
        for dep in o.get("requires_previous_filled", []):
            if a.confirm and status.get(dep) != "FILLED":
                print(f"[{oid}] STOP: prerequisite {dep} status={status.get(dep)}")
                log["results"].append({"id": oid, "skipped": f"{dep} not filled"})
                break
        else:
            if o["side"] == "SELL":
                sq = float(G("/api/v1/sellable-quantity", symbol=o["symbol"]).json()["result"]["sellableQuantity"])
                q = sq if o.get("sell_all") else min(float(o["quantity"]), sq)
                if q <= 0:
                    print(f"[{oid}] nothing sellable for {o['symbol']}")
                    continue
                frac = q != int(q)
                body["quantity"] = (
                    f"{math.floor(q * 1e6) / 1e6:.6f}".rstrip("0").rstrip(".") if frac else str(int(q))
                )
                px = float(G("/api/v1/prices", h, symbols=o["symbol"]).json()["result"][0]["lastPrice"])
                est = q * px
                if frac and (o["orderType"] != "MARKET" or not in_frac) and a.confirm:
                    print(f"[{oid}] fractional sell needs MARKET in regular hours")
                    continue
                assert est <= o.get("max_est_usd", 1e9), f"[{oid}] est ${est:.2f} exceeds cap"
            else:
                if "orderAmount" in o:
                    bp = float(G("/api/v1/buying-power", currency="USD").json()["result"]["cashBuyingPower"])
                    amt = o["orderAmount"]
                    amt = math.floor(bp / (1 + fee) * 100) / 100 if amt == "AUTO_FROM_BUYING_POWER" else float(amt)
                    amt = min(amt, float(o.get("max_amount_usd", amt)))
                    if not a.confirm and amt < 1:
                        amt = o.get("planned_amount_usd", amt)
                        print(f"[{oid}] (dry-run: buying power ${bp:.2f} now; using planned ${amt})")
                    if amt < 1:
                        print(f"[{oid}] buying power ${bp:.2f} too small")
                        continue
                    body["orderAmount"] = f"{amt:.2f}"
                    est = amt
                    if a.confirm and not in_frac:
                        print(f"[{oid}] amount orders only in regular session until close-1h")
                        continue
                else:
                    body["quantity"] = str(int(float(o["quantity"])))
                    if o["orderType"] == "LIMIT":
                        body["price"] = str(o["price"])
                    est = float(o.get("est_usd", 0))
            if a.confirm and not (in_reg or a.allow_outside_regular):
                print(f"[{oid}] outside regular session; not sent")
                continue
            body["clientOrderId"] = f"{oid}-{o['symbol']}-{uuid.uuid4().hex[:12]}"[:36]
            print(f"[{oid}] {'POST' if a.confirm else 'WOULD POST'} /api/v1/orders {json.dumps(body)}  (~${est:.2f})")
            rec = {"id": oid, "request": body}
            if a.confirm:
                resp = None
                for _attempt in range(2):
                    try:
                        resp = requests.post(BASE + "/api/v1/orders", headers=ha, json=body, timeout=20)
                        break
                    except requests.RequestException as e:
                        print("  network error, retrying same clientOrderId:", e)
                        time.sleep(2)
                if resp is None:
                    print("  order outcome unknown - reconcile manually, stopping")
                    log["results"].append(rec)
                    break
                rec["response"] = resp.json()
                print("  ->", resp.status_code, rec["response"])
                if resp.status_code != 200:
                    log["results"].append(rec)
                    status[oid] = "ERROR"
                    continue
                order_id = rec["response"]["result"]["orderId"]
                st_ = None
                d = {}
                for _ in range(30):
                    time.sleep(2)
                    d = G(f"/api/v1/orders/{order_id}").json().get("result", {})
                    st_ = d.get("status")
                    if st_ in TERMINAL:
                        break
                rec["final"] = d
                status[oid] = st_
                print(
                    f"  status={st_} filled={d.get('execution', {}).get('filledQuantity')} "
                    f"avg={d.get('execution', {}).get('averageFilledPrice')}"
                )
            log["results"].append(rec)
    fn = a.plan.replace(".json", f"_{'live' if a.confirm else 'dryrun'}_log.json")
    json.dump(log, open(fn, "w"), ensure_ascii=False, indent=1)
    print("log:", fn)


if __name__ == "__main__":
    main()
