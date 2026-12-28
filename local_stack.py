"""Run the local ContextForge/DSH stack without any public listener.

The mode is deliberately local-only. It starts ContextForge and both MCP
upstreams on loopback, with a fresh DSH_HOME and workspace selected in
settings.json. It never starts Tailscale, Funnel, Caddy, or a Bridge.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from process_tree import ProcessTree


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    launch = ROOT / "ContextForge" / "launch.py"
    if not launch.is_file():
        raise SystemExit(f"Missing launcher: {launch}")
    command = [sys.executable, "-X", "utf8", "-u", str(launch), "--no-open"]
    if args.check:
        command.append("--check")
    with ProcessTree() as tree:
        proc = tree.start(*command, cwd=ROOT / "ContextForge")
        try:
            proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            proc.wait(timeout=10)
    raise SystemExit(proc.returncode)


if __name__ == "__main__":
    main()
