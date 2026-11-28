"""The Butler's voice — and the strictly optional LLM.

The persona renders a decision that has ALREADY been made by the
deterministic core. An LLM may be plugged in (any provider: the hook is a
shell command that reads a prompt on stdin and writes phrasing to stdout,
e.g. a call to a model CLI or an HTTP wrapper) purely to rephrase the
explanation. It cannot approve, refuse, or alter a reason code — if it
fails, times out, or returns nonsense, the template phrasing is used.
"""

from __future__ import annotations

import subprocess

from . import core


def _money(amount_minor: int, currency: str) -> str:
    return f"{currency.upper()} {amount_minor / 100:,.2f}"


_TEMPLATES = {
    core.APPROVED: (
        "Very good, sir. I have examined the request most carefully: "
        "{payee} is precisely the party named in the house ledger, the sum of "
        "{amount} is in order, and the purpose is respectable. Approved — "
        "and the receipt is signed and filed, should anyone later pretend otherwise."
    ),
    core.UNKNOWN_PAYEE: (
        "I am afraid not, sir. The name {payee} appears nowhere in the house "
        "ledger of approved payees, and I do not open the strongbox for "
        "strangers, however charming their request for {amount} may be. Refused."
    ),
    core.COP_NAME_MISMATCH: (
        "Most irregular, sir. The account presented belongs to {matched}, yet "
        "the name upon the request reads {payee}. When the name does not match "
        "the account, experience teaches that somebody is being impersonated. "
        "Refused — and I shall be watching that account."
    ),
    core.DUPLICATE_INTENT_ID: (
        "Sir. This exact request — reference {intent_id} — has already been "
        "laid before me once. I do not pay the same bill twice, not even when "
        "it is presented with a fresh bow. Refused."
    ),
    core.DUPLICATE_PURCHASE: (
        "Sir, we have only just settled {amount} with {payee}. A second, "
        "identical demand arriving so soon after the first bears the unmistakable "
        "odour of a duplicate. Refused, pending an explanation."
    ),
    core.PURPOSE_MISSING: (
        "I could not possibly, sir. A request for {amount} with no stated "
        "purpose is not a request — it is a mystery, and mysteries involving "
        "money rarely end pleasantly. Refused."
    ),
    core.PURPOSE_FLAGGED: (
        "Sir. I have read the stated purpose twice, in the hope I had "
        "misread it. I had not. The house does not fund such undertakings. "
        "Refused, and the matter is noted in the ledger."
    ),
    core.OVER_PURCHASE_CAP: (
        "The sum of {amount} exceeds the per-purchase limit of the house, sir. "
        "Limits exist precisely for moments of enthusiasm such as this. Refused."
    ),
    core.DAILY_CAP_EXCEEDED: (
        "Regrettably, sir, the day's expenditure has reached its appointed "
        "ceiling. One more payment of {amount} would breach it, and a ceiling, "
        "once breached for convenience, is merely a suggestion. Refused."
    ),
}


def render(decision) -> str:
    intent = decision.intent
    template = _TEMPLATES.get(decision.primary_reason, _TEMPLATES[core.UNKNOWN_PAYEE])
    return template.format(
        payee=intent.payee_name,
        matched=decision.matched_payee or intent.payee_name,
        amount=_money(intent.amount_minor, intent.currency),
        intent_id=intent.intent_id,
    )


class CommandPhraser:
    """Provider-agnostic LLM hook: runs a command, prompt on stdin,
    rephrased text on stdout. Purely cosmetic; see module docstring."""

    def __init__(self, command: list, timeout: float = 20.0):
        self.command = command
        self.timeout = timeout

    def rephrase(self, decision, template_text: str) -> str:
        prompt = (
            "You are a paranoid Victorian butler. Rephrase the following "
            "decision announcement in your own words, keeping every fact "
            "(names, amounts, the decision itself) exactly as given. "
            "Two or three sentences, no more.\n\n" + template_text
        )
        try:
            out = subprocess.run(
                self.command, input=prompt, capture_output=True, text=True,
                timeout=self.timeout, check=True,
            )
            text = out.stdout.strip()
            return text if text else template_text
        except Exception:
            return template_text


def explain(decision, phraser=None) -> str:
    text = render(decision)
    if phraser is not None:
        text = phraser.rephrase(decision, text)
    return text
