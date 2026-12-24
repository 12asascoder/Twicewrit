"""Fail if anything that looks like a secret is in the source tree.

Scans every file except ignored/generated locations. Exit 1 on findings.
ponytail: regex scan; swap for gitleaks/trufflehog in CI if you need entropy checks.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "__pycache__", ".hypothesis", ".pytest_cache", ".mypy_cache", ".ruff_cache", "logs", "data", "mutants", "html", "node_modules", ".next", "test-results"}
PATTERNS = {
    "openai_key": re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    "jwt": re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    "aws_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "assigned_secret": re.compile(r"(?im)^(OPENAI_API_KEY|GC_PROJECT_KEY|MCP_AUTH_TOKEN|SUPABASE_JWT_SECRET|SUPABASE_SERVICE_ROLE_KEY)=(?!\s*$)\S+"),
}


def find() -> list[str]:
    """Where something looks like a secret, as path:line: kind."""
    findings = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts) or p.name in (".env", ".env.local"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for name, rx in PATTERNS.items():
            for m in rx.finditer(text):
                findings.append(f"{p.relative_to(ROOT)}:{text[: m.start()].count(chr(10)) + 1}: {name}")
    return findings


def main() -> int:
    findings = find()
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    if ".env" not in gi:
        findings.append(".gitignore: .env is not ignored")
    if findings:
        print("possible secrets found:\n  " + "\n  ".join(findings))
        return 1
    print("check-secrets: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
