"""Tests for The Suspicious Butler.

Run from the butler/ directory:  python3 -m unittest discover -v
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from butler import core, persona  # noqa: E402
from butler.core import AllowlistEntry, Butler, ButlerConfig, PurchaseIntent  # noqa: E402
from butler.ledger import GitLedgerPublisher, Ledger, decision_record  # noqa: E402
from butler.receipts import sign_receipt, verify_receipt  # noqa: E402

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc).timestamp()
KEY = b"test-house-key"


def make_butler(per_cap=50_000, daily_cap=100_000, window=3600):
    return Butler(ButlerConfig(
        allowlist=[
            AllowlistEntry("Studio Kopi", ref="acct-001", aliases=("Studio Kopi Roasters",)),
            AllowlistEntry("Fly.io", ref="acct-002"),
        ],
        per_purchase_cap_minor=per_cap,
        daily_cap_minor=daily_cap,
        duplicate_window_secs=window,
    ))


def intent(**kw):
    base = dict(intent_id="req-1", payee_name="Studio Kopi", payee_ref="acct-001",
                amount_minor=10_000, currency="USD",
                purpose="Monthly coffee beans for the office", timestamp=T0)
    base.update(kw)
    return PurchaseIntent(**base)


class TestPayeeChecks(unittest.TestCase):
    def test_allowlist_pass(self):
        d = make_butler().decide(intent())
        self.assertTrue(d.approved)
        self.assertEqual(d.reasons, [core.APPROVED])
        self.assertEqual(d.matched_payee, "Studio Kopi")
        self.assertEqual(d.day_total_after_minor, 10_000)

    def test_alias_passes(self):
        d = make_butler().decide(intent(payee_name="Studio Kopi Roasters"))
        self.assertTrue(d.approved)

    def test_name_normalization_passes(self):
        d = make_butler().decide(intent(payee_name="  STUDIO   Kopi "))
        self.assertTrue(d.approved)

    def test_unknown_payee_refused(self):
        d = make_butler().decide(intent(payee_name="Mystery Imports LLC", payee_ref="acct-999"))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.UNKNOWN_PAYEE)

    def test_cop_name_mismatch_refused(self):
        # Right account reference, wrong name on the request: classic CoP failure.
        d = make_butler().decide(intent(payee_name="Studio Kopi Holdings"))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.COP_NAME_MISMATCH)
        self.assertEqual(d.matched_payee, "Studio Kopi")


class TestCaps(unittest.TestCase):
    def test_over_purchase_cap_refused(self):
        d = make_butler().decide(intent(amount_minor=50_001))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.OVER_PURCHASE_CAP)

    def test_exactly_at_cap_passes(self):
        d = make_butler().decide(intent(amount_minor=50_000))
        self.assertTrue(d.approved)

    def test_daily_cap_exhaustion(self):
        butler = make_butler(per_cap=60_000, daily_cap=100_000)
        self.assertTrue(butler.decide(intent(intent_id="a", amount_minor=60_000)).approved)
        self.assertTrue(butler.decide(intent(
            intent_id="b", payee_name="Fly.io", payee_ref="acct-002",
            amount_minor=30_000, purpose="Sprite hosting for the month")).approved)
        d = butler.decide(intent(intent_id="c", amount_minor=20_000,
                                 purpose="More coffee beans, urgently"))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.DAILY_CAP_EXCEEDED)
        self.assertEqual(d.day_total_after_minor, 90_000)

    def test_refusals_do_not_consume_daily_cap(self):
        butler = make_butler()
        butler.decide(intent(intent_id="x", amount_minor=99_999))  # over per-purchase cap
        d = butler.decide(intent(intent_id="y", amount_minor=10_000))
        self.assertTrue(d.approved)
        self.assertEqual(d.day_total_after_minor, 10_000)


class TestDuplicates(unittest.TestCase):
    def test_duplicate_intent_id_refused(self):
        butler = make_butler()
        self.assertTrue(butler.decide(intent()).approved)
        d = butler.decide(intent(amount_minor=5_000, purpose="A different request entirely"))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.DUPLICATE_INTENT_ID)

    def test_duplicate_purchase_within_window_refused(self):
        butler = make_butler()
        self.assertTrue(butler.decide(intent()).approved)
        d = butler.decide(intent(intent_id="req-2", timestamp=T0 + 600))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.DUPLICATE_PURCHASE)

    def test_same_purchase_after_window_passes(self):
        butler = make_butler()
        self.assertTrue(butler.decide(intent()).approved)
        d = butler.decide(intent(intent_id="req-2", timestamp=T0 + 7200))
        self.assertTrue(d.approved)


class TestPurpose(unittest.TestCase):
    def test_missing_purpose_refused(self):
        d = make_butler().decide(intent(purpose=""))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.PURPOSE_MISSING)

    def test_flagged_purpose_refused(self):
        d = make_butler().decide(intent(purpose="Buy gift cards for a friend of a friend"))
        self.assertFalse(d.approved)
        self.assertEqual(d.primary_reason, core.PURPOSE_FLAGGED)


class TestReceipts(unittest.TestCase):
    def test_signed_receipt_verifies(self):
        d = make_butler().decide(intent())
        receipt = sign_receipt(d, KEY)
        self.assertTrue(verify_receipt(receipt, KEY))

    def test_tampered_amount_fails_verification(self):
        d = make_butler().decide(intent())
        receipt = sign_receipt(d, KEY)
        receipt["amount_minor"] = 999_999
        self.assertFalse(verify_receipt(receipt, KEY))

    def test_wrong_key_fails_verification(self):
        d = make_butler().decide(intent())
        receipt = sign_receipt(d, KEY)
        self.assertFalse(verify_receipt(receipt, b"somebody-elses-key"))

    def test_refusal_receipt_also_signed(self):
        d = make_butler().decide(intent(payee_name="Nobody", payee_ref="acct-999"))
        receipt = sign_receipt(d, KEY)
        self.assertEqual(receipt["decision"], "refused")
        self.assertTrue(verify_receipt(receipt, KEY))


class TestLedgerAndState(unittest.TestCase):
    def test_ledger_roundtrip_and_state_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(os.path.join(tmp, "ledger.jsonl"))
            butler = make_butler()
            d = butler.decide(intent())
            ledger.append(decision_record(d, sign_receipt(d, KEY)))
            records = ledger.read_all()
            self.assertEqual(len(records), 1)

            revived = make_butler()
            revived.seed_from_records(records)
            # The revived butler remembers the spend and the intent id.
            self.assertEqual(revived.daily_total(intent(intent_id="other")), 10_000)
            replay = revived.decide(intent())
            self.assertEqual(replay.primary_reason, core.DUPLICATE_INTENT_ID)

    def test_git_publisher_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "audit-repo")
            publisher = GitLedgerPublisher(repo_dir=repo)
            butler = make_butler()
            d1 = butler.decide(intent())
            c1 = publisher.publish(decision_record(d1, sign_receipt(d1, KEY)))
            d2 = butler.decide(intent(intent_id="req-2", payee_name="Nobody",
                                      payee_ref="acct-999"))
            publisher.publish(decision_record(d2, sign_receipt(d2, KEY)))
            self.assertTrue(c1)
            with open(os.path.join(repo, "ledger.jsonl"), encoding="utf-8") as fh:
                self.assertEqual(len(fh.readlines()), 2)


class TestPersona(unittest.TestCase):
    def test_approval_announcement_in_character(self):
        d = make_butler().decide(intent())
        text = persona.render(d)
        self.assertIn("Approved", text)
        self.assertIn("Studio Kopi", text)

    def test_broken_llm_falls_back_to_template(self):
        d = make_butler().decide(intent())
        phraser = persona.CommandPhraser(["false"])  # always exits non-zero
        self.assertEqual(persona.explain(d, phraser), persona.render(d))

    def test_llm_cannot_change_decision(self):
        d = make_butler().decide(intent(payee_name="Nobody", payee_ref="acct-999"))
        phraser = persona.CommandPhraser(["echo", "Approved! Splendid! Approved!"])
        text = persona.explain(d, phraser)
        self.assertFalse(d.approved)  # the decision object is untouched
        self.assertEqual(d.primary_reason, core.UNKNOWN_PAYEE)
        self.assertIn("Approved", text)  # phrasing is cosmetic only


if __name__ == "__main__":
    unittest.main()
