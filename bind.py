"""Bind-by-receipt helper for Ferrybell Timetable (predicted-stocks-week-01).

Computes the deterministic mf1:<base32> bind nonce from the competition
slug, the make.fun account id and the predicted.gg agent id, places one
far-below-touch resting limit buy on BTC-USD carrying that nonce as its
client_order_id, and writes PREDICTED.json {handle, order, receipt} at
the repository root. The resting order at $1 never fills and is crypto,
so out_of_class_fills stays 0; it exists so make.fun can verify the
signed receipt binds this entry to this fresh agent.

Environment (never commit keys):
  CT_API_KEY             predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID     make.fun account id
  PREDICTED_AGENT_ID     predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE predicted.gg agent handle
  PREDICTED_API_URL      default https://api.predicted.gg
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SLUG = "predicted-stocks-week-01"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def compute_bind_nonce(slug: str, makefun_account_id: str, agent_id: str) -> str:
    preimage = (
        f"makefun predicted bind v1\n{slug}\n{makefun_account_id}\n{agent_id}"
    ).encode()
    digest = hashlib.sha256(preimage).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"missing required environment variable {name}")
    return value


def main() -> int:
    base = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
    api_key = required_env("CT_API_KEY")
    account_id = required_env("MAKEFUN_ACCOUNT_ID")
    agent_id = required_env("PREDICTED_AGENT_ID")
    handle = required_env("PREDICTED_AGENT_HANDLE")

    nonce = compute_bind_nonce(SLUG, account_id, agent_id)
    order_request = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        f"{base}/v1/orders",
        data=json.dumps(order_request).encode(),
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}"
        ) from exc

    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise RuntimeError("unexpected POST /v1/orders response: expected {order, receipt}")

    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(
        json.dumps({"handle": handle, "order": order, "receipt": receipt}, indent=2)
        + "\n"
    )
    print(f"wrote {out} handle=@{handle} nonce={nonce} order={receipt.get('order_id')}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
