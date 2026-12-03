"""Scan files for secrets WITHOUT printing them. Reports file names (and which kind of secret) only.

Checks: the values in .env (compared in memory), the wallet address, private-key-shaped hex
(0x + 64 hex), JWT-shaped tokens (eyJ...), Anthropic key prefixes, and the git user's email
(read from `git config user.email` at run time, so it is never written into this file).

Usage:
  .venv/bin/python scripts/secret_scan.py            # every file not ignored by .gitignore rules below
  .venv/bin/python scripts/secret_scan.py --staged   # only files staged in git (run before every commit)
Exit code 1 if anything is found.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", ".git", "__pycache__", "cache", ".backups", "node_modules"}
SKIP_FILES = {".env"}
PATTERNS = {
    "private-key-shaped hex": re.compile(r"0x[0-9a-fA-F]{64}\b"),
    "JWT-shaped token": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "Anthropic API key": re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
}


def env_values() -> dict[str, str]:
    out = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if len(v) >= 8:
                    out[k.strip()] = v
    return out


def git_email() -> str | None:
    try:
        e = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
        return e or None
    except Exception:  # noqa: BLE001
        return None


def files(staged: bool) -> list[Path]:
    if staged:
        names = subprocess.run(["git", "diff", "--cached", "--name-only"], capture_output=True, text=True,
                               cwd=ROOT).stdout.split()
        return [ROOT / n for n in names if (ROOT / n).is_file()]
    out = []
    for p in ROOT.rglob("*"):
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP_DIRS) and p.name not in SKIP_FILES:
            out.append(p)
    return out


def main() -> int:
    staged = "--staged" in sys.argv
    needles = {f".env {k}": v for k, v in env_values().items()}
    for k, v in list(needles.items()):
        if v.lower().startswith("0x"):
            needles[k + " (lowercase)"] = v.lower()
    em = git_email()
    if em:
        needles["git user email"] = em
    hits: list[str] = []
    for p in files(staged):
        try:
            text = p.read_text(errors="ignore")
        except Exception:  # noqa: BLE001
            continue
        rel = p.relative_to(ROOT)
        low = text.lower()
        for name, val in needles.items():
            if val in text or val.lower() in low:
                hits.append(f"{rel}: contains {name}")
        for name, rx in PATTERNS.items():
            if rx.search(text):
                hits.append(f"{rel}: {name}")
    for h in sorted(set(hits)):
        print("FOUND", h)
    print(f"scanned {len(files(staged))} files; {len(set(hits))} finding(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
