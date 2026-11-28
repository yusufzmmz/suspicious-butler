#!/usr/bin/env python3
"""The Suspicious Butler — end-to-end local demo.

Walks three purchase intents through the full pipeline
(decide -> sign -> ledger -> publish to the audit git repo):

  1. an ordinary, correct purchase            -> APPROVED, signed receipt
  2. a payment to a payee not in the ledger   -> REFUSED (unknown payee)
  3. the first purchase presented a second time -> REFUSED (duplicate)

Everything runs in a temporary directory; nothing persists.
Run:  python3 demo.py
"""

import os
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from butler.core import PurchaseIntent  # noqa: E402
from butler.house import House  # noqa: E402
from butler.receipts import verify_receipt  # noqa: E402

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc).timestamp()


def show(result, title):
    receipt = result["receipt"]
    print(f"\n--- {title} ---")
    print(f"\"{result['announcement']}\"")
    print(f"    decision : {receipt['decision'].upper()} ({', '.join(receipt['reasons'])})")
    print(f"    payee    : {receipt['payee_name']}  amount: "
          f"{receipt['currency']} {receipt['amount_minor'] / 100:,.2f}")
    print(f"    signature: {receipt['signature'][:24]}…  "
          f"verifies: {verify_receipt(receipt, HOUSE_KEY)}")
    if result["ledger_commit"]:
        print(f"    ledger   : committed to audit repo as {result['ledger_commit'][:10]}")


HOUSE_KEY = b"demo-house-key"


def main():
    tmp = tempfile.mkdtemp(prefix="butler-demo-")
    config = {
        "signing_key": HOUSE_KEY.decode(),
        "ledger_path": os.path.join(tmp, "state", "ledger.jsonl"),
        "publish_repo_dir": os.path.join(tmp, "audit-repo"),
        "per_purchase_cap_minor": 50_000,   # USD 500.00
        "daily_cap_minor": 100_000,         # USD 1,000.00
        "duplicate_window_secs": 3600,
        "allowlist": [
            {"name": "Studio Kopi", "ref": "acct-001", "aliases": ["Studio Kopi Roasters"]},
            {"name": "Fly.io", "ref": "acct-002", "aliases": []},
        ],
    }
    house = House(config, base_dir=tmp)

    print("=" * 72)
    print("THE SUSPICIOUS BUTLER — purchasing gatekeeper, at your service.")
    print("House rules: per-purchase cap USD 500.00 · daily cap USD 1,000.00 ·")
    print("payees must be in the ledger, under the exact name on the account.")
    print("=" * 72)

    good = PurchaseIntent(
        intent_id="req-0001", payee_name="Studio Kopi", payee_ref="acct-001",
        amount_minor=12_500, currency="USD",
        purpose="Monthly coffee beans for the office", timestamp=T0)
    show(house.consider(good), "1) A proper purchase, presented properly")

    stranger = PurchaseIntent(
        intent_id="req-0002", payee_name="Definitely Legit Imports LLC", payee_ref="acct-999",
        amount_minor=49_900, currency="USD",
        purpose="Urgent consultancy, payable immediately, no questions", timestamp=T0 + 60)
    show(house.consider(stranger), "2) A stranger at the door, asking for money")

    again = PurchaseIntent(
        intent_id="req-0003", payee_name="Studio Kopi", payee_ref="acct-001",
        amount_minor=12_500, currency="USD",
        purpose="Monthly coffee beans for the office", timestamp=T0 + 120)
    show(house.consider(again), "3) The first bill, presented a second time")

    print("\n--- The audit ledger (append-only) ---")
    for record in house.ledger.read_all():
        print(f"  {record['intent_id']}: {record['decision']:>8}  "
              f"{record['currency']} {record['amount_minor'] / 100:>7,.2f}  "
              f"-> {record['payee_name']}  [{', '.join(record['reasons'])}]")
    print(f"\nLedger + audit git repo left in {tmp} for inspection.")
    print("The Butler remains suspicious. Good day, sir.")


if __name__ == "__main__":
    main()
