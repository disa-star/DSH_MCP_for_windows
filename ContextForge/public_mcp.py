"""Provision the server-scoped credentials used by the local Caddy proxy."""

from datetime import UTC, datetime, timedelta
import secrets
import sys

from config import DATA, credentials, read_json, settings, write_json
from launch import load_runtime


STATE = DATA / "public-mcp-credentials.json"
COMMANDER_STATE = DATA / "commander-public-mcp-credentials.json"
PERMISSIONS = ["tools.read", "tools.execute"]


def token_works(client, mcp_path, access_token):
    response = client.post(
        mcp_path,
        headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "local-funnel", "version": "1"},
        }},
    )
    if response.status_code in (401, 403):
        return False
    if response.status_code != 200 or "serverInfo" not in response.text:
        raise RuntimeError(f"Scoped ContextForge MCP initialize failed (HTTP {response.status_code}).")
    return True


def provision_route(admin, server_id, state):
    from management import http_json

    path = f"/servers/{server_id}/mcp/"
    earlier = read_json(state) if state.is_file() else {}
    key = earlier.get("url_key") or secrets.token_hex(32)

    if earlier.get("server_id") == server_id:
        expiry = datetime.fromisoformat(earlier["expires_at"])
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if (expiry > datetime.now(UTC) + timedelta(days=7)
                and token_works(admin, path, earlier["access_token"])):
            return

    issued = http_json(admin, "POST", "/tokens", json={
        "name": f"Local Caddy MCP {secrets.token_hex(8)}",
        "description": "Managed by Start.bat for the OpenAI mTLS MCP route.",
        "expires_in_days": 90,
        "scope": {"server_id": server_id, "permissions": PERMISSIONS},
    })
    token = issued["token"]
    try:
        if token["server_id"] != server_id or set(token["resource_scopes"]) != set(PERMISSIONS):
            raise RuntimeError("ContextForge did not grant the requested server and tool scopes.")
        if not token_works(admin, path, issued["access_token"]):
            raise RuntimeError("ContextForge rejected the newly issued MCP credential.")
        write_json(state, {
            "server_id": server_id, "url_key": key, "token_id": token["id"],
            "access_token": issued["access_token"], "expires_at": token["expires_at"],
        })
    except Exception:
        admin.delete(f"/tokens/{token['id']}")
        raise
    if earlier.get("token_id"):
        response = admin.delete(f"/tokens/{earlier['token_id']}")
        if response.status_code not in (204, 404):
            print(f"Previous managed MCP token revocation returned HTTP {response.status_code}.", file=sys.stderr)


def provision():
    from management import login

    endpoints = read_json(DATA / "endpoints.json")
    with login(settings(), credentials()) as admin:
        provision_route(admin, endpoints["server_id"], STATE)
        provision_route(admin, endpoints["commander_server_id"], COMMANDER_STATE)


if __name__ == "__main__":
    load_runtime()
    provision()
