"""Deterministic local model + no-auth SOCKS5 simulator for acceptance tests.

Nothing here contacts the internet. The HTTP endpoint implements enough of
OpenAI Chat Completions streaming for a DSH pi-ai provider; the SOCKS5
endpoint observes and forwards only loopback targets. It is test material,
not a production MCP/model service.
"""

import argparse
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Stats:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.values = {"model_hits": 0, "proxy_hits": 0}
        self.write()

    def add(self, name):
        with self.lock:
            self.values[name] = self.values.get(name, 0) + 1
            self.write()

    def write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.values), encoding="utf-8")


class Model(BaseHTTPRequestHandler):
    stats = None

    def do_GET(self):
        if self.path == "/v1/models":
            return self.json({"data": [{"id": "mock-model"}]})
        self.send_error(404)

    def json(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        Model.stats.add("model_hits")
        texts = []
        for message in payload.get("messages", []):
            content = message.get("content")
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                texts.extend(str(part.get("text", "")) for part in content if isinstance(part, dict))
        prompt = " ".join(texts)
        answer = "MOCK_OK" if "MOCK_OK" in prompt else "MOCK_REPLY"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunk = {"id": "mock", "object": "chat.completion.chunk", "created": 1, "model": "mock-model",
                 "choices": [{"index": 0, "delta": {"role": "assistant", "content": answer}, "finish_reason": "stop"}]}
        self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, *_args):
        pass


def socks_target(connection):
    def read_exact(count):
        data = b""
        while len(data) < count:
            chunk = connection.recv(count - len(data))
            if not chunk:
                raise ValueError("truncated socks request")
            data += chunk
        return data

    head = read_exact(4)
    if head[0] != 5 or head[1] != 1:
        raise ValueError("bad socks request")
    if head[3] == 1:
        host = socket.inet_ntoa(read_exact(4))
    elif head[3] == 3:
        host = read_exact(read_exact(1)[0]).decode()
    elif head[3] == 4:
        host = socket.inet_ntop(socket.AF_INET6, read_exact(16))
    else:
        raise ValueError("unsupported socks address")
    port = int.from_bytes(read_exact(2), "big")
    return host, port


def socks_server(listener, stats, fail_proxied=False):
    while True:
        connection, _ = listener.accept()
        threading.Thread(target=socks_client, args=(connection, stats, fail_proxied), daemon=True).start()


def socks_client(connection, stats, fail_proxied=False):
    upstream = None
    try:
        greeting = connection.recv(3)
        if len(greeting) < 3 or greeting[0] != 5 or greeting[2] != 0:
            return
        connection.sendall(b"\x05\x00")
        host, port = socks_target(connection)
        if host not in ("127.0.0.1", "localhost", "::1"):
            connection.sendall(b"\x05\x02\x00\x01\x00\x00\x00\x00\x00\x00")
            return
        if fail_proxied:
            connection.sendall(b"\x05\x05\x00\x01\x00\x00\x00\x00\x00\x00")
            return
        upstream = socket.create_connection((host, port), timeout=5)
        connection.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
        stats.add("proxy_hits")
        threads = [
            threading.Thread(target=lambda: relay(connection, upstream), daemon=True),
            threading.Thread(target=lambda: relay(upstream, connection), daemon=True),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
    except Exception:
        pass
    finally:
        connection.close()
        if upstream:
            upstream.close()


def relay(source, target):
    try:
        while True:
            data = source.recv(65536)
            if not data:
                return
            target.sendall(data)
    except OSError:
        return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-port", type=int, required=True)
    parser.add_argument("--socks-port", type=int, required=True)
    parser.add_argument("--stats", type=Path, required=True)
    parser.add_argument("--patch", type=Path, required=True)
    parser.add_argument("--fail-proxied", action="store_true",
                        help="refuse proxy connections for a deterministic fallback test")
    args = parser.parse_args()
    Model.stats = Stats(args.stats)
    model = ThreadingHTTPServer(("127.0.0.1", args.model_port), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", args.socks_port))
    listener.listen(16)
    threading.Thread(target=socks_server, args=(listener, Model.stats, args.fail_proxied), daemon=True).start()
    patch = [
        {"id": "llm-pi-ai", "config": {"providers": {"mock-local": {
            "api": "openai-completions",
            "apiKeyEnv": "DSH_ACCEPTANCE_FAKE_KEY",
            "baseURL": f"http://127.0.0.1:{args.model_port}/v1",
            "socks5Proxy": f"socks5://127.0.0.1:{args.socks_port}",
            "models": [{"id": "mock-model", "contextWindow": 65536, "maxTokens": 4096}],
        }}}},
        {"id": "agent-default-model", "config": {"provider": "mock-local", "model": "mock-model"}},
    ]
    args.patch.write_text(json.dumps(patch), encoding="utf-8")
    print("MOCK_SERVICES_READY", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
