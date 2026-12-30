"""Install the local DSH/ContextForge stack into this checkout.

This script does not copy a production tree. It fetches the pinned upstream
DSH tag, applies every published patch in filename order, installs pinned dependencies,
builds the DSH CLI, and prepares a fresh DSH_HOME. Existing settings.json is
never overwritten.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
UPSTREAM = "https://github.com/deepseek-ai/deepseek-harness.git"
UPSTREAM_TAG = "dsh-v0.2.2-rc.5"
PYTHON_VERSION = (3, 12)


def run(args, cwd=None, env=None, check=True):
    print("+", subprocess.list2cmdline([str(a) for a in args]), flush=True)
    child = dict(os.environ if env is None else env)
    # Some harnesses export incomplete GIT_CONFIG_* command-line fragments.
    for key in list(child):
        if key.startswith("GIT_CONFIG_") and key not in ("GIT_CONFIG_NOSYSTEM",):
            child.pop(key, None)
    return subprocess.run([str(a) for a in args], cwd=cwd, env=child, check=check)


def require_tools():
    if sys.version_info < PYTHON_VERSION:
        raise SystemExit(f"Python {PYTHON_VERSION[0]}.{PYTHON_VERSION[1]}+ is required")
    for name in ("git", "node", "npm.cmd", "corepack.cmd"):
        if shutil.which(name) is None:
            raise SystemExit(f"Missing required executable: {name}")
    if sys.platform != "win32":
        raise SystemExit("This local launcher is Windows-only")
    node = run(["node", "--version"], check=False)
    if node.returncode != 0:
        raise SystemExit("node is not runnable")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="replace this checkout's dsh-web-acp-socks5 directory")
    parser.add_argument("--skip-dsh", action="store_true", help="prepare only ContextForge (for focused local tests)")
    args = parser.parse_args()
    require_tools()
    if args.skip_dsh:
        prepare_contextforge()
        return
    dsh = ROOT / "dsh-web-acp-socks5"
    if dsh.exists():
        if not args.force:
            raise SystemExit(f"{dsh} already exists; use --force to replace it")
        if dsh.resolve().parent != ROOT.resolve():
            raise SystemExit("Refusing to replace a directory outside this checkout")
        shutil.rmtree(dsh)
    run(["git", "clone", "--depth", "1", "--branch", UPSTREAM_TAG, UPSTREAM, dsh])
    for patch in sorted((ROOT / "patches").glob("*.patch")):
        run(["git", "apply", "--index", str(patch)], cwd=dsh)
    corepack = shutil.which("corepack.cmd") or shutil.which("corepack")
    run([corepack, "pnpm@11.28.5", "install", "--frozen-lockfile"], cwd=dsh)
    run([corepack, "pnpm@11.28.5", "run", "build", "--scope", "artifacts"], cwd=dsh)
    target = dsh / "integration"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(ROOT / "integration", target)
    # Pin the launcher's expected source-overlay locations to this checkout.
    for rel in ("packages/acp/acp/src", "packages/core/agent/src", "packages/core/agent-loop/src"):
        if not (dsh / rel / "index.ts").is_file():
            raise SystemExit(f"Pinned upstream DSH does not provide expected source path: {rel}")

    prepare_contextforge()
    print("Install complete. Start with: .venv\\Scripts\\python.exe local_stack.py --no-open")


def prepare_contextforge():
    venv = ROOT / ".venv"
    run([sys.executable, "-m", "venv", str(venv)])
    python = venv / "Scripts" / "python.exe"
    run([python, "-m", "pip", "install", "--upgrade", "pip", "-r",
         str(ROOT / "ContextForge" / "requirements.txt")])
    contextforge = ROOT / "ContextForge"
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=contextforge)
    home = ROOT / "dsh-home"
    home.mkdir(exist_ok=True)
    for sub in ("profiles", "sessions", "storages", "logs"):
        (home / sub).mkdir(exist_ok=True)
    settings = contextforge / "settings.json"
    if not settings.exists():
        example = json.loads((contextforge / "settings.example.json").read_text(encoding="utf-8"))
        example["dsh_home"] = str(home.resolve())
        (contextforge / "workspace").mkdir(exist_ok=True)
        settings.write_text(json.dumps(example, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
