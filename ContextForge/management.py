from contextlib import contextmanager
from time import sleep, monotonic

import httpx

from config import DATA, credentials, settings, write_json


UPSTREAMS = {"dsh-acp": "/dsh/mcp", "desktop-commander": "/commander/mcp"}
LEGACY_DSH_SERVER = "local-dsh-commander"
DSH_SERVER = "local-dsh"
COMMANDER_SERVER = "local-desktop-commander"
SHARED_DSH_TOOLS = {"session_steer", "session_followup", "session_inject"}


def shared_dsh_tools(tools, gateway_id):
    result = {}
    for tool in tools:
        if (tool.get("gatewayId") or tool.get("gateway_id")) != gateway_id:
            continue
        name = (tool.get("originalName") or tool.get("original_name") or tool["name"]).replace("-", "_")
        for wanted in SHARED_DSH_TOOLS:
            if name == wanted or name.endswith(f"_{wanted}"):
                result[wanted] = tool["id"]
    return result


def http_json(client, method, path, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.is_error:
        sensitive = path == "/auth/email/login" or kwargs.get("json", {}).get("auth_token") is not None
        detail = "See the ContextForge console for route diagnostics." if sensitive else response.text[:400]
        raise RuntimeError(f"ContextForge {method} {path}: HTTP {response.status_code} {detail}")
    return response.json()


def rows(response, key):
    return response if isinstance(response, list) else response[key]


@contextmanager
def login(config, auth):
    with httpx.Client(base_url=f"http://127.0.0.1:{config['gateway_port']}", timeout=35, trust_env=False) as client:
        result = http_json(client, "POST", "/auth/email/login",
                           json={"email": auth["admin_email"], "password": auth["admin_password"]})
        client.headers["Authorization"] = f"Bearer {result['access_token']}"
        yield client


def ensure_server(client, servers, name, description, tools, previous_name=None):
    candidates = [row for row in servers if row["name"] in (name, previous_name)]
    if len(candidates) > 1:
        raise RuntimeError(f"Multiple ContextForge servers match {name}.")
    selected = [tool["id"] for tool in tools]
    body = {"name": name, "description": description, "associated_tools": selected, "visibility": "private"}
    if not candidates:
        return http_json(client, "POST", "/servers", json={"server": body})
    current = candidates[0]
    linked = current.get("associatedToolIds", current.get("associated_tool_ids"))
    if linked is None:
        raise RuntimeError("ContextForge did not return the virtual server tool IDs.")
    if (current["name"] != name or current["description"] != description
            or current.get("visibility") != "private" or set(linked) != set(selected)):
        return http_json(client, "PUT", f"/servers/{current['id']}", json=body)
    return current


def register():
    config = settings()
    auth = credentials()
    backend = f"http://127.0.0.1:{config['backend_port']}"
    with login(config, auth) as client:
        existing = rows(http_json(client, "GET", "/gateways"), "gateways")
        upstreams = {}
        for name, path in UPSTREAMS.items():
            found = next((row for row in existing if row["name"] == name), None)
            if found is None:
                found = http_json(client, "POST", "/gateways", json={"name": name, "url": backend + path,
                             "transport": "STREAMABLEHTTP", "auth_type": "bearer", "auth_token": auth["backend_token"],
                             "visibility": "private"})
            expected_urls = {backend + path, f"http://localhost:{config['backend_port']}" + path}
            if found["url"].rstrip("/") not in expected_urls:
                raise RuntimeError(f"Gateway {name} has a different URL. Edit it in ContextForge to match settings.json.")
            upstreams[name] = found["id"]

        tools = rows(http_json(client, "GET", "/tools"), "tools")
        shared = shared_dsh_tools(tools, upstreams["dsh-acp"])
        if set(shared) != SHARED_DSH_TOOLS:
            http_json(client, "POST", f"/gateways/{upstreams['dsh-acp']}/tools/refresh")
            tools = rows(http_json(client, "GET", "/tools"), "tools")
            shared = shared_dsh_tools(tools, upstreams["dsh-acp"])
        if set(shared) != SHARED_DSH_TOOLS:
            raise RuntimeError("ContextForge did not discover the shared DSH followup, steer and inject tools.")
        catalog = {name: [tool for tool in tools if (tool.get("gatewayId") or tool.get("gateway_id")) == identifier]
                   for name, identifier in upstreams.items()}
        if any(not group for group in catalog.values()):
            raise RuntimeError(f"ContextForge registry is missing upstream tools: { {name: len(group) for name, group in catalog.items()} }")
        servers = rows(http_json(client, "GET", "/servers"), "servers")
        commander = ensure_server(client, servers, COMMANDER_SERVER, "Local Desktop Commander tools",
                                  catalog["desktop-commander"])
        dsh = ensure_server(client, servers, DSH_SERVER, "Local DSH ACP tools",
                            catalog["dsh-acp"], previous_name=LEGACY_DSH_SERVER)
    origin = f"http://127.0.0.1:{config['gateway_port']}"
    service = {"admin_url": f"{origin}/admin", "mcp_url": f"{origin}/servers/{dsh['id']}/mcp/",
               "server_id": dsh["id"], "commander_mcp_url": f"{origin}/servers/{commander['id']}/mcp/",
               "commander_server_id": commander["id"], "tools": {name: len(group) for name, group in catalog.items()}}
    write_json(DATA / "endpoints.json", service)
    return service


def wait_http(url, process, timeout=50):
    deadline = monotonic() + timeout
    with httpx.Client(timeout=2, trust_env=False) as client:
        while monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Service exited ({process.returncode}): {url}")
            try:
                if client.get(url).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            sleep(0.25)
    raise RuntimeError(f"Service did not become ready: {url}")
