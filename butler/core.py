"""Deterministic verification core for The Suspicious Butler.

Every purchase intent is checked, in a fixed order, BEFORE approval:

  1. duplicate / replay detection (same intent id, or same
     payee+amount+currency inside the duplicate window)
  2. payee allowlist with Confirmation-of-Payee style name matching
     (the name on the intent must match the name on the allowlist entry
     for that payee reference — a mismatch is refused, never "close enough")
  3. purpose sanity (a purpose must exist and must not be flagged)
  4. per-purchase cap
  5. daily cap (sum of today's approvals, by UTC date)

No LLM is involved in any of this. Amounts are integer minor units
(cents), so money maths is exact.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone

# Reason codes (machine-readable; persona.py turns them into butler-speak).
APPROVED = "APPROVED"
DUPLICATE_INTENT_ID = "DUPLICATE_INTENT_ID"
DUPLICATE_PURCHASE = "DUPLICATE_PURCHASE"
UNKNOWN_PAYEE = "UNKNOWN_PAYEE"
COP_NAME_MISMATCH = "COP_NAME_MISMATCH"
PURPOSE_MISSING = "PURPOSE_MISSING"
PURPOSE_FLAGGED = "PURPOSE_FLAGGED"
OVER_PURCHASE_CAP = "OVER_PURCHASE_CAP"
DAILY_CAP_EXCEEDED = "DAILY_CAP_EXCEEDED"


def normalize_name(name: str) -> str:
    """Lowercase, strip accents/punctuation, collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", name or "")
    ascii_only = "".join(c for c in decomposed if not unicodedata.combining(c))
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", ascii_only.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


@dataclass(frozen=True)
class PurchaseIntent:
    intent_id: str
    payee_name: str
    amount_minor: int
    currency: str
    purpose: str
    payee_ref: str = ""  # account / merchant reference, if known
    timestamp: float = field(default_factory=time.time)

    def day_key(self) -> str:
        return datetime.fromtimestamp(self.timestamp, tz=timezone.utc).strftime("%Y-%m-%d")

    def fingerprint(self) -> str:
        return f"{normalize_name(self.payee_name)}|{self.amount_minor}|{self.currency.upper()}"


@dataclass
class AllowlistEntry:
    name: str
    ref: str = ""
    aliases: tuple = ()

    def matches_name(self, claimed: str) -> bool:
        claimed_n = normalize_name(claimed)
        names = {normalize_name(self.name)} | {normalize_name(a) for a in self.aliases}
        return claimed_n in names


@dataclass
class Decision:
    approved: bool
    reasons: list
    intent: PurchaseIntent
    day_total_after_minor: int
    matched_payee: str = ""  # canonical allowlist name, when matched

    @property
    def primary_reason(self) -> str:
        return self.reasons[0] if self.reasons else APPROVED


DEFAULT_BANNED_PURPOSE_TERMS = ("gift card", "gift cards", "crypto doubling", "untraceable")


@dataclass
class ButlerConfig:
    allowlist: list  # of AllowlistEntry
    per_purchase_cap_minor: int
    daily_cap_minor: int
    duplicate_window_secs: float = 3600.0
    banned_purpose_terms: tuple = DEFAULT_BANNED_PURPOSE_TERMS


class Butler:
    """The gatekeeper. Stateful: remembers decided intents so duplicates
    and the daily cap hold across calls (seed it from the ledger on boot).
    """

    def __init__(self, config: ButlerConfig):
        self.config = config
        self._seen_intent_ids = set()
        self._recent_fingerprints = {}  # fingerprint -> timestamp of last approval
        self._daily_totals = {}  # day_key -> approved minor total

    # -- state ---------------------------------------------------------
    def seed_from_records(self, records) -> None:
        """Rebuild state from ledger records of past *approved* decisions."""
        for rec in records:
            if rec.get("decision") != "approved":
                continue
            intent = PurchaseIntent(
                intent_id=rec["intent_id"],
                payee_name=rec["payee_name"],
                amount_minor=rec["amount_minor"],
                currency=rec["currency"],
                purpose=rec.get("purpose", ""),
                payee_ref=rec.get("payee_ref", ""),
                timestamp=rec["timestamp"],
            )
            self._register_approval(intent)

    def _register_approval(self, intent: PurchaseIntent) -> None:
        self._seen_intent_ids.add(intent.intent_id)
        self._recent_fingerprints[intent.fingerprint()] = intent.timestamp
        day = intent.day_key()
        self._daily_totals[day] = self._daily_totals.get(day, 0) + intent.amount_minor

    def daily_total(self, intent: PurchaseIntent) -> int:
        return self._daily_totals.get(intent.day_key(), 0)

    # -- checks --------------------------------------------------------
    def _find_by_ref(self, ref: str):
        if not ref:
            return None
        for entry in self.config.allowlist:
            if entry.ref and entry.ref == ref:
                return entry
        return None

    def _find_by_name(self, name: str):
        for entry in self.config.allowlist:
            if entry.matches_name(name):
                return entry
        return None

    def decide(self, intent: PurchaseIntent) -> Decision:
        cfg = self.config
        day_total = self.daily_total(intent)

        def refuse(reason: str, matched: str = "") -> Decision:
            return Decision(False, [reason], intent, day_total, matched)

        # 1. Duplicate / replay.
        if intent.intent_id in self._seen_intent_ids:
            return refuse(DUPLICATE_INTENT_ID)
        last = self._recent_fingerprints.get(intent.fingerprint())
        if last is not None and abs(intent.timestamp - last) <= cfg.duplicate_window_secs:
            return refuse(DUPLICATE_PURCHASE)

        # 2. Payee allowlist + Confirmation-of-Payee style name match.
        entry = self._find_by_ref(intent.payee_ref) or self._find_by_name(intent.payee_name)
        if entry is None:
            return refuse(UNKNOWN_PAYEE)
        if not entry.matches_name(intent.payee_name):
            # The reference is known but the name presented is not the name
            # on the account — the classic payee-name mismatch. Refused.
            return refuse(COP_NAME_MISMATCH, matched=entry.name)

        # 3. Purpose sanity.
        purpose = (intent.purpose or "").strip()
        if len(purpose) < 3:
            return refuse(PURPOSE_MISSING, matched=entry.name)
        lowered = purpose.lower()
        if any(term in lowered for term in cfg.banned_purpose_terms):
            return refuse(PURPOSE_FLAGGED, matched=entry.name)

        # 4. Per-purchase cap.
        if intent.amount_minor > cfg.per_purchase_cap_minor:
            return refuse(OVER_PURCHASE_CAP, matched=entry.name)

        # 5. Daily cap.
        if day_total + intent.amount_minor > cfg.daily_cap_minor:
            return refuse(DAILY_CAP_EXCEEDED, matched=entry.name)

        self._register_approval(intent)
        return Decision(True, [APPROVED], intent, day_total + intent.amount_minor, entry.name)
