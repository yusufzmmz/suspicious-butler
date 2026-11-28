"""The Suspicious Butler — a purchasing gatekeeper agent.

Deterministic verification core, HMAC-signed receipts, append-only audit
ledger. Standard library only, so the same code runs anywhere — including
on a Fly.io Sprite.
"""

from .core import Butler, Decision, PurchaseIntent
from .receipts import sign_receipt, verify_receipt

__all__ = ["Butler", "Decision", "PurchaseIntent", "sign_receipt", "verify_receipt"]
__version__ = "0.1.0"
