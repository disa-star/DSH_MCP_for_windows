import argparse
import importlib.util
import os
import site
import socket
import sys
import time
from pathlib import Path

from config import AUTH_FILE, COMMANDER, NODE, PYTHON_PACKAGES, ROOT, settings
from procjob import ProcessJob


def load_runtime():
    """Re-exec under the checkout's venv so gateway modules never come from another installation."""
    from config import VENV_PYTHON

    if Path(sys.executable).resolve() != VENV_PYTHON.resolve() and VENV_PYTHON.is_file():
        os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])
    if not VENV_PYTHON.is_file() and not (PYTHON_PACKAGES / "mcpgateway").is_dir():
        raise RuntimeError("ContextForge dependencies are missing. Run install.py from the release root.")
    if (PYTHON_PACKAGES / "mcpgateway").is_dir():
        sys.path.insert(0, str(PYTHON_PACKAGES))
        site.addsitedir(str(PYTHON_PACKAGES))


def run_stack(args):
    from management import register, wait_http

    config = settings()
    config["workspace"].mkdir(parents=True, exist_ok=True)
    integration = config["dsh_integration"]
    for required in (NODE, COMMANDER, config["dsh_binary"], integration / "start-web-acp.mjs",
                     integration / "web-acp.patch.yml"):
        if not required.is_file():
            raise RuntimeError(f"Missing local dependency: {required}")
    for field in ("gateway_port", "backend_port", "dsh_web_port"):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", config[field]))

    os.chdir(ROOT)
    command = (sys.executable, "-X", "utf8", "-u", __file__)
    with ProcessJob() as job:
        backends = job.start(*command, "backends", cwd=ROOT)
        gateway = job.start(*command, "gateway", cwd=ROOT)
        wait_http(f"http://127.0.0.1:{config['backend_port']}/health", backends)
        wait_http(f"http://127.0.0.1:{config['gateway_port']}/health", gateway)
        service = register()
        print(f"ContextForge admin: {service['admin_url']}")
        print(f"Local DSH MCP server: {service['mcp_url']}")
        print(f"Local Desktop Commander MCP server: {service['commander_mcp_url']}")
        for name, count in service["tools"].items():
            print(f"  {name}: {count} tools")
        print(f"Local login credentials: {AUTH_FILE}")
        print("Close this console or press Ctrl+C to stop this ContextForge stack.")
        if args.check:
            from smoke import run

            run(service, check_prompt=args.prompt)
            return
        while gateway.poll() is None and backends.poll() is None:
            time.sleep(0.5)
        raise RuntimeError("A stack process ended; shutting down dependent processes.")


def main():
    parser = argparse.ArgumentParser(description="Run the local ContextForge + DSH ACP + Desktop Commander stack")
    parser.add_argument("mode", nargs="?", default="run", choices=("run", "gateway", "backends"))
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--check", action="store_true", help="Smoke-test the complete stack and close it")
    parser.add_argument("--prompt", action="store_true", help="Include an actual DSH model call during --check")
    args = parser.parse_args()
    load_runtime()
    if args.mode == "gateway":
        from gateway import serve

        serve()
    elif args.mode == "backends":
        import asyncio
        from backends import serve

        asyncio.run(serve())
    else:
        run_stack(args)


if __name__ == "__main__":
    os.environ["PYTHONUTF8"] = "1"
    try:
        main()
    except KeyboardInterrupt:
        print("ContextForge stack stopped.")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1)
