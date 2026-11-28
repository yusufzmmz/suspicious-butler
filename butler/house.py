"""The House: wires the Butler, the ledger, the signing key and the
optional GitHub-ledger publisher into one object the CLI and demo share.

Config is a plain JSON file (see config.example.json):

    {
      "signing_key": "house-secret-change-me",
      "ledger_path": "state/ledger.jsonl",
      "per_purchase_cap_minor": 50000,
      "daily_cap_minor": 100000,
      "duplicate_window_secs": 3600,
      "banned_purpose_terms": ["gift card", "crypto doubling"],
      "allowlist": [
        {"name": "Studio Kopi", "ref": "acct-001", "aliases": ["Studio Kopi Roasters"]}
      ],
      "publish_repo_dir": "",          // optional: git repo for the public ledger
      "publish_remote": ""             // optional: git remote (the connector's repo on a Sprite)
    }
"""

from __future__ import annotations

import json
import os

from . import persona
from .core import DEFAULT_BANNED_PURPOSE_TERMS, AllowlistEntry, Butler, ButlerConfig
from .ledger import GitLedgerPublisher, Ledger, decision_record
from .receipts import sign_receipt


class House:
    def __init__(self, config: dict, base_dir: str = "."):
        self.config = config
        self.signing_key = str(config["signing_key"]).encode("utf-8")

        allowlist = [
            AllowlistEntry(name=e["name"], ref=e.get("ref", ""),
                           aliases=tuple(e.get("aliases", [])))
            for e in config.get("allowlist", [])
        ]
        banned = config.get("banned_purpose_terms")
        butler_cfg = ButlerConfig(
            allowlist=allowlist,
            per_purchase_cap_minor=int(config["per_purchase_cap_minor"]),
            daily_cap_minor=int(config["daily_cap_minor"]),
            duplicate_window_secs=float(config.get("duplicate_window_secs", 3600)),
            banned_purpose_terms=(tuple(t.lower() for t in banned)
                                  if banned else DEFAULT_BANNED_PURPOSE_TERMS),
        )
        self.butler = Butler(butler_cfg)

        ledger_path = config.get("ledger_path", "state/ledger.jsonl")
        if not os.path.isabs(ledger_path):
            ledger_path = os.path.join(base_dir, ledger_path)
        self.ledger = Ledger(ledger_path)
        self.butler.seed_from_records(self.ledger.read_all())

        self.publisher = None
        if config.get("publish_repo_dir"):
            self.publisher = GitLedgerPublisher(
                repo_dir=config["publish_repo_dir"],
                remote=config.get("publish_remote", ""),
            )

        self.phraser = None
        llm_cmd = os.environ.get("BUTLER_LLM_CMD")
        if llm_cmd:
            import shlex
            self.phraser = persona.CommandPhraser(shlex.split(llm_cmd))

    @classmethod
    def from_file(cls, path: str) -> "House":
        with open(path, encoding="utf-8") as fh:
            config = json.load(fh)
        return cls(config, base_dir=os.path.dirname(os.path.abspath(path)))

    def consider(self, intent) -> dict:
        """Decide, sign, file, (optionally) publish. Returns the full result."""
        decision = self.butler.decide(intent)
        receipt = sign_receipt(decision, self.signing_key)
        record = decision_record(decision, receipt)
        self.ledger.append(record)
        commit = self.publisher.publish(record) if self.publisher else ""
        return {
            "decision": decision,
            "receipt": receipt,
            "announcement": persona.explain(decision, self.phraser),
            "ledger_commit": commit,
        }
