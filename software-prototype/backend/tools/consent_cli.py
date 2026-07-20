# -*- coding: utf-8 -*-
"""Command-line viewer / revoker for the local consent ledger.

This is an ops/audit aid, NOT a product path. It reads and (optionally) revokes
records in ``runtime-data/consents.json``. No server is required.

Usage:
    python -m tools.consent_cli summary
    python -m tools.consent_cli revoke --scope adult_opt_in
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.consent_ledger import ConsentLedger, ConsentScope  # noqa: E402
from services.policy_version import PolicyVersion  # noqa: E402


def _cmd_summary(_args: argparse.Namespace) -> int:
    ledger = ConsentLedger.get_default()
    print(json.dumps(ledger.summary(), ensure_ascii=False, indent=2))
    return 0


def _cmd_revoke(args: argparse.Namespace) -> int:
    try:
        scope = ConsentScope(args.scope)
    except ValueError:
        print(f"unknown consent scope: {args.scope!r}", file=sys.stderr)
        return 2
    ledger = ConsentLedger.get_default()
    record = ledger.revoke(scope.value, PolicyVersion.current())
    print(json.dumps(record.to_dict(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="View or revoke consent ledger records.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("summary", help="print a non-PII consent summary").set_defaults(func=_cmd_summary)

    revoke = sub.add_parser("revoke", help="append a revoked record for a scope")
    revoke.add_argument("--scope", required=True, help="consent scope, e.g. adult_opt_in")
    revoke.set_defaults(func=_cmd_revoke)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
