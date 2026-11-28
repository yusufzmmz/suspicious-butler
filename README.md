# The Suspicious Butler

*A purchasing gatekeeper agent for Fly.io Hacksgiving 2026. It lives on a
Fly.io Sprite, inspects every purchase before a single cent moves, and —
being a Victorian butler of the old school — trusts absolutely no one.*

> "Very good, sir. I have examined the request most carefully… Approved —
> and the receipt is signed and filed, should anyone later pretend otherwise."

## Why

Agents and automations are being handed spending power faster than anyone
is building the brakes. Most payment failures are not hacks; they are
unverified payments — the wrong payee, a name that almost matches, a bill
presented twice, a quiet drip past a daily budget. The Suspicious Butler is
the brakes, with a bow tie: a personal agent that verifies **before**
approving, and proves it afterwards with a signed receipt.

## What it checks (deterministically, in this order)

1. **Duplicate / replay** — the same intent id twice, or the same
   payee + amount + currency inside the duplicate window, is refused.
2. **Payee allowlist + Confirmation-of-Payee name match** — the payee must
   be in the house ledger, and the name on the request must match the name
   on the account. A known account presented under a different name is
   refused, never waved through as "close enough".
3. **Purpose sanity** — no purpose, no payment. Flagged purposes are refused.
4. **Per-purchase cap** — a single request above the house limit is refused.
5. **Daily cap** — approvals accumulate against a daily ceiling (UTC day),
   rebuilt from the ledger on every restart, so the cap survives reboots.

Every decision — approval **and** refusal — produces an **HMAC-SHA256
signed receipt** and is appended to an **append-only audit ledger**. The
ledger is published to a GitHub repository (locally by plain git; on the
Sprite through the **GitHub Sprites Connector**), so the audit trail is
public, append-only, and very hard to quietly rewrite.

An LLM may optionally *rephrase* the Butler's announcements. It never
decides anything: the checks are pure, deterministic code, and if the model
is down the Butler falls back to his own (considerable) vocabulary.

## Quick start

Pure Python 3 standard library — nothing to install.

```bash
cp config.example.json config.json   # edit allowlist, caps, signing key
python3 demo.py                      # 1 approval + 2 refusals, end to end

python3 -m unittest discover         # 23 tests

python3 -m butler.cli --config config.json submit \
  --payee "Studio Kopi" --payee-ref acct-001 \
  --amount 42.50 --currency USD \
  --purpose "Monthly coffee beans for the office" --intent-id req-0001

python3 -m butler.cli --config config.json verify --receipt receipt.json
```

CLI exit codes are agent-friendly: `0` approved, `3` refused, `2` forged
receipt.

## Configuration

See `config.example.json`: the allowlist (names, account refs, aliases),
per-purchase and daily caps in minor units, the duplicate window, banned
purpose terms, the ledger path, and the optional audit-repo publishing
(`publish_repo_dir` / `publish_remote`).

## Layout

- `butler/core.py` — intents, the five checks, decisions
- `butler/receipts.py` — signed receipts + verification
- `butler/ledger.py` — append-only ledger + git publisher (the connector surface)
- `butler/persona.py` — the Butler's voice; optional provider-agnostic LLM hook
- `butler/house.py` / `butler/cli.py` — wiring and command line
- `tests/` — the full behaviour suite
- `demo.py` — the scripted walkthrough

## On the Sprite

The Butler runs on a Fly.io Sprite as a long-lived personal agent: intents
arrive via the CLI (or any agent that can run a command), decisions are
filed to the ledger, and the GitHub Sprites Connector publishes the audit
trail — the Sprite never holds a GitHub credential itself.

## Licence

MIT.
