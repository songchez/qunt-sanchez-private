"""Load Toss Open API credentials from the environment.

Never hard-code secrets or a machine-specific secrets path.
Set TOSS_CLIENT_ID and TOSS_CLIENT_SECRET, or point TOSS_ENV_FILE
at an untracked env file (see /.env.example).
"""
from __future__ import annotations

import os
from pathlib import Path

BASE = "https://openapi.tossinvest.com"


def load_toss_credentials() -> tuple[str, str]:
    cid = os.environ.get("TOSS_CLIENT_ID")
    secret = os.environ.get("TOSS_CLIENT_SECRET")
    if cid and secret:
        return cid, secret

    path = os.environ.get("TOSS_ENV_FILE")
    if not path:
        raise SystemExit(
            "Set TOSS_CLIENT_ID and TOSS_CLIENT_SECRET, "
            "or set TOSS_ENV_FILE to an untracked env file (see .env.example)."
        )
    env: dict[str, str] = {}
    for line in Path(path).read_text().splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    try:
        return env["TOSS_CLIENT_ID"], env["TOSS_CLIENT_SECRET"]
    except KeyError as e:
        raise SystemExit(f"Missing {e} in TOSS_ENV_FILE") from e


def token() -> str:
    import requests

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
    r.raise_for_status()
    return r.json()["access_token"]
