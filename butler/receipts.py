"""HMAC-signed approval/refusal receipts.

A Butler decision is only worth anything if it can be shown, later and
unaltered, to whoever released the funds. Each decision produces a receipt:
a canonical JSON payload plus an HMAC-SHA256 signature over it. Anyone with
the house key can verify a receipt; nobody without it can forge or quietly
edit one (change the amount and the signature no longer verifies — there is
a test for exactly that).
"""

from __future__ import annotations

import hashlib
import hmac
import json


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def intent_hash(intent) -> str:
    material = {
        "intent_id": intent.intent_id,
        "payee_name": intent.payee_name,
        "payee_ref": intent.payee_ref,
        "amount_minor": intent.amount_minor,
        "currency": intent.currency.upper(),
        "purpose": intent.purpose,
        "timestamp": intent.timestamp,
    }
    return hashlib.sha256(_canonical(material)).hexdigest()


def sign_receipt(decision, key: bytes) -> dict:
    """Produce a signed receipt dict for a Decision."""
    intent = decision.intent
    payload = {
        "receipt_version": 1,
        "intent_hash": intent_hash(intent),
        "intent_id": intent.intent_id,
        "payee_name": intent.payee_name,
        "matched_payee": decision.matched_payee,
        "amount_minor": intent.amount_minor,
        "currency": intent.currency.upper(),
        "decision": "approved" if decision.approved else "refused",
        "reasons": list(decision.reasons),
        "day_total_after_minor": decision.day_total_after_minor,
        "decided_at": intent.timestamp,
    }
    signature = hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()
    return {**payload, "signature": signature}


def verify_receipt(receipt: dict, key: bytes) -> bool:
    """True iff the receipt's signature matches its payload under `key`."""
    if not isinstance(receipt, dict) or "signature" not in receipt:
        return False
    payload = {k: v for k, v in receipt.items() if k != "signature"}
    expected = hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(receipt["signature"]))
