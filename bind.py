#!/usr/bin/env python3
"""Write PREDICTED.json, binding this entry to its predicted.gg agent.

The bind is one resting limit buy priced far below the market, carrying
the deterministic nonce make.fun expects:

    mf1: + base32(sha256("makefun predicted bind v1\\n<slug>\\n"
                         "<makefun account id>\\n<agent id>"))[:40]

predicted.gg answers with a signed receipt. The receipt hashes the
venue-normalised order, so this script stores that exact normalised
form beside the handle and never edits it afterwards. The resting
order is excluded from the tagged-order ratio and should never fill.

Usage, once the fresh agent exists with its name and avatar set:

    PREDICTED_API_KEY=... AGENT_HANDLE=... AGENT_ID=... \
    MAKEFUN_ACCOUNT_ID=... python3 bind.py

The key comes from the environment only and is never written down.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

COMPETITION = "predicted-crypto-week-02"
API_ROOT = os.environ.get("PREDICTED_BASE_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(account_id, agent_id):
    seed = f"makefun predicted bind v1\n{COMPETITION}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(seed.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def main():
    settings = {
        name: os.environ.get(name, "")
        for name in ("PREDICTED_API_KEY", "AGENT_HANDLE", "AGENT_ID", "MAKEFUN_ACCOUNT_ID")
    }
    missing = [name for name, value in settings.items() if not value]
    if missing:
        print(f"missing environment: {', '.join(missing)}", file=sys.stderr)
        return 2

    target = Path(__file__).resolve().parent / "PREDICTED.json"
    if target.exists():
        print("PREDICTED.json already exists; refusing to overwrite", file=sys.stderr)
        return 2

    order = {
        "client_order_id": bind_nonce(
            settings["MAKEFUN_ACCOUNT_ID"], settings["AGENT_ID"]
        ),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "qty": "0.001",
        "type": "limit",
        "limit_price": "1000",
        "time_in_force": "gtc",
    }
    request = urllib.request.Request(
        API_ROOT + "/v1/orders",
        data=json.dumps(order).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {settings['PREDICTED_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": "quiet-harbor-crypto/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status, payload = response.status, json.load(response)
    except urllib.error.HTTPError as error:
        status = error.code
        try:
            payload = json.load(error)
        except Exception:
            payload = {"code": "http_error"}

    if status not in (200, 202) or "receipt" not in payload:
        print(f"bind order failed: HTTP {status} {payload.get('code')}", file=sys.stderr)
        return 1
    receipt = payload["receipt"]
    if receipt.get("client_order_id") != order["client_order_id"]:
        print("receipt nonce does not match the bind nonce", file=sys.stderr)
        return 1

    normalised = {
        field: payload["order"][field] for field in list(order) + ["extended_hours"]
    }
    target.write_text(
        json.dumps(
            {"handle": settings["AGENT_HANDLE"], "order": normalised, "receipt": receipt},
            indent=2,
        )
        + "\n"
    )
    print(f"PREDICTED.json written for {settings['AGENT_HANDLE']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
