"""Local-only validation and live smoke test for the optional mTLS template.

It uses only loopback, throwaway certificates, a fake backend, and the Caddy
executable supplied by the caller. It never starts Tailscale, Funnel, or any
Bridge. Run it on a machine where no production Caddy is listening on the
chosen test port.
"""

import argparse
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def render(template, host, cert, key, ca, san, paths, backend, unknown):
    text = template.read_text(encoding="utf-8")
    replacements = {
        "{{HOST}}": host,
        "{{CERT_FILE}}": cert.as_posix(),
        "{{KEY_FILE}}": key.as_posix(),
        "{{CLIENT_CA}}": ca.as_posix(),
        "{{CLIENT_SAN}}": san,
        "{{ALLOWED_PATHS}}": paths,
        "{{MTLS_BACKEND}}": backend,
        "{{UNKNOWN_ROUTE}}": unknown,
    }
    for marker, value in replacements.items():
        text = text.replace(marker, value)
    if "{{" in text or "}}" in text:
        raise SystemExit("unresolved template marker")
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--caddy", type=Path, required=True)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--server-name", default=None)
    parser.add_argument("--cert", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--client-cert", type=Path, required=True)
    parser.add_argument("--client-key", type=Path, required=True)
    parser.add_argument("--san", default="release-test-client.invalid")
    parser.add_argument("--render", type=Path, required=True)
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--backend", type=int, required=True)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    server_name = args.server_name or args.host.split(":", 1)[0]
    backend = f"reverse_proxy 127.0.0.1:{args.backend}"
    text = render(ROOT / "Caddyfile.template", args.host, args.cert, args.key, args.ca,
                  args.san, "/allowed", backend, "respond 404")
    args.render.parent.mkdir(parents=True, exist_ok=True)
    args.render.write_text(text, encoding="utf-8")
    subprocess.run([str(args.caddy), "validate", "--config", str(args.render), "--adapter", "caddyfile"],
                   check=True)
    print("PASS mTLS Caddy configuration validation", flush=True)
    if args.validate_only:
        return 0

    process = subprocess.Popen([str(args.caddy), "run", "--config", str(args.render), "--adapter", "caddyfile"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", args.listen), timeout=1):
                    break
            except OSError:
                if process.poll() is not None:
                    raise SystemExit("Caddy exited before listening")
                time.sleep(0.2)
        else:
            raise SystemExit("Caddy did not listen")

        def request(path="/allowed"):
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            raw = socket.create_connection(("127.0.0.1", args.listen), timeout=5)
            try:
                with context.wrap_socket(raw, server_hostname=server_name) as tls:
                    tls.sendall(f"GET {path} HTTP/1.1\r\nHost: {args.host}\r\nConnection: close\r\n\r\n".encode())
                    return tls.recv(64)
            finally:
                raw.close()

        def client_request(path):
            context = ssl.create_default_context(cafile=str(args.cert))
            context.load_cert_chain(str(args.client_cert), str(args.client_key))
            context.check_hostname = True
            raw = socket.create_connection(("127.0.0.1", args.listen), timeout=5)
            try:
                with context.wrap_socket(raw, server_hostname=server_name) as tls:
                    tls.sendall(f"GET {path} HTTP/1.1\r\nHost: {args.host}\r\nConnection: close\r\n\r\n".encode())
                    return tls.recv(64)
            finally:
                raw.close()

        rejected = False
        try:
            request()
        except (ssl.SSLError, OSError):
            rejected = True
        if not rejected:
            raise SystemExit("PASS-FAIL no-client-certificate request was not rejected")
        print("PASS mTLS rejects a connection without a client certificate", flush=True)
        allowed = client_request("/allowed")
        if b"200" not in allowed.split(b"\r\n", 1)[0]:
            raise SystemExit("PASS-FAIL accepted client did not reach fake backend")
        print("PASS mTLS accepts configured CA/SAN/path and reaches backend", flush=True)
        denied = client_request("/unknown")
        if b"404" not in denied.split(b"\r\n", 1)[0]:
            raise SystemExit("PASS-FAIL unknown route was not denied")
        print("PASS mTLS unknown route is denied", flush=True)
        return 0
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    raise SystemExit(main())
