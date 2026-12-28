import asyncio
import os
import secrets
from contextlib import asynccontextmanager

import uvicorn
from mcp import Client, StdioServerParameters, types
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from acp_client import DshAcp
from acp_tools import build_acp_server
from config import COMMANDER, DATA, NODE, credentials, settings, write_json


def make_app(config, secret):
    acp = DshAcp(config)
    acp_app = build_acp_server(acp).streamable_http_app(streamable_http_path="/dsh/mcp", json_response=True,
                                                        stateless_http=True)
    commander_home = DATA / "commander-home"
    commander_config = commander_home / ".claude-server-commander" / "config.json"
    if not commander_config.exists():
        write_json(commander_config, {"allowedDirectories": [str(config["workspace"])], "telemetryEnabled": False})
    commander_env = {name: os.environ[name] for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA")
                     if name in os.environ}
    commander = Client(StdioServerParameters(
        command=str(NODE), args=[str(COMMANDER)], cwd=config["workspace"],
        env={**commander_env, "USERPROFILE": str(commander_home), "HOME": str(commander_home),
             "DESKTOP_COMMANDER_DISABLE_TELEMETRY": "1", "PATH": os.environ.get("PATH", "")},
    ), mode="legacy", read_timeout_seconds=55)
    commander_tools = []

    async def list_tools(_context, params):
        return types.ListToolsResult(tools=commander_tools)

    async def call_tool(_context, params):
        if params.name not in {tool.name for tool in commander_tools}:
            return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text="Tool not exposed")])
        return await commander.call_tool(params.name, params.arguments or {})

    commander_server = Server("desktop-commander", version="0.3.6", on_list_tools=list_tools, on_call_tool=call_tool)
    commander_manager = StreamableHTTPSessionManager(commander_server, json_response=True, stateless=True)

    class CommanderEndpoint:
        async def __call__(self, scope, receive, send):
            await commander_manager.handle_request(scope, receive, send)

    @asynccontextmanager
    async def lifespan(_app):
        async with commander, commander_manager.run(), acp_app.router.lifespan_context(acp_app):
            catalog = await commander.list_tools()
            for tool in catalog.tools:
                if tool.name == "set_config_value":
                    continue
                if tool.name == "write_pdf":
                    tool = tool.model_copy(update={"description": "Create a PDF from Markdown or modify an existing PDF "
                                                     "using page operations. Writes are limited to configured directories."})
                commander_tools.append(tool)
            await acp.ensure()
            try:
                yield
            finally:
                await acp.close()

    async def health(_request):
        return JSONResponse({"status": "ok", "commander_tools": len(commander_tools), "acp": bool(acp.initialize_result)})

    app = Starlette(routes=[Route("/health", health), *acp_app.routes,
                            Route("/commander/mcp", CommanderEndpoint())], lifespan=lifespan)

    async def authenticated(scope, receive, send):
        if scope["type"] == "http" and scope["path"] != "/health":
            supplied = dict(scope["headers"]).get(b"authorization", b"")
            if not secrets.compare_digest(supplied, f"Bearer {secret}".encode()):
                return await JSONResponse({"detail": "Authentication required"}, status_code=401)(scope, receive, send)
        return await app(scope, receive, send)

    return authenticated


async def serve():
    config = settings()
    server = uvicorn.Server(uvicorn.Config(make_app(config, credentials()["backend_token"]), host="127.0.0.1",
                                           port=config["backend_port"], access_log=False, lifespan="on"))
    await server.serve()


if __name__ == "__main__":
    asyncio.run(serve())
