"""Ferrybell Timetable entrypoint: publish the predicted.gg bind receipt.

The live bot trades outside this sandbox; the grader run only has to
prove which fresh agent the entry is bound to. So this program checks
the signed receipt committed beside it and copies it, byte for byte,
into the output folder the harness reads.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

RECEIPT_NAME = "PREDICTED.json"
EXPECTED_HANDLE = "ferrybell-timetable"
ORDER_FIELDS = ("agent_id", "client_order_id", "id", "status", "symbol")
RECEIPT_FIELDS = (
    "agent_id",
    "body_hash",
    "client_order_id",
    "commitment",
    "order_id",
    "signature",
)


class BindReceiptError(RuntimeError):
    """Raised when the committed bind receipt cannot be trusted."""


def receipt_path() -> Path:
    return Path(__file__).resolve().parent / RECEIPT_NAME


def load_receipt(path: Path) -> tuple[bytes, dict]:
    if not path.is_file():
        raise BindReceiptError(f"missing bind receipt: {path}")
    raw = path.read_bytes()
    if not raw.strip():
        raise BindReceiptError(f"bind receipt is empty: {path}")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BindReceiptError(f"bind receipt does not parse: {exc}") from exc
    if not isinstance(parsed, dict):
        raise BindReceiptError("bind receipt root is not a JSON object")
    return raw, parsed


def require_text(section: dict, field: str, where: str) -> str:
    value = section.get(field)
    if not isinstance(value, str) or not value.strip():
        raise BindReceiptError(f"{where}.{field} is missing or blank")
    return value


def validate_receipt(parsed: dict) -> str:
    handle = require_text(parsed, "handle", "receipt root")
    if handle != EXPECTED_HANDLE:
        raise BindReceiptError(
            f"bind receipt handle {handle!r} is not {EXPECTED_HANDLE!r}"
        )
    order = parsed.get("order")
    receipt = parsed.get("receipt")
    if not isinstance(order, dict):
        raise BindReceiptError("bind receipt has no order object")
    if not isinstance(receipt, dict):
        raise BindReceiptError("bind receipt has no signed receipt object")
    for field in ORDER_FIELDS:
        require_text(order, field, "order")
    for field in RECEIPT_FIELDS:
        require_text(receipt, field, "receipt")
    if order["agent_id"] != receipt["agent_id"]:
        raise BindReceiptError("order and receipt name different agents")
    if order["client_order_id"] != receipt["client_order_id"]:
        raise BindReceiptError("order and receipt name different bind orders")
    if order["id"] != receipt["order_id"]:
        raise BindReceiptError("receipt does not point at the bind order")
    return handle


def output_directory() -> Path:
    configured = os.environ.get("MAKEFUN_OUTPUT_DIR", "").strip()
    if configured:
        return Path(configured)
    return Path("/output")


def publish_receipt(raw: bytes, destination_dir: Path) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / RECEIPT_NAME
    staging = destination_dir / (RECEIPT_NAME + ".staging")
    staging.write_bytes(raw)
    os.replace(staging, destination)
    if destination.read_bytes() != raw:
        raise BindReceiptError("published receipt differs from the committed one")
    return destination


def main() -> int:
    source = receipt_path()
    try:
        raw, parsed = load_receipt(source)
        handle = validate_receipt(parsed)
        destination = publish_receipt(raw, output_directory())
    except (BindReceiptError, OSError) as exc:
        print(f"ferrybell bind receipt failed: {exc}", file=sys.stderr)
        return 1
    digest = hashlib.sha256(raw).hexdigest()
    summary = {
        "agent": handle,
        "receipt_bytes": len(raw),
        "receipt_sha256": digest,
        "published_to": str(destination),
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
