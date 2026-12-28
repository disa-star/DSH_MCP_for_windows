"""Read-only release scan utility.

Prints only relative path, line, category, and count. It never prints the
matched value. Use `--paths-only` to inventory names and `--content` to scan
file content. Do not add this to a public repo with private test artifacts.
"""

import argparse
import re
from pathlib import Path

PATTERNS = {
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "token_prefix": re.compile(r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "bearer_literal": re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}"),
    "credential_url": re.compile(r"https?://[^\s/:@]+:[^\s/@]+@"),
    "socks_credential": re.compile(r"(?i)socks5h?://[^\s/:@]+:[^\s/@]+@"),
    "user_path": re.compile(r"[A-Za-z]:[\\/]Users[\\/][^\\/\s'\"`]+"),
    "email_literal": re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "private_domain": re.compile(r"(?i)\b(?:[A-Za-z0-9-]+\.)+(?:ts\.net|local|internal|lan|home)\b"),
    "openai_trust_names": re.compile(r"(?i)openai-(?:connectors-mtls-ca|root-ca)\.pem"),
    "long_key": re.compile(r"(?<![A-Za-z0-9])[0-9a-fA-F]{64}(?![A-Za-z0-9])"),
    "nonloopback_ipv4": re.compile(
        r"(?<![\d.])(?!(?:127\.0\.0\.1|0\.0\.0\.0|255\.255\.255\.255)\b)(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"
    ),
}

SENSITIVE_NAME = re.compile(
    r"(?i)(^\.env|\.env$|credential|\.pem$|\.key$|\.pfx$|\.p12$|\.dpapi$|\.sqlite3?$|\\.db$|^\.mcp_session$|^mcp_headers|\.url$|URL\.txt$|\.log$)"
)

SKIP_DIRS = {".git", "node_modules", ".venv", "dsh-web-acp-socks5", "dsh-home", ".runtime", "__pycache__"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--paths-only", action="store_true")
    parser.add_argument("--content", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    files = [p for p in root.rglob("*") if p.is_file() and not any(part in SKIP_DIRS for part in p.relative_to(root).parts)]
    if args.paths_only:
        hits = [p.relative_to(root).as_posix() for p in files if SENSITIVE_NAME.search(p.name)]
        print(f"PATHS_SCANNED {len(files)} sensitive_filename_hits {len(hits)}")
        for hit in hits:
            print("PATH", hit)
    if args.content or not args.paths_only:
        for p in files:
            try:
                text = p.read_text(encoding="utf-8-sig", errors="replace")
            except Exception:
                continue
            for category, pattern in PATTERNS.items():
                lines = [i for i, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
                if lines:
                    print("CONTENT", p.relative_to(root).as_posix(), category, f"count={len(lines)}",
                          "lines=" + ",".join(map(str, lines[:40])))


if __name__ == "__main__":
    main()
