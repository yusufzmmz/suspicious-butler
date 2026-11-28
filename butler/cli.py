"""Command-line interface.

    python3 -m butler.cli --config config.json submit \
        --payee "Studio Kopi" --payee-ref acct-001 \
        --amount 42.50 --currency USD \
        --purpose "Monthly coffee beans for the office" \
        --intent-id req-0001

    python3 -m butler.cli --config config.json verify --receipt receipt.json

Exit code is 0 for an approval, 3 for a refusal, 2 for a bad receipt —
so other agents can call the Butler from a shell and branch on the result.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from .core import PurchaseIntent
from .house import House
from .receipts import verify_receipt


def _amount_to_minor(text: str) -> int:
    return round(float(text) * 100)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="butler", description="The Suspicious Butler")
    parser.add_argument("--config", required=True, help="path to the house config JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    p_submit = sub.add_parser("submit", help="present a purchase intent for inspection")
    p_submit.add_argument("--payee", required=True)
    p_submit.add_argument("--payee-ref", default="")
    p_submit.add_argument("--amount", required=True, help="decimal amount, e.g. 42.50")
    p_submit.add_argument("--currency", default="USD")
    p_submit.add_argument("--purpose", default="")
    p_submit.add_argument("--intent-id", default="")
    p_submit.add_argument("--json", action="store_true", help="print the receipt as JSON")

    p_verify = sub.add_parser("verify", help="verify a signed receipt file")
    p_verify.add_argument("--receipt", required=True)

    args = parser.parse_args(argv)
    house = House.from_file(args.config)

    if args.command == "verify":
        with open(args.receipt, encoding="utf-8") as fh:
            receipt = json.load(fh)
        ok = verify_receipt(receipt, house.signing_key)
        print("Receipt is genuine, sir." if ok else "That receipt is a forgery, sir.")
        return 0 if ok else 2

    intent = PurchaseIntent(
        intent_id=args.intent_id or f"cli-{int(time.time())}",
        payee_name=args.payee,
        payee_ref=args.payee_ref,
        amount_minor=_amount_to_minor(args.amount),
        currency=args.currency,
        purpose=args.purpose,
    )
    result = house.consider(intent)
    if args.json:
        print(json.dumps(result["receipt"], indent=2, sort_keys=True))
    else:
        print(result["announcement"])
        print(f"[decision: {result['receipt']['decision']} · "
              f"reasons: {', '.join(result['receipt']['reasons'])} · "
              f"signature: {result['receipt']['signature'][:16]}…]")
    return 0 if result["decision"].approved else 3


if __name__ == "__main__":
    sys.exit(main())
