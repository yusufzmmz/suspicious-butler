"""Append-only audit ledger, and its publication to a GitHub repo.

Every decision — approval or refusal — is appended as one JSON line to a
ledger file that is never edited in place. The ledger is the Butler's
memory (state is rebuilt from it on boot) and its evidence.

`GitLedgerPublisher` mirrors each record into a ledger file inside a git
repository and commits it; with a remote configured it also pushes. That
repo is the Sprites Connector surface: locally the remote is a plain git
remote; on a Fly.io Sprite the GitHub connector supplies the repo access,
and the code path is identical either way.
"""

from __future__ import annotations

import json
import os
import subprocess


class Ledger:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def append(self, record: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def read_all(self) -> list:
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


def decision_record(decision, receipt: dict) -> dict:
    """The ledger record for one decision (receipt included, signature and all)."""
    intent = decision.intent
    return {
        "intent_id": intent.intent_id,
        "payee_name": intent.payee_name,
        "payee_ref": intent.payee_ref,
        "amount_minor": intent.amount_minor,
        "currency": intent.currency.upper(),
        "purpose": intent.purpose,
        "timestamp": intent.timestamp,
        "decision": "approved" if decision.approved else "refused",
        "reasons": list(decision.reasons),
        "receipt": receipt,
    }


class GitLedgerPublisher:
    """Publishes ledger records into a git repo (commit, and push if a
    remote is set). Used for the public, append-only audit trail."""

    def __init__(self, repo_dir: str, ledger_filename: str = "ledger.jsonl",
                 remote: str = "", branch: str = "main"):
        self.repo_dir = repo_dir
        self.ledger_path = os.path.join(repo_dir, ledger_filename)
        self.remote = remote
        self.branch = branch
        os.makedirs(repo_dir, exist_ok=True)
        if not os.path.isdir(os.path.join(repo_dir, ".git")):
            self._git("init", "-b", branch)
            self._git("config", "user.name", "The Suspicious Butler")
            self._git("config", "user.email", "butler@localhost")

    def _git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", self.repo_dir, *args],
            check=True, capture_output=True, text=True,
        )

    def publish(self, record: dict) -> str:
        """Append + commit one record. Returns the commit hash."""
        with open(self.ledger_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        self._git("add", os.path.basename(self.ledger_path))
        verdict = record["decision"]
        self._git("commit", "-m",
                  f"ledger: {verdict} {record['intent_id']} "
                  f"{record['amount_minor']} {record['currency']} -> {record['payee_name']}")
        commit = self._git("rev-parse", "HEAD").stdout.strip()
        if self.remote:
            self._git("push", self.remote, self.branch)
        return commit
